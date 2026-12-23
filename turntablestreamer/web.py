import asyncio
import json
import logging
import os
import re
import socket
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.websockets import WebSocketState

from .config import AudioSettings, AutomaticSettings, SettingsModel, SpeakerId, VinylEQ
from .airplay import API_ERRORS
from .runtime import Appliance
from .speakers import OUTPUT_ERRORS, SpeakerError

STATIC = Path(__file__).with_name("static")
LOG = logging.getLogger(__name__)


class Destinations(SettingsModel):
    selected: tuple[SpeakerId, ...] = Field(max_length=32)


class AudioConfiguration(SettingsModel):
    audio: AudioSettings
    automatic: AutomaticSettings


class PlaybackCommand(SettingsModel):
    start: bool


class EndAlertControl(SettingsModel):
    enabled: bool = Field(strict=True)


class SpeakerControl(SettingsModel):
    volume: Annotated[int, Field(ge=0, le=100)] | None = None
    mute: bool | None = None


class GroupCommand(SettingsModel):
    coordinator: SpeakerId | None


class AirPlayControl(SettingsModel):
    volume: Annotated[int, Field(ge=0, le=100)] | None = None
    pin: Annotated[str, Field(pattern=r"^[0-9]{4,8}$")] | None = None


class Maintenance(SettingsModel):
    action: Literal["restart", "reboot", "shutdown"]
    confirmed: Literal[True]


class WifiConnection(SettingsModel):
    profile: UUID


def same_origin(origin: str, host: str, scheme: str) -> bool:
    try:
        parsed = urlsplit(origin)
        default_port = 443 if scheme == "https" else 80
        expected = urlsplit(f"{scheme}://{host}")
        return (parsed.scheme == scheme and parsed.hostname is not None
                and parsed.hostname == expected.hostname
                and (parsed.port or default_port) == (expected.port or default_port)
                and parsed.username is None
                and not (parsed.path or parsed.query or parsed.fragment))
    except ValueError:
        return False


def create_app(appliance: Appliance, maintenance: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        await appliance.open()
        try:
            yield
        finally:
            await appliance.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    if appliance.audio.simulated:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def protect_browser_controls(request: Request, call_next):
        if request.method not in {"GET", "HEAD"}:
            origin = request.headers.get("origin")
            host = request.headers.get("host", "")
            if (request.headers.get("X-Turntablestreamer") != "control" or
                (origin is not None and not same_origin(origin, host, request.url.scheme))):
                return JSONResponse({"detail": "Same-origin control request required"}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.api_route("/end-alert.wav", methods=["GET", "HEAD"])
    async def end_alert_wav():
        if appliance.audio.alert is None:
            raise HTTPException(404)
        return Response(appliance.audio.alert.wav(), media_type="audio/wav")

    @app.get("/api/state")
    async def state():
        return appliance.snapshot()

    @app.get("/api/diagnostics")
    async def diagnostics():
        network = []
        profiles = []
        if not appliance.audio.simulated:
            network, profiles = await asyncio.gather(
                asyncio.to_thread(network_status), asyncio.to_thread(wifi_profiles),
            )
        return {
            "hostname": socket.gethostname(),
            "network": network,
            "wifi_profiles": profiles,
            "maintenance": maintenance is not None,
            "stream_path": None if appliance.audio.simulated else "/vinyl.mp3",
            "logs": appliance.logs.snapshot(),
        }

    @app.post("/api/system", status_code=202)
    async def system_action(body: Maintenance):
        return await queue_system_request(body.action)

    @app.post("/api/network/wifi", status_code=202)
    async def activate_wifi(body: WifiConnection):
        if maintenance is None:
            raise HTTPException(404)
        profiles = await asyncio.to_thread(wifi_profiles)
        if not any(profile["id"] == str(body.profile) for profile in profiles):
            raise HTTPException(404, "Wi-Fi profile unavailable")
        await queue_system_request(f"wifi-{body.profile}")
        return {"requested": str(body.profile)}

    async def queue_system_request(action: str):
        if maintenance is None:
            raise HTTPException(404)
        try:
            await asyncio.to_thread(request_maintenance, maintenance, action)
        except FileExistsError as exc:
            raise HTTPException(409, "A maintenance request is already pending") from exc
        except OSError as exc:
            LOG.warning("Could not request system maintenance (%s)", type(exc).__name__)
            raise HTTPException(503, "System maintenance unavailable") from exc
        return {"requested": action}

    @app.put("/api/settings")
    async def settings(body: AudioConfiguration):
        async with appliance.lock:
            return await appliance.update(audio=body.audio, automatic=body.automatic)

    @app.put("/api/vinyl-eq")
    async def vinyl_eq(body: VinylEQ):
        async with appliance.lock:
            return (await appliance.update(vinyl_eq=body)).vinyl_eq

    @app.put("/api/end-alert")
    async def end_alert(body: EndAlertControl):
        async with appliance.lock:
            await appliance.update(end_alert=body.enabled)
            return body

    @app.put("/api/automatic")
    async def automatic(body: PlaybackCommand):
        async with appliance.lock:
            settings = appliance.settings.automatic.model_copy(update={"enabled": body.start})
            return await appliance.update(automatic=settings)

    @app.put("/api/destinations")
    async def destinations(body: Destinations):
        async with appliance.lock:
            selected = appliance.selected_rooms(body.selected)
            if len(selected) > 32:
                raise HTTPException(422, "Sonos supports up to 32 selected rooms")
            return await appliance.update(selected=selected)

    @app.put("/api/airplay/destinations")
    async def airplay_destinations(body: Destinations):
        if appliance.airplay is None:
            raise HTTPException(404)
        async with appliance.lock:
            return await appliance.update(selected_airplay=tuple(dict.fromkeys(body.selected)))

    @app.patch("/api/airplay/{output_id}")
    async def airplay_control(output_id: SpeakerId, body: AirPlayControl):
        if appliance.airplay is None:
            raise HTTPException(404)
        async with appliance.lock:
            try:
                await appliance.airplay.control(output_id, body.model_dump(exclude_none=True))
            except API_ERRORS as exc:
                raise HTTPException(503, "OwnTone could not update that AirPlay destination") from exc
        return {"ok": True}

    @app.post("/api/playback", status_code=202)
    async def playback(body: PlaybackCommand):
        async with appliance.lock:
            if body.start and not appliance.has_destinations():
                raise HTTPException(409, "Select at least one speaker")
            appliance.request_playback(body.start)
        return {"requested": body.start}

    @app.post("/api/discovery", status_code=202)
    async def discover():
        appliance.discovery_requested = True
        appliance.wake.set()
        return {"requested": True}

    @app.patch("/api/speakers/{room_id}")
    async def adjust(room_id: SpeakerId, body: SpeakerControl):
        async with appliance.lock:
            try:
                room = await asyncio.to_thread(appliance.playback.adjust, room_id, body.volume, body.mute)
            except OUTPUT_ERRORS as exc:
                raise output_failure(exc) from exc
            appliance.rooms[room.id] = room
            if body.volume is not None and room_id in appliance.playback.active:
                asyncio.get_running_loop().call_later(0.35, appliance.wake.set)
            return room

    @app.put("/api/speakers/{room_id}/group", status_code=202)
    async def group(room_id: SpeakerId, body: GroupCommand):
        async with appliance.lock:
            selected = appliance.selected_rooms(appliance.settings.selected)
            try:
                await asyncio.to_thread(appliance.output.group, room_id, body.coordinator)
            except OUTPUT_ERRORS as exc:
                raise output_failure(exc) from exc
            appliance.playback.joined.pop(room_id, None)
            if body.coordinator is None and room_id in selected and appliance.desired():
                # Leaving a playing group is also a request to stop following it.
                await appliance.update(selected=tuple(uid for uid in selected if uid != room_id))
            appliance.discovery_requested = True
            appliance.wake.set()
        return {"requested": True}

    @app.put("/api/simulation")
    async def simulation(body: PlaybackCommand):
        if not appliance.audio.simulated:
            raise HTTPException(404)
        appliance.audio.simulated_input = body.start
        return {"signal": body.start}

    @app.websocket("/ws")
    async def live(websocket: WebSocket):
        scheme = "https" if websocket.url.scheme == "wss" else "http"
        if not same_origin(websocket.headers.get("origin", ""), websocket.headers.get("host", ""), scheme):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            while websocket.client_state == WebSocketState.CONNECTED:
                await websocket.send_json(appliance.status())
                try:
                    await asyncio.wait_for(websocket.receive(), 0.125)
                except TimeoutError:
                    pass
        except (WebSocketDisconnect, OSError):
            pass

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def output_failure(exc: Exception) -> HTTPException:
    if isinstance(exc, SpeakerError):
        return HTTPException(409, str(exc))
    LOG.warning("Speaker control failed (%s)", type(exc).__name__)
    return HTTPException(503, "Speaker did not respond")


def network_status() -> list[dict]:
    try:
        result = subprocess.run(["ip", "-j", "address", "show", "scope", "global"],
                                capture_output=True, check=True, timeout=1)
        interfaces = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    links = []
    for interface in interfaces:
        addresses = [info["local"] for info in interface.get("addr_info", []) if "local" in info]
        if addresses:
            links.append({"interface": interface["ifname"], "addresses": addresses})
    return links


def wifi_profiles() -> list[dict]:
    try:
        result = subprocess.run(
            ["nmcli", "-t", "--escape", "yes", "-f", "UUID,TYPE,DEVICE,NAME", "connection", "show"],
            env=os.environ | {"LC_ALL": "C.UTF-8"}, capture_output=True, check=True, timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    profiles = []
    for row in result.stdout.decode("utf-8", errors="replace").splitlines():
        fields = row.split(":", 3)
        if len(fields) != 4:
            continue
        uid, kind, device, name = fields
        if kind == "802-11-wireless":
            profiles.append({"id": uid, "name": re.sub(r"\\([:\\])", r"\1", name),
                             "connected": device == "wlan0"})
    return profiles


def request_maintenance(directory: Path, action: str) -> None:
    fd = os.open(directory / f"system-{action}.request", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
