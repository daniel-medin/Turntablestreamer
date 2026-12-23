import time
from subprocess import CompletedProcess

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from turntablestreamer.audio import AudioEngine
from turntablestreamer.config import SettingsStore
from turntablestreamer.runtime import Appliance
from turntablestreamer.speakers import SimulatedSonos
from turntablestreamer.web import create_app
from turntablestreamer import web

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


def test_selected_room_follows_group_and_volume_stays_individual(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    with make_client(store) as client:
        def state():
            return client.get("/api/state").json()

        wait_for(lambda: state()["speakers"])
        client.put("/api/destinations", json={"selected": ["sim-kitchen"]}, headers=HEADERS)
        path = "/api/speakers/sim-kitchen/group"
        assert client.put(path, json={"coordinator": "sim-living"}, headers=HEADERS).status_code == 202
        group = {"sim-living", "sim-kitchen"}
        wait_for(lambda: set(state()["settings"]["selected"]) == group)
        client.post("/api/playback", json={"start": True}, headers=HEADERS)
        wait_for(lambda: set(state()["status"]["active"]) == group)
        client.patch("/api/speakers/sim-kitchen", json={"volume": 21, "mute": True}, headers=HEADERS)
        rooms = {room["id"]: room for room in state()["speakers"]}
        assert rooms["sim-kitchen"]["volume"] == 21 and rooms["sim-kitchen"]["muted"]
        assert rooms["sim-living"]["volume"] == 34 and not rooms["sim-living"]["muted"]
        client.put("/api/destinations", json={"selected": []}, headers=HEADERS)
        wait_for(lambda: not state()["status"]["active"])
        response = client.put("/api/destinations", json={"selected": ["sim-living"]}, headers=HEADERS)
        assert set(response.json()["selected"]) == group
        assert set(store.load().selected) == group


def test_added_room_can_be_deselected_without_stopping_the_record(tmp_path):
    with make_client(SettingsStore(tmp_path / "settings.json")) as client:
        def state():
            return client.get("/api/state").json()

        def kitchen():
            return next(room for room in state()["speakers"] if room["id"] == "sim-kitchen")

        def select(*rooms):
            response = client.put("/api/destinations", json={"selected": rooms}, headers=HEADERS)
            assert response.json()["selected"] == list(rooms)

        wait_for(lambda: state()["speakers"])
        select("sim-living")
        client.post("/api/playback", json={"start": True}, headers=HEADERS)
        wait_for(lambda: state()["status"]["active"] == ["sim-living"])
        select("sim-living", "sim-kitchen")
        wait_for(lambda: kitchen()["auto_joined"])
        assert kitchen()["coordinator"] == "sim-living"
        assert state()["status"]["active"] == ["sim-kitchen", "sim-living"]
        select("sim-living")
        wait_for(lambda: kitchen()["coordinator"] == "sim-kitchen")
        assert not kitchen()["auto_joined"]
        assert state()["status"]["active"] == ["sim-living"]


def test_end_alert_defaults_on_and_persists_independently(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.path.write_text('{"selected": ["sim-living"]}')
    with make_client(store) as client:
        before = client.get("/api/state").json()["settings"]
        assert before["end_alert"] is True
        for invalid in ({"enabled": 1}, {"enabled": False, "selected": []}):
            assert client.put("/api/end-alert", json=invalid, headers=HEADERS).status_code == 422
        body = {"enabled": False}
        assert client.put("/api/end-alert", json=body, headers=HEADERS).json() == body
        assert client.get("/api/state").json()["settings"] == before | {"end_alert": False}
    with make_client(store) as client:
        assert not client.get("/api/state").json()["settings"]["end_alert"]


def test_vinyl_eq_is_scoped_validated_and_persistent(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    eq = {"enabled": True, "gains_db": [-12, 1, 2.5, 12]}
    with make_client(store) as client:
        before = client.get("/api/state").json()["settings"]
        assert not before["vinyl_eq"]["enabled"]
        for invalid in ([0] * 5, [0] * 3, [0, 0, 0, 12.5], [0, 0.1, 0, 0], [0, False, 0, 0]):
            response = client.put("/api/vinyl-eq", json=eq | {"gains_db": invalid}, headers=HEADERS)
            assert response.status_code == 422
        assert client.put("/api/vinyl-eq", json=eq | {"audio": {}}, headers=HEADERS).status_code == 422
        assert client.put("/api/vinyl-eq", json=eq, headers=HEADERS).json() == eq
        assert client.get("/api/state").json()["settings"] == before | {"vinyl_eq": eq}
    assert store.load().vinyl_eq.model_dump(mode="json") == eq


def test_cross_origin_control_and_websocket_rejected(tmp_path):
    with make_client(SettingsStore(tmp_path / "settings.json")) as client:
        assert client.put("/api/automatic", json={"start": False}).status_code == 403
        headers = HEADERS | {"Origin": "http://localhost:8001"}
        assert client.put("/api/automatic", json={"start": False}, headers=headers).status_code == 403
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("ws://localhost/ws", headers={"Origin": "https://example.test"}):
                pass


def test_system_actions_require_an_explicit_supported_command(tmp_path):
    root = tmp_path / "requests"
    root.mkdir()
    appliance = Appliance(SettingsStore(tmp_path / "settings.json"), AudioEngine(None, True), SimulatedSonos())
    with TestClient(create_app(appliance, root), base_url="http://localhost") as client:
        assert client.post("/api/system", json={"action": "reboot", "confirmed": False}, headers=HEADERS).status_code == 422
        assert client.post("/api/system", json={"action": "anything", "confirmed": True}, headers=HEADERS).status_code == 422
        assert client.post("/api/system", json={"action": "restart", "confirmed": True}).status_code == 403
        command = {"action": "restart", "confirmed": True}
        assert client.post("/api/system", json=command, headers=HEADERS).status_code == 202
        assert list(root.iterdir()) == [root / "system-restart.request"]
        assert client.post("/api/system", json=command, headers=HEADERS).status_code == 409


def test_wifi_activation_only_accepts_saved_wireless_profiles(tmp_path, monkeypatch):
    ethernet = "75a1216a-9d1a-30cd-8aca-ace5526ec021"
    wifi = "daa36e76-27d7-4e8c-aeab-79cc6cf74422"
    profiles = (f"{ethernet}:802-3-ethernet:eth0:Wired\n"
                f"{wifi}:802-11-wireless::Test\\:Network\n").encode()
    monkeypatch.setattr(web.subprocess, "run", lambda command, **_: CompletedProcess(command, 0, stdout=profiles))
    assert web.wifi_profiles() == [{"id": wifi, "name": "Test:Network", "connected": False}]
    root = tmp_path / "requests"
    root.mkdir()
    appliance = Appliance(SettingsStore(tmp_path / "settings.json"), AudioEngine(None, True), SimulatedSonos())
    with TestClient(create_app(appliance, root), base_url="http://localhost") as client:
        path = "/api/network/wifi"
        assert client.post(path, json={"profile": "../invalid"}, headers=HEADERS).status_code == 422
        assert client.post(path, json={"profile": ethernet}, headers=HEADERS).status_code == 404
        assert client.post(path, json={"profile": wifi}).status_code == 403
        assert client.post(path, json={"profile": wifi}, headers=HEADERS).status_code == 202
        assert list(root.iterdir()) == [root / f"system-wifi-{wifi}.request"]


def test_network_status_skips_empty_address_entries(monkeypatch):
    output = b'[{"ifname":"eth0","addr_info":[{"local":"192.168.10.2"},{}]},{"ifname":"wlan0","addr_info":[{}]}]'
    monkeypatch.setattr(web.subprocess, "run", lambda command, **_: CompletedProcess(command, 0, stdout=output))
    assert web.network_status() == [{"interface": "eth0", "addresses": ["192.168.10.2"]}]
