import asyncio
import logging
import time
from collections import deque
from dataclasses import asdict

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
    def __init__(self, store: SettingsStore, audio: AudioEngine, output: SpeakerOutput):
        self.store = store
        self.settings = store.load()
        self.audio = audio
        self.output = output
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

    async def open(self) -> None:
        logging.getLogger("turntablestreamer").addHandler(self.logs)
        await self.audio.configure(self.settings.audio, self.settings.automatic)
        self.background = asyncio.create_task(self._supervise())

    async def close(self) -> None:
        self.closing = True
        self.wake.set()
        try:
            if self.background is not None:
                await self.background
            await asyncio.to_thread(self.playback.reconcile, self.rooms, (),
                                    desired=False, ready=False, interrupt=False)
        finally:
            await self.audio.close()
            logging.getLogger("turntablestreamer").removeHandler(self.logs)

    async def update(self, **changes) -> Settings:
        new_settings = self.settings.model_copy(update=changes)
        if new_settings != self.settings:
            await asyncio.to_thread(self.store.save, new_settings)
            self.settings = new_settings
            if not new_settings.selected:
                self.manual = self.resume_requested = False
            await self.audio.configure(new_settings.audio, new_settings.automatic)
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
        return bool(self.settings.selected) and (self.manual or automatic)

    async def reconcile(self) -> None:
        if self.audio.capturing and not self.audio.detector.present:
            self.auto_hold = False
        desired = self.desired()
        resume = self.resume_requested and self.audio.ready and bool(self.rooms)
        if resume:
            self.resume_requested = False
        await asyncio.to_thread(
            self.playback.reconcile, self.rooms, self.settings.selected,
            desired=desired, ready=self.audio.ready,
            interrupt=self.manual or self.settings.automatic.allow_interrupt, resume=resume,
        )

    def request_playback(self, start: bool) -> None:
        self.manual = start
        self.resume_requested = start
        self.auto_hold = not start
        if start:
            self.playback.new_session()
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
            "notes": self.playback.notes.copy(),
        }

    def snapshot(self) -> dict:
        return {
            "status": self.status(),
            "settings": self.settings.model_dump(mode="json"),
            "speakers": sorted((asdict(room) for room in self.rooms.values()), key=lambda room: room["name"]),
        }
