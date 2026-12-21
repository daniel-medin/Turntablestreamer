import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from turntablestreamer.audio import AudioEngine
from turntablestreamer.config import SettingsStore
from turntablestreamer.runtime import Appliance
from turntablestreamer.speakers import SimulatedSonos
from turntablestreamer.web import create_app

HEADERS = {"X-Turntablestreamer": "control", "Origin": "http://localhost"}


def wait_for(predicate):
    limit = time.monotonic() + 5
    while time.monotonic() < limit:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    pytest.fail("Simulated appliance did not reach the expected state")


def make_client(store):
    output = SimulatedSonos()
    app = create_app(Appliance(store, AudioEngine(None, True), output))
    return TestClient(app, base_url="http://localhost")


def test_simulated_dashboard_controls_and_persistence(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    with make_client(store) as client:
        assert client.get("/").status_code == 200
        assert client.get("/static/app.js").status_code == 200
        wait_for(lambda: client.get("/api/state").json()["speakers"])
        assert client.post("/api/playback", json={"start": True}, headers=HEADERS).status_code == 409
        assert client.put("/api/automatic", json={"start": False}, headers=HEADERS).status_code == 200
        assert client.put("/api/destinations", json={"selected": ["sim-living"]}, headers=HEADERS).status_code == 200
        assert client.post("/api/playback", json={"start": True}, headers=HEADERS).status_code == 202
        with client.websocket_connect("ws://localhost/ws", headers={"Origin": "http://localhost:80"}) as live:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status = live.receive_json()
                if status["active"]:
                    break
            assert status["active"] == ["sim-living"]
            assert status["simulated"] and len(status["meters"]) == 2
        assert client.patch("/api/speakers/sim-living", json={"volume": 120}, headers=HEADERS).status_code == 422
        response = client.patch("/api/speakers/sim-living", json={"volume": 18, "mute": True}, headers=HEADERS)
        assert response.json()["volume"] == 18 and response.json()["muted"]
        client.post("/api/playback", json={"start": False}, headers=HEADERS)
        wait_for(lambda: not client.get("/api/state").json()["status"]["active"])
    with make_client(store) as client:
        assert client.get("/api/state").json()["settings"]["selected"] == ["sim-living"]
        assert not client.get("/api/state").json()["settings"]["automatic"]["enabled"]


def test_cross_origin_control_and_websocket_rejected(tmp_path):
    with make_client(SettingsStore(tmp_path / "settings.json")) as client:
        assert client.put("/api/automatic", json={"start": False}).status_code == 403
        headers = HEADERS | {"Origin": "http://localhost:8001"}
        assert client.put("/api/automatic", json={"start": False}, headers=headers).status_code == 403
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("ws://localhost/ws", headers={"Origin": "https://example.test"}):
                pass
