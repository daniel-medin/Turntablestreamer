import logging

from .speakers import IDLE, NETWORK_ERRORS, OUTPUT_ERRORS, Room, SpeakerError, SpeakerOutput, stream_key

LOG = logging.getLogger(__name__)


class Playback:
    """Reconcile the desired session against the live Sonos transport."""

    def __init__(self, output: SpeakerOutput):
        self.output = output
        self.owned: dict[str, str] = {}
        self.relinquished: set[str] = set()
        self.active: set[str] = set()
        self.notes: dict[str, str] = {}

    def new_session(self) -> None:
        self.relinquished.clear()

    def reconcile(self, rooms: dict[str, Room], selected: tuple[str, ...],
                  *, desired: bool, ready: bool, interrupt: bool, resume: bool = False) -> None:
        self.active.clear()
        self.notes.clear()
        targets = set()
        selected_ids = frozenset(selected)
        if desired:
            for room_id in selected_ids:
                room = rooms.get(room_id)
                if room is None or not room.available:
                    self.notes[room_id] = "Speaker unavailable"
                else:
                    targets.add(room.coordinator)
        else:
            self.new_session()
        for coordinator in self.owned.keys() - targets:
            self._stop(coordinator)
        if not ready:
            return
        for coordinator in sorted(targets):
            try:
                self._start(coordinator, selected_ids, interrupt, resume)
            except OUTPUT_ERRORS as exc:
                self.notes[coordinator] = "Playback command failed. Retrying while requested."
                LOG.warning("Sonos playback unavailable for %s (%s)", coordinator, type(exc).__name__)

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

    def _start(self, coordinator: str, selected: frozenset[str], interrupt: bool, resume: bool) -> None:
        current = self.output.transport(coordinator)
        expected = stream_key(current.stream_uri)
        previous = self.owned.get(coordinator)
        now = stream_key(current.uri)
        if previous is not None and now != stream_key(previous) and now != expected:
            self.owned.pop(coordinator)
            self.relinquished.add(coordinator)
        if not current.members or current.members - selected:
            if coordinator in self.owned:
                self._stop(coordinator)
            self.notes[coordinator] = "Select every room in this Sonos group"
            return
        if coordinator in self.relinquished:
            self.notes[coordinator] = "Playback changed on Sonos"
            return
        if (now == expected or previous is not None) and current.state == "PAUSED_PLAYBACK" and not resume:
            self.notes[coordinator] = "Paused on Sonos"
            return
        if now == expected and current.state in {"PLAYING", "TRANSITIONING"}:
            self.owned[coordinator] = current.stream_uri
            if current.state == "PLAYING":
                self.active.add(coordinator)
            return
        if now != expected and previous is None and not interrupt and current.state not in IDLE:
            self.notes[coordinator] = "Sonos is already in use"
            return
        self.output.start(coordinator, current.stream_uri)
        self.owned[coordinator] = current.stream_uri
