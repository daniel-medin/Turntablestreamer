import asyncio
import http.client
import json
import logging
import os
import stat
from pathlib import Path
from urllib.parse import quote

from .config import AudioSettings
from .streaming import audio_filter_options, stop_process

LOG = logging.getLogger(__name__)
API_ERRORS = (OSError, http.client.HTTPException, ValueError)
DISCOVERY_ERRORS = (*API_ERRORS, TypeError, KeyError)
AIRPLAY_TYPES = {"AirPlay", "AirPlay 1", "AirPlay 2"}


class OwnTone:
    """Send stereo PCM to a dedicated OwnTone instance with FIFO autostart."""

    def __init__(self, path: Path, port: int = 3689):
        self.path = path
        self.port = port
        self.outputs: list[dict] = []
        self.online = False
        self.selected: tuple[str, ...] | None = None
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=8)
        self.task: asyncio.Task | None = None
        self.audio: AudioSettings | None = None
        self.feeding = False

    def _api(self, path: str, payload: dict | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.5)
        try:
            data = None if payload is None else json.dumps(payload)
            connection.request("GET" if data is None else "PUT", "/api/" + path,
                               body=data, headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status == 204:
                return None
            if response.status != 200:
                raise OSError(f"OwnTone HTTP {response.status}")
            return json.loads(response.read(262144))
        finally:
            connection.close()

    async def discover(self) -> None:
        try:
            data = await asyncio.to_thread(self._api, "outputs")
            self.outputs = [item for item in data["outputs"] if item.get("type") in AIRPLAY_TYPES]
            actual = {item["id"] for item in self.outputs if item.get("selected")}
        except DISCOVERY_ERRORS as exc:
            if self.online:
                LOG.warning("OwnTone unavailable (%s)", type(exc).__name__)
            self.online = False
            self.outputs = []
            self.selected = None
        else:
            self.online = True
            if self.selected is not None and actual != set(self.selected):
                self.selected = None

    async def control(self, output_id: str, payload: dict) -> None:
        if not any(item["id"] == output_id for item in self.outputs):
            raise OSError("AirPlay destination unavailable")
        await asyncio.to_thread(self._api, "outputs/" + quote(output_id, safe=""), payload)
        await self.discover()

    async def configure(self, selected: tuple[str, ...], audio: AudioSettings) -> None:
        available = {item["id"] for item in self.outputs}
        targets = tuple(uid for uid in selected if uid in available)
        if not targets or self.audio != audio or self.selected != targets:
            await self.close()
        if not self.online or not targets:
            return
        if self.selected != targets:
            # This instance is dedicated to vinyl. Never change its outputs when idle.
            await asyncio.to_thread(self._api, "outputs/set", {"outputs": list(targets)})
            self.selected = targets
        if self.task is None:
            self.audio = audio
            self.task = asyncio.create_task(self._run(audio))

    def offer(self, block: bytes) -> None:
        if self.task is None:
            return
        if self.queue.full():
            self.queue.get_nowait()
        self.queue.put_nowait(block)

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        while not self.queue.empty():
            self.queue.get_nowait()

    def command(self, audio: AudioSettings) -> list[str]:
        return [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "s16le", "-ar", str(audio.sample_rate), "-ac", "2",
            "-probesize", "32", "-analyzeduration", "0", "-i", "pipe:0",
            *audio_filter_options(audio), "-ar", "44100", "-ac", "2",
            "-f", "s16le", "-flush_packets", "1", "pipe:1",
        ]

    async def _run(self, audio: AudioSettings) -> None:
        while True:
            process = fd = None
            try:
                flags = os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW
                fd = os.open(self.path, flags)
                if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                    raise OSError("Configured path is not a FIFO")
                process = await asyncio.create_subprocess_exec(
                    *self.command(audio), stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                )
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(self._feed(process))
                    tasks.create_task(self._write_pcm(process, fd))
            except (OSError, ExceptionGroup):
                LOG.debug("Waiting for OwnTone to accept PCM", exc_info=True)
            finally:
                self.feeding = False
                if fd is not None:
                    os.close(fd)
                if process is not None:
                    await stop_process(process)
            await asyncio.sleep(1)

    async def _feed(self, process) -> None:
        while True:
            process.stdin.write(await asyncio.wait_for(self.queue.get(), 3))
            await asyncio.wait_for(process.stdin.drain(), 1)

    async def _write_pcm(self, process, fd: int) -> None:
        while True:
            block = await asyncio.wait_for(process.stdout.readexactly(4096), 3)
            await asyncio.wait_for(self._write_chunk(fd, block), 0.5)
            self.feeding = True

    @staticmethod
    async def _write_chunk(fd: int, block: bytes) -> None:
        remaining = memoryview(block)
        while remaining:
            try:
                remaining = remaining[os.write(fd, remaining):]
            except BlockingIOError:
                await asyncio.sleep(0.01)
