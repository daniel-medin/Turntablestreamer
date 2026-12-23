import logging
from collections import Counter

from .speakers import IDLE, NETWORK_ERRORS, OUTPUT_ERRORS, Room, SpeakerError, SpeakerOutput, stream_key

LOG = logging.getLogger(__name__)


class Playback:
    """Reconcile the desired session against the live Sonos transport."""

    def __init__(self, output: SpeakerOutput):
        self.output = output
        self.owned: dict[str, str] = {}
        self.joined: dict[str, str] = {}
        self.relinquished: set[str] = set()
        self.active: set[str] = set()
        self.notes: dict[str, str] = {}

    def new_session(self) -> None:
        self.relinquished.clear()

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
        if previous is not None and now != stream_key(previous) and now != expected:
            self.owned.pop(coordinator)
            self.relinquished.add(coordinator)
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
