import asyncio
import logging
import time
from collections import deque
from dataclasses import asdict

from .airplay import API_ERRORS, OwnTone
from .audio import AudioEngine
from .config import Settings, SettingsStore
from .playback import Playback
from .speakers import OUTPUT_ERRORS, Room, SpeakerOutput

LOG = logging.getLogger(__name__)


class RecentLogs(logging.Handler):
    def __init__(self):
        super().__init__()
        self.entries: deque[str] = deque(maxlen=80)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))

    def emit(self, record):
        self.entries.append(self.format(record))

    def snapshot(self):
        self.acquire()
        try:
            return list(self.entries)
        finally:
            self.release()


class Appliance:
    def __init__(self, store: SettingsStore, audio: AudioEngine, output: SpeakerOutput,
                 airplay: OwnTone | None = None):
        self.store = store
        self.settings = store.load()
        self.audio = audio
        self.output = output
        self.airplay = airplay
        self.playback = Playback(output)
        self.rooms: dict[str, Room] = {}
        self.manual = False
        self.auto_hold = False
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.discovery_requested = True
        self.resume_requested = False
        self.closing = False
        self.logs = RecentLogs()
        self.background: asyncio.Task | None = None
        self.alert_task: asyncio.Task | None = None
        self.audio.on_alert = self._schedule_alert
        self.audio.on_player_off = self._player_off

    def _player_off(self) -> None:
        self.manual = self.resume_requested = False
        self.wake.set()

    def _schedule_alert(self) -> bool:
        if self.closing or not self.playback.active or not self.desired():
            return False
        if not self.alert_task or self.alert_task.done():
            self.alert_task = asyncio.create_task(self._notify_sonos())
        return True

    async def _notify_sonos(self) -> None:
        alert = self.audio.alert
        try:
            async with self.lock:
                targets = []
                for uid in self.playback.active.copy():
                    if uri := self.playback.owned.get(uid):
                        targets.extend(await asyncio.to_thread(self.output.alert_targets, uid, uri))
                if self.closing or not self.desired() or not alert or not alert.pending:
                    return
                results = await asyncio.gather(*(self.output.play_alert(room) for room in targets),
                                               return_exceptions=True)
                if any(sent is True for sent in results):
                    return
        except OUTPUT_ERRORS as exc:
            LOG.warning("Cannot check Sonos alert targets (%s)", type(exc).__name__)
        # Older speakers may lack audioClip support. Mix the original cue once.
        if alert and alert.pending and self.desired() and not self.closing:
            alert.mix_fallback()

    async def open(self) -> None:
        logging.getLogger("turntablestreamer").addHandler(self.logs)
        await self.audio.configure(self.settings.audio, self.settings.automatic, self.settings.vinyl_eq,
                                   self.settings.end_alert)
        self.background = asyncio.create_task(self._supervise())

    async def close(self) -> None:
        self.closing = True
        self.wake.set()
        try:
            if self.alert_task:
                await self.alert_task
            if self.background is not None:
                await self.background
            await asyncio.to_thread(self.playback.reconcile, self.rooms, (),
                                    desired=False, ready=False, interrupt=False)
        finally:
            if self.airplay:
                await self.airplay.close()
            await self.audio.close()
            logging.getLogger("turntablestreamer").removeHandler(self.logs)

    async def update(self, **changes) -> Settings:
        new_settings = self.settings.model_copy(update=changes)
        if new_settings != self.settings:
            await asyncio.to_thread(self.store.save, new_settings)
            self.settings = new_settings
            if not self.has_destinations():
                self.manual = self.resume_requested = False
            await self.audio.configure(new_settings.audio, new_settings.automatic, new_settings.vinyl_eq,
                                       new_settings.end_alert)
            self.wake.set()
        return self.settings

    async def _supervise(self) -> None:
        next_discovery = 0.0
        while not self.closing:
            self.wake.clear()
            async with self.lock:
                if self.closing:
                    break
                if self.discovery_requested or time.monotonic() >= next_discovery:
                    self.discovery_requested = False
                    try:
                        self.rooms = await asyncio.to_thread(self.output.discover)
                    except OUTPUT_ERRORS as exc:
                        LOG.warning("Speaker discovery failed (%s)", type(exc).__name__)
                        # Reconciliation can still update reachable cached rooms on the next pass.
                        self.rooms = {}
                    if self.airplay:
                        await self.airplay.discover()
                    next_discovery = time.monotonic() + 20
                try:
                    await self.reconcile()
                except Exception:
                    LOG.exception("Playback supervision failed and will retry")
            try:
                await asyncio.wait_for(self.wake.wait(), 2)
            except TimeoutError:
                pass

    def desired(self) -> bool:
        automatic = self.settings.automatic.enabled and self.audio.detector.present and not self.auto_hold
        automatic_target = self.settings.selected or (
            self.airplay and self.settings.selected_airplay and self.settings.automatic.airplay_enabled
        )
        return bool((self.manual and self.has_destinations()) or (automatic and automatic_target))

    def has_destinations(self) -> bool:
        return bool(self.settings.selected or (self.airplay and self.settings.selected_airplay))

    def selected_rooms(self, selected: tuple[str, ...]) -> tuple[str, ...]:
        """Include current group members and retain saved rooms while offline."""
        groups = {room.coordinator for room in self.rooms.values()
                  if room.available and room.id in selected}
        members = (room.id for room in self.rooms.values()
                   if room.available and room.coordinator in groups and room.id not in self.playback.joined)
        return tuple(dict.fromkeys((*selected, *members)))

    async def reconcile(self) -> None:
        if self.audio.capturing and not self.audio.detector.present:
            self.auto_hold = False
        desired = self.desired()
        resume = self.resume_requested and self.audio.ready and bool(self.rooms)
        if resume:
            self.resume_requested = False
        previous_group = self.playback.joined.copy()
        await asyncio.to_thread(
            self.playback.reconcile, self.rooms, self.settings.selected,
            desired=desired, ready=self.audio.ready,
            interrupt=self.manual or self.settings.automatic.allow_interrupt, resume=resume,
        )
        if previous_group != self.playback.joined:
            self.discovery_requested = True
            self.wake.set()
        if self.airplay:
            airplay_allowed = self.manual or self.settings.automatic.airplay_enabled
            targets = self.settings.selected_airplay if desired and airplay_allowed and self.audio.capturing else ()
            try:
                await self.airplay.configure(targets, self.settings.audio)
            except API_ERRORS as exc:
                self.airplay.online = False
                LOG.warning("Could not select AirPlay outputs (%s)", type(exc).__name__)

    def request_playback(self, start: bool) -> None:
        self.manual = start
        self.resume_requested = start
        self.auto_hold = not start
        if start:
            self.audio.detector.restart_off_timer()
            self.playback.new_session()
        elif self.audio.alert:
            self.audio.alert.reset()
        self.wake.set()

    def status(self) -> dict:
        signal = self.audio.status()
        rooms = self.rooms.values()
        active = sorted(room.id for room in rooms if room.coordinator in self.playback.active)
        return {
            **signal,
            "simulated": self.audio.simulated,
            "desired": self.desired(),
            "manual": self.manual,
            "auto_hold": self.auto_hold,
            "active": active,
            "airplay_feeding": bool(self.airplay and self.airplay.feeding),
            "notes": self.playback.notes.copy(),
        }

    def snapshot(self) -> dict:
        settings = self.settings.model_dump(mode="json")
        settings["selected"] = list(self.selected_rooms(self.settings.selected))
        return {
            "status": self.status(),
            "settings": settings,
            "speakers": [
                {**asdict(room), "auto_joined": self.playback.joined.get(room.id) == room.coordinator}
                for room in sorted(self.rooms.values(), key=lambda room: room.name)
            ],
            "airplay": None if self.airplay is None else {
                "online": self.airplay.online, "outputs": self.airplay.outputs,
            },
        }
