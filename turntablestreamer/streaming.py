import asyncio
import http.client
import logging
from contextlib import suppress
from urllib.parse import quote

from .config import AudioSettings

MOUNT = "/vinyl.mp3"
FLAC_MOUNT = "/vinyl.oga"
LOG = logging.getLogger(__name__)


async def stop_process(process: asyncio.subprocess.Process, *, drain_stderr: bool = True) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
    if process.stdin:
        process.stdin.close()
    if process.stdout:
        while await process.stdout.read(65536):
            pass
    if drain_stderr and process.stderr:
        while await process.stderr.read(65536):
            pass
    await process.wait()


def audio_filter_options(audio: AudioSettings) -> list[str]:
    filters = []
    if audio.highpass_hz:
        filters.append(f"highpass=f={audio.highpass_hz}:precision=f32")
    gain = audio.gain_db
    if audio.equalizer.enabled:
        gain -= audio.equalizer.headroom_db
    if gain:
        filters.append(f"volume={gain}dB")
    if audio.equalizer.enabled:
        for band in audio.equalizer.bands:
            if band.gain_db:
                filters.append(
                    f"equalizer=f={band.frequency_hz}:t=q:w={band.q}:g={band.gain_db}:precision=f32"
                )
    return ["-af", ",".join(filters)] if filters else []


class Icecast:
    def __init__(self, port: int, password: str, *, lossless: bool = False):
        self.port = port
        self.password = password
        self.mount = FLAC_MOUNT if lossless else MOUNT
        self.content_type = "application/ogg" if lossless else "audio/mpeg"

    def command(self, audio: AudioSettings) -> list[str]:
        password = quote(self.password, safe="")
        if self.mount == FLAC_MOUNT:
            codec = ["-c:a", "flac", "-sample_fmt", "s16", "-compression_level", "2",
                     "-page_duration", "200000", "-f", "ogg"]
        else:
            codec = ["-c:a", "libmp3lame", "-b:a", f"{audio.bitrate}k", "-write_xing", "0", "-f", "mp3"]
        return [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "s16le", "-ar", str(audio.sample_rate), "-ac", "2",
            "-probesize", "32", "-analyzeduration", "0", "-i", "pipe:0",
            *audio_filter_options(audio), *codec, "-flush_packets", "1",
            "-content_type", self.content_type, "-ice_name", "Turntablestreamer",
            "-ice_public", "0", "-rw_timeout", "5000000",
            f"icecast://source:{password}@127.0.0.1:{self.port}{self.mount}",
        ]

    def _probe(self) -> bool:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.5)
        try:
            connection.request("GET", self.mount)
            response = connection.getresponse()
            return (response.status == 200 and
                    response.getheader("Content-Type", "").startswith(self.content_type) and
                    bool(response.read(1)))
        except (OSError, http.client.HTTPException):
            return False
        finally:
            connection.close()

    async def publish(self, audio: AudioSettings, queue: asyncio.Queue[bytes], set_ready) -> None:
        """Publish the capture queue, restarting the encoder independently of capture."""
        while True:
            process = None
            try:
                while not queue.empty():
                    queue.get_nowait()
                process = await asyncio.create_subprocess_exec(
                    *self.command(audio), stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
                )
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(self._feed(process, queue))
                    tasks.create_task(self._health(set_ready))
                    tasks.create_task(self._encoder_errors(process))
            except (OSError, ExceptionGroup) as exc:
                LOG.warning("%s publisher retrying (%s)", self.mount, type(exc).__name__)
            finally:
                set_ready(False)
                if process is not None:
                    await stop_process(process)
            await asyncio.sleep(2)

    async def _feed(self, process, queue):
        while True:
            data = await asyncio.wait_for(queue.get(), 3)
            process.stdin.write(data)
            await asyncio.wait_for(process.stdin.drain(), 1)

    async def _health(self, set_ready):
        while True:
            ready = await asyncio.to_thread(self._probe)
            set_ready(ready)
            await asyncio.sleep(15 if ready else 1)

    async def _encoder_errors(self, process):
        async for message in process.stderr:
            safe_message = message.decode(errors="replace").strip()
            if self.password:
                for value in {self.password, quote(self.password, safe="")}:
                    safe_message = safe_message.replace(value, "[redacted]")
            LOG.warning("FFmpeg: %s", safe_message)
        raise OSError("Encoder exited")
