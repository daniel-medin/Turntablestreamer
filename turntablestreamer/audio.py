import asyncio
import logging
import math
import time
from dataclasses import asdict

from .config import AudioSettings, AutomaticSettings
from .signal import Meter, SignalDetector
from .streaming import Icecast, stop_process

LOG = logging.getLogger(__name__)
BLOCK_SECONDS = 0.05


def capture_command(audio: AudioSettings) -> list[str]:
    return [
        "arecord", "-q", "-D", audio.device, "-t", "raw", "-f", "S16_LE",
        "-c", "2", "-r", str(audio.sample_rate),
        "--buffer-time", str(audio.capture_buffer_ms * 1000),
        "--disable-resample", "--disable-channels", "--disable-format", "--disable-softvol",
    ]


class AudioEngine:
    def __init__(self, icecast: Icecast | None, simulated: bool):
        self.icecast = icecast
        self.simulated = simulated
        self.task: asyncio.Task | None = None
        self.audio = AudioSettings()
        self.automatic = AutomaticSettings()
        self.capturing = False
        self.ready = False
        self.error: str | None = None
        self.meter = Meter()
        self.detector = SignalDetector()
        self.simulated_input = True

    async def configure(self, audio: AudioSettings, automatic: AutomaticSettings) -> None:
        if self.automatic != automatic:
            self.detector = SignalDetector()
        self.automatic = automatic
        if self.task is None or self.task.done() or audio != self.audio:
            await self.close()
            self.audio = audio
            self.task = asyncio.create_task(self._simulate() if self.simulated else self._run())

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        self._reset()

    def _reset(self) -> None:
        self.capturing = self.ready = False
        self.error = None
        self.meter = Meter()
        self.detector = SignalDetector()

    def set_ready(self, ready: bool) -> None:
        self.ready = ready

    def status(self) -> dict:
        return {
            "capturing": self.capturing,
            "stream_ready": self.ready,
            "signal": self.detector.present,
            "input_error": self.error,
            "meters": [asdict(channel) for channel in self.meter.channels],
            "device": self.audio.device,
        }

    async def _run(self) -> None:
        assert self.icecast is not None
        frames = int(self.audio.sample_rate * BLOCK_SECONDS)
        while True:
            process = publisher = diagnostics = None
            failure = None
            try:
                process = await asyncio.create_subprocess_exec(
                    *capture_command(self.audio), stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                diagnostics = asyncio.create_task(self._capture_errors(process))
                queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=8)
                while True:
                    block = await asyncio.wait_for(process.stdout.readexactly(frames * 4), 3)
                    if publisher is None:
                        publisher = asyncio.create_task(self.icecast.publish(self.audio, queue, self.set_ready))
                    self.capturing = True
                    self.error = None
                    channels = self.meter.update(block, time.monotonic())
                    self.detector.update(max(channel.rms for channel in channels),
                                         frames / self.audio.sample_rate, self.automatic)
                    if queue.full():
                        queue.get_nowait()
                    queue.put_nowait(block)
            except (OSError, EOFError, TimeoutError) as exc:
                failure = f"Capture unavailable ({type(exc).__name__}). Check the ALSA device and USB connection."
                LOG.warning("%s Device: %s", failure, self.audio.device)
            finally:
                self._reset()
                self.error = failure
                if publisher is not None:
                    publisher.cancel()
                    await asyncio.gather(publisher, return_exceptions=True)
                if process is not None:
                    await stop_process(process, drain_stderr=False)
                if diagnostics is not None:
                    await diagnostics
            await asyncio.sleep(2)

    async def _capture_errors(self, process) -> None:
        async for message in process.stderr:
            LOG.warning("ALSA: %s", message.decode(errors="replace").strip())

    async def _simulate(self) -> None:
        self.capturing = self.ready = True
        while True:
            now = time.monotonic()
            if self.simulated_input:
                left = -19 + 6 * math.sin(now * 3.3) + 3 * math.sin(now * 8)
                right = -21 + 7 * math.sin(now * 2.8) + 2 * math.sin(now * 10)
                self.meter.channels = (
                    self.meter._channel(0, (32768 * 10 ** (left / 20)) ** 2,
                                        int(32768 * 10 ** ((left + 6) / 20)), now),
                    self.meter._channel(1, (32768 * 10 ** (right / 20)) ** 2,
                                        int(32768 * 10 ** ((right + 6) / 20)), now),
                )
            else:
                self.meter.update(bytes(4), now)
            self.detector.update(max(channel.rms for channel in self.meter.channels),
                                 BLOCK_SECONDS, self.automatic)
            await asyncio.sleep(BLOCK_SECONDS)
