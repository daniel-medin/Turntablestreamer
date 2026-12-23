import asyncio
import logging
import math
import time
from dataclasses import asdict
from typing import Callable

from .config import AudioSettings, AutomaticSettings, VinylEQ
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
    def __init__(self, icecast: Icecast | None, simulated: bool, tap: Callable[[bytes], None] | None = None):
        self.icecast = icecast
        self.simulated = simulated
        self.tap = tap
        self.task: asyncio.Task | None = None
        self.audio = AudioSettings()
        self.vinyl_eq = VinylEQ()
        self.end_alert = True
        self.alert = None
        self.on_alert: Callable[[], bool] | None = None
        self.on_player_off: Callable[[], None] | None = None
        self.automatic = AutomaticSettings()
        self.capturing = False
        self.ready = False
        self.lossless_ready = False
        self.error: str | None = None
        self.meter = Meter()
        self.detector = SignalDetector()
        self.simulated_input = True

    async def configure(self, audio: AudioSettings, automatic: AutomaticSettings,
                        vinyl_eq: VinylEQ = VinylEQ(), end_alert: bool = True) -> None:
        self.vinyl_eq = vinyl_eq
        self.end_alert = end_alert
        if not end_alert and self.alert:
            self.alert.reset()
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
        self.alert = None
        self.capturing = self.ready = self.lossless_ready = False
        self.error = None
        self.meter = Meter()
        self.detector = SignalDetector()

    def set_ready(self, ready: bool) -> None:
        self.ready = ready

    def set_lossless_ready(self, ready: bool) -> None:
        self.lossless_ready = ready

    def status(self) -> dict:
        return {
            "capturing": self.capturing,
            "stream_ready": self.ready,
            "lossless_ready": self.lossless_ready,
            "signal": self.detector.present,
            "input_error": self.error,
            "meters": [asdict(channel) for channel in self.meter.channels],
            "next_beep_seconds": self.alert.next_beep if self.alert else None,
            "player_off": self.detector.player_off,
            "device": self.audio.device,
        }

    def _observe(self, level: float) -> None:
        was_off = self.detector.player_off
        self.detector.update(level, BLOCK_SECONDS, self.automatic,
                             hold=bool(self.alert and self.alert.pending))
        if self.detector.player_off and not was_off:
            if self.alert:
                self.alert.reset()
            if self.on_player_off:
                self.on_player_off()

    async def _run(self) -> None:
        from .tone import EndAlert, ToneControl

        assert self.icecast is not None
        outputs = [(self.icecast, self.set_ready)]
        if self.audio.lossless_enabled:
            outputs.append((Icecast(self.icecast.port, self.icecast.password, lossless=True),
                            self.set_lossless_ready))
        frames = int(self.audio.sample_rate * BLOCK_SECONDS)
        while True:
            process = diagnostics = None
            publishers = []
            failure = None
            try:
                tone = ToneControl(self.audio.sample_rate)
                self.alert = EndAlert(self.audio.sample_rate)
                process = await asyncio.create_subprocess_exec(
                    *capture_command(self.audio), stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                diagnostics = asyncio.create_task(self._capture_errors(process))
                queues = [asyncio.Queue[bytes](maxsize=8) for _ in outputs]
                while True:
                    block = await asyncio.wait_for(process.stdout.readexactly(frames * 4), 3)
                    if not publishers:
                        publishers = [
                            asyncio.create_task(output.publish(self.audio, queue, update))
                            for (output, update), queue in zip(outputs, queues, strict=True)
                        ]
                    self.capturing = True
                    self.error = None
                    channels = self.meter.update(block, time.monotonic())
                    level = max(channel.rms for channel in channels)
                    block = tone.process(block, self.vinyl_eq)
                    self._observe(level)
                    block = self.alert.process(block, level, self.end_alert and not self.detector.player_off,
                                               self.on_alert)
                    for queue in queues:
                        if queue.full():
                            queue.get_nowait()
                        queue.put_nowait(block)
                    if self.tap is not None:
                        self.tap(block)
            except (OSError, EOFError, TimeoutError) as exc:
                failure = f"Capture unavailable ({type(exc).__name__}). Check the ALSA device and USB connection."
                LOG.warning("%s Device: %s", failure, self.audio.device)
            finally:
                self._reset()
                self.error = failure
                for publisher in publishers:
                    publisher.cancel()
                await asyncio.gather(*publishers, return_exceptions=True)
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
            self._observe(max(channel.rms for channel in self.meter.channels))
            await asyncio.sleep(BLOCK_SECONDS)
