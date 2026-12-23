import asyncio
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from turntablestreamer import audio as capture
from turntablestreamer.config import AudioSettings, AutomaticSettings, VinylEQ
from turntablestreamer.streaming import FLAC_MOUNT, MOUNT, Icecast, stop_process


def test_stereo_pcm_reaches_real_icecast_as_mp3_and_flac(tmp_path, monkeypatch):
    binary = os.environ.get("ICECAST_TEST_BIN") or shutil.which("icecast2") or shutil.which("icecast")
    if not binary or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Set ICECAST_TEST_BIN or install Icecast and FFmpeg for the stream integration test")

    with socket.socket() as available_port:
        available_port.bind(("127.0.0.1", 0))
        port = available_port.getsockname()[1]
    root = ET.parse(Path(__file__).parents[1] / "deploy" / "icecast.xml")
    root.find("./listen-socket/port").text = str(port)
    root.find("./authentication/source-password").text = "local-test-source"
    root.find("./authentication/admin-password").text = "local-test-admin"
    root.find("./authentication/relay-password").text = "local-test-relay"
    root.find("./paths/logdir").text = str(tmp_path)
    for location in ("webroot", "adminroot"):
        root.find(f"./paths/{location}").text = str(tmp_path)
    config = tmp_path / "icecast.xml"
    root.write(config)
    settings = AudioSettings(sample_rate=48000, bitrate=320, lossless_enabled=True)

    # Feed the production capture and publisher path with two unequal amplitudes.
    program = """
import math, struct, sys, time
block = b"".join(struct.pack("<hh", int(12000*math.sin(2*math.pi*i/120)),
                             int(4000*math.sin(2*math.pi*i/80)))
                 for i in range(2400))
while True:
    sys.stdout.buffer.write(block)
    sys.stdout.buffer.flush()
    time.sleep(0.05)
"""
    monkeypatch.setattr(capture, "capture_command", lambda audio: [sys.executable, "-c", program])

    def read_stream(mount, content_type):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request("GET", mount)
            response = connection.getresponse()
            assert response.status == 200
            assert response.getheader("Content-Type").startswith(content_type)
            return response.read(32000)
        finally:
            connection.close()

    async def verify():
        log_path = tmp_path / "icecast.log"
        with log_path.open("wb") as log:
            server = await asyncio.create_subprocess_exec(binary, "-c", str(config), stdout=log, stderr=log)
            engine = capture.AudioEngine(Icecast(port, "local-test-source"), simulated=False)
            try:
                await engine.configure(settings, AutomaticSettings())
                deadline = time.monotonic() + 15
                while not (engine.ready and engine.lossless_ready) and server.returncode is None and time.monotonic() < deadline:
                    await asyncio.sleep(0.05)
                assert engine.ready and engine.lossless_ready, log_path.read_text(errors="replace")
                pcm_levels = engine.status()["meters"]
                assert pcm_levels[0]["rms"] > pcm_levels[1]["rms"] + 8
                capture_task = engine.task
                await engine.configure(settings, AutomaticSettings(), VinylEQ(enabled=True, gains_db=(1, 2, -3, 1)))
                await asyncio.sleep(0.25)
                assert engine.task is capture_task and engine.ready and engine.lossless_ready
                assert engine.status()["meters"][0]["rms"] == pytest.approx(pcm_levels[0]["rms"], abs=0.01)
                return await asyncio.gather(
                    asyncio.to_thread(read_stream, MOUNT, "audio/mpeg"),
                    asyncio.to_thread(read_stream, FLAC_MOUNT, "application/ogg"),
                )
            finally:
                await engine.close()
                await stop_process(server)

    audio, flac = asyncio.run(verify())
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "mp3", "-show_streams", "-of", "json", "pipe:0"],
        input=audio, capture_output=True, check=True, timeout=10,
    )
    stream, = json.loads(probe.stdout)["streams"]
    assert stream["codec_name"] == "mp3"
    assert int(stream["sample_rate"]) == 48000
    assert stream["channels"] == 2
    assert int(stream["bit_rate"]) == 320000
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "ogg", "-show_streams", "-of", "json", "pipe:0"],
        input=flac, capture_output=True, check=True, timeout=10,
    )
    stream, = json.loads(probe.stdout)["streams"]
    assert (stream["codec_name"], stream["sample_rate"], stream["channels"]) == ("flac", "48000", 2)
