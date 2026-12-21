import asyncio
import logging
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.websockets import WebSocketState

from .config import AudioSettings, AutomaticSettings, SettingsModel, SpeakerId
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


class SpeakerControl(SettingsModel):
    volume: Annotated[int, Field(ge=0, le=100)] | None = None
    mute: bool | None = None


class GroupCommand(SettingsModel):
    coordinator: SpeakerId | None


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


def create_app(appliance: Appliance) -> FastAPI:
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

    @app.get("/api/state")
    async def state():
        return appliance.snapshot()

    @app.get("/api/diagnostics")
    async def diagnostics():
        return {
            "hostname": socket.gethostname(),
            "stream_path": None if appliance.audio.simulated else "/vinyl.mp3",
            "logs": appliance.logs.snapshot(),
        }

    @app.put("/api/settings")
    async def settings(body: AudioConfiguration):
        async with appliance.lock:
            return await appliance.update(audio=body.audio, automatic=body.automatic)

    @app.put("/api/automatic")
    async def automatic(body: PlaybackCommand):
        async with appliance.lock:
            settings = appliance.settings.automatic.model_copy(update={"enabled": body.start})
            return await appliance.update(automatic=settings)

    @app.put("/api/destinations")
    async def destinations(body: Destinations):
        async with appliance.lock:
            return await appliance.update(selected=tuple(dict.fromkeys(body.selected)))

    @app.post("/api/playback", status_code=202)
    async def playback(body: PlaybackCommand):
        async with appliance.lock:
            if body.start and not appliance.settings.selected:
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
                room = await asyncio.to_thread(appliance.output.adjust, room_id, body.volume, body.mute)
            except OUTPUT_ERRORS as exc:
                raise output_failure(exc) from exc
            appliance.rooms[room.id] = room
            return room

    @app.put("/api/speakers/{room_id}/group", status_code=202)
    async def group(room_id: SpeakerId, body: GroupCommand):
        async with appliance.lock:
            try:
                await asyncio.to_thread(appliance.output.group, room_id, body.coordinator)
            except OUTPUT_ERRORS as exc:
                raise output_failure(exc) from exc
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
