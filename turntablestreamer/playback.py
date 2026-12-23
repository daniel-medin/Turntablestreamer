import logging
import time
from collections import Counter
from dataclasses import dataclass

from .speakers import IDLE, NETWORK_ERRORS, OUTPUT_ERRORS, Room, SpeakerError, SpeakerOutput, stream_key

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class _VolumeChange:
    coordinator: str
    members: frozenset[str]
    expires: float


class Playback:
    """Reconcile the desired session against the live Sonos transport."""

    def __init__(self, output: SpeakerOutput):
        self.output = output
        self.owned: dict[str, str] = {}
        self.joined: dict[str, str] = {}
        self.relinquished: set[str] = set()
        self.active: set[str] = set()
        self.notes: dict[str, str] = {}
        self._volume_change: _VolumeChange | None = None

    def new_session(self) -> None:
        self.relinquished.clear()
        self._volume_change = None

    def adjust(self, room_id: str, volume: int | None, mute: bool | None) -> Room:
        # A TV can take over a soundbar as soon as its volume changes. Only
        # recover if this exact group was playing our stream before the write.
        playing = None
        if volume is not None and mute is None and room_id in self.active and room_id in self.owned:
            try:
                current = self.output.transport(room_id)
                if (current.state == "PLAYING"
                        and stream_key(current.uri) == stream_key(self.owned[room_id])):
                    playing = current.members
            except OUTPUT_ERRORS:
                # Volume control should still work if we cannot verify the source.
                pass
        room = self.output.adjust(room_id, volume, mute)
        if playing and room.coordinator == room_id:
            self._volume_change = _VolumeChange(room_id, playing, time.monotonic() + 3)
        return room

    def reconcile(self, rooms: dict[str, Room], selected: tuple[str, ...],
                  *, desired: bool, ready: bool, interrupt: bool, resume: bool = False) -> None:
        self.active.clear()
        self.notes.clear()
        targets = []
        selected_ids = frozenset(selected)
        self._release_guests(selected_ids if desired else frozenset())
        if desired:
            for room_id in selected:
                room = rooms.get(room_id)
                if room is None or not room.available:
                    self.notes[room_id] = "Speaker unavailable"
                else:
                    if room.coordinator not in targets:
                        targets.append(room.coordinator)
        else:
            self.new_session()
        for coordinator in self.owned.keys() - targets:
            self._stop(coordinator)
        if not ready:
            self._volume_change = None
            return
        # Preserve the playing stream. On a fresh start prefer a pre-existing
        # group, then the user's selection order.
        sizes = Counter(room.coordinator for room in rooms.values() if room.available)
        lead = None
        for coordinator in sorted(targets, key=lambda uid: (uid not in self.owned, sizes[uid] < 2)):
            try:
                self._start(coordinator, selected_ids, interrupt, resume, lead)
                if lead is None and coordinator in self.owned and coordinator not in self.notes:
                    lead = coordinator
            except OUTPUT_ERRORS as exc:
                self.notes[coordinator] = "Playback command failed. Retrying while requested."
                LOG.warning("Sonos playback unavailable for %s (%s)", coordinator, type(exc).__name__)
                if lead is None:
                    # A timed-out start may still have reached the speaker.
                    break

    def _release_guests(self, selected: frozenset[str]) -> None:
        for room_id, lead in list(self.joined.items()):
            if room_id in selected:
                continue
            try:
                current = self.output.transport(lead)
                if (room_id in current.members
                        and stream_key(current.uri) == stream_key(self.owned.get(lead, current.stream_uri))):
                    self.output.group(room_id, None, expected_coordinator=lead)
            except SpeakerError:
                # Another controller changed the group.
                pass
            except NETWORK_ERRORS:
                self.notes[room_id] = "Sonos group changed"
                continue
            del self.joined[room_id]

    def _stop(self, coordinator: str) -> None:
        self._volume_change = None
        try:
            self.output.stop(coordinator, self.owned[coordinator])
        except SpeakerError:
            # A room that lost its coordinator role no longer owns that transport.
            self.owned.pop(coordinator)
        except NETWORK_ERRORS as exc:
            self.notes[coordinator] = "Stop pending until the speaker reconnects"
            LOG.warning("Sonos stop pending for %s (%s)", coordinator, type(exc).__name__)
        else:
            self.owned.pop(coordinator)

    def _start(self, coordinator: str, selected: frozenset[str], interrupt: bool, resume: bool,
               lead: str | None) -> None:
        current = self.output.transport(coordinator)
        expected = stream_key(current.stream_uri)
        previous = self.owned.get(coordinator)
        now = stream_key(current.uri)
        change = self._volume_change
        if change and change.coordinator == coordinator and (
                time.monotonic() > change.expires or current.members != change.members
                or current.state != "PLAYING" or current.members.isdisjoint(selected)):
            self._volume_change = change = None
        if previous is not None and now != stream_key(previous) and now != expected:
            self.owned.pop(coordinator)
            self.relinquished.add(coordinator)
            if change and change.coordinator == coordinator:
                self._volume_change = None
                if current.uri.startswith("x-sonos-htastream:"):
                    # Consume the exception before starting. Never fight a second
                    # TV switch or keep retrying if this command fails.
                    self.output.start(coordinator, current.stream_uri)
                    self.owned[coordinator] = current.stream_uri
                    self.relinquished.discard(coordinator)
                    LOG.info("Resumed vinyl after TV input took over during volume adjustment")
                    return
        # A selected member targets its whole group. Discovery can lag a regroup.
        if current.members.isdisjoint(selected):
            self.notes[coordinator] = "Sonos group changed"
            return
        if coordinator in self.relinquished:
            self.notes[coordinator] = "Playback changed on Sonos"
            return
        if (now == expected or previous is not None) and current.state == "PAUSED_PLAYBACK" and not resume:
            self.notes[coordinator] = "Paused on Sonos"
            return
        if now != expected and previous is None and not interrupt and current.state not in IDLE:
            self.notes[coordinator] = "Sonos is already in use"
            return
        if lead is not None:
            if current.members != {coordinator}:
                self.notes[coordinator] = "Separate Sonos group"
            elif lead in self.active:
                self.output.group(coordinator, lead, expected_coordinator=coordinator)
                self.joined[coordinator] = lead
                self.owned.pop(coordinator, None)
            # Never start a second stream while waiting for the leader or a join.
            return
        if now == expected and current.state in {"PLAYING", "TRANSITIONING"}:
            self.owned[coordinator] = current.stream_uri
            if current.state == "PLAYING":
                self.active.add(coordinator)
            return
        self.output.start(coordinator, current.stream_uri)
        self.owned[coordinator] = current.stream_uri
