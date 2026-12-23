import asyncio
import os
import shutil
from unittest.mock import Mock

import pytest

from turntablestreamer.airplay import OwnTone
from turntablestreamer.config import AudioSettings


def test_owntone_discovers_and_selects_only_available_airplay_outputs(tmp_path):
    async def verify():
        sender = OwnTone(tmp_path / "vinyl")
        sender._api = Mock(return_value={"outputs": [
            {"id": "1", "type": "AirPlay 1", "selected": False},
            {"id": "2", "type": "ALSA", "selected": True},
            {"id": "3", "type": "AirPlay 2", "selected": False},
        ]})
        await sender.discover()
        assert sender.online
        assert [output["id"] for output in sender.outputs] == ["1", "3"]
        await sender.configure(("1", "missing", "3"), AudioSettings())
        sender._api.assert_called_with("outputs/set", {"outputs": ["1", "3"]})
        for _ in range(25):
            sender.offer(bytes(16))
        assert sender.queue.qsize() == 8
        await sender.configure((), AudioSettings())
        assert sender.task is None and sender.queue.empty()
        assert sender._api.call_count == 2
        sender._api.side_effect = OSError
        await sender.discover()
        assert not sender.online

    asyncio.run(verify())


@pytest.mark.skipif(not hasattr(os, "mkfifo") or not shutil.which("ffmpeg"), reason="Linux FIFO and FFmpeg required")
def test_owntone_pipe_receives_stereo_pcm(tmp_path):
    async def verify():
        fifo = tmp_path / "vinyl"
        os.mkfifo(fifo)
        reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
        sender = OwnTone(fifo)
        sender.outputs = [{"id": "1"}]
        sender.online = True
        sender._api = Mock(return_value=None)
        audio = AudioSettings(sample_rate=44100)
        block = bytes.fromhex("e80318fc") * 2205
        try:
            await sender.configure(("1",), audio)
            async with asyncio.timeout(8):
                while True:
                    sender.offer(block)
                    try:
                        data = os.read(reader, 4096)
                    except BlockingIOError:
                        data = b""
                    if data:
                        assert len(data) % 4 == 0
                        assert data == bytes.fromhex("e80318fc") * (len(data) // 4)
                        break
                    await asyncio.sleep(0.05)
        finally:
            await sender.close()
            os.close(reader)

    asyncio.run(verify())
