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
from turntablestreamer.config import AudioSettings, AutomaticSettings
from turntablestreamer.streaming import MOUNT, Icecast, stop_process


def test_stereo_pcm_reaches_real_icecast_as_mp3(tmp_path, monkeypatch):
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
    settings = AudioSettings(sample_rate=48000, bitrate=320)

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

    def read_stream():
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request("GET", MOUNT)
            response = connection.getresponse()
            assert response.status == 200
            assert response.getheader("Content-Type").startswith("audio/mpeg")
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
                while not engine.ready and server.returncode is None and time.monotonic() < deadline:
                    await asyncio.sleep(0.05)
                assert engine.ready, log_path.read_text(errors="replace")
                pcm_levels = engine.status()["meters"]
                assert pcm_levels[0]["rms"] > pcm_levels[1]["rms"] + 8
                return await asyncio.to_thread(read_stream)
            finally:
                await engine.close()
                await stop_process(server)

    audio = asyncio.run(verify())
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-f", "mp3", "-show_streams", "-of", "json", "pipe:0"],
        input=audio, capture_output=True, check=True, timeout=10,
    )
    stream, = json.loads(probe.stdout)["streams"]
    assert stream["codec_name"] == "mp3"
    assert int(stream["sample_rate"]) == 48000
    assert stream["channels"] == 2
    assert int(stream["bit_rate"]) == 320000
