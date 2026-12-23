import asyncio
import logging
import socket
from dataclasses import dataclass, replace
from urllib.parse import urljoin
from typing import Protocol

import soco
from sonos_websocket import SonosWebsocket
from sonos_websocket.exception import SonosWebsocketError
from requests import RequestException
from soco.exceptions import SoCoException

from .streaming import MOUNT

LOG = logging.getLogger(__name__)
NETWORK_ERRORS = (OSError, RequestException, SoCoException)
IDLE = {"STOPPED", "NO_MEDIA_PRESENT"}


class SpeakerError(Exception):
    pass


OUTPUT_ERRORS = (*NETWORK_ERRORS, SpeakerError)


@dataclass(frozen=True)
class Room:
    id: str
    name: str
    coordinator: str
    volume: int
    muted: bool = False
    available: bool = True
    address: str = ""
    model: str = ""


@dataclass(frozen=True)
class Transport:
    uri: str
    state: str
    stream_uri: str
    members: frozenset[str]


def stream_key(uri: str) -> str:
    """Compare equivalent SoCo HTTP and radio transport URIs."""
    for scheme in ("http:", "x-rincon-mp3radio:"):
        if uri.startswith(scheme):
            return uri[len(scheme):].lstrip("/")
    return uri


class SpeakerOutput(Protocol):
    def discover(self) -> dict[str, Room]: ...
    def transport(self, room_id: str) -> Transport: ...
    def start(self, room_id: str, uri: str) -> None: ...
    def stop(self, room_id: str, uri: str) -> None: ...
    def adjust(self, room_id: str, volume: int | None, mute: bool | None) -> Room: ...
    def alert_targets(self, coordinator: str, uri: str) -> list[Room]: ...
    async def play_alert(self, room: Room) -> bool: ...
    def group(self, room_id: str, coordinator_id: str | None, *, expected_coordinator: str | None = None) -> None: ...


class Sonos:
    def __init__(self, stream_port: int = 80):
        soco.config.REQUEST_TIMEOUT = 3
        self.stream_port = stream_port
        self.rooms: dict[str, Room] = {}
        self.players: dict[str, soco.SoCo] = {}

    def discover(self) -> dict[str, Room]:
        rooms = {uid: replace(room, available=False) for uid, room in self.rooms.items()}
        players = soco.discover(timeout=2, allow_network_scan=False) or set()
        for player in players:
            try:
                room = self._describe(player)
            except NETWORK_ERRORS as exc:
                LOG.warning("Could not read Sonos room at %s (%s)", player.ip_address, type(exc).__name__)
                continue
            rooms[room.id] = room
            self.players[room.id] = player
        self.rooms = rooms
        return rooms.copy()

    def _describe(self, player) -> Room:
        group = player.group
        if group is None:
            raise OSError("Sonos group unavailable")
        try:
            model = (player.get_speaker_info(timeout=2) or {}).get("model_name") or ""
        except NETWORK_ERRORS:
            model = ""
        return Room(player.uid, player.player_name, group.coordinator.uid, player.volume,
                    player.mute, address=player.ip_address, model=model)

    def _player(self, room_id: str):
        if room_id not in self.players:
            raise SpeakerError("Speaker unavailable")
        return self.players[room_id]

    def _coordinator(self, room_id: str):
        player = self._player(room_id)
        group = player.group
        if group is None:
            raise OSError("Sonos group unavailable")
        if group.coordinator.uid != room_id:
            raise SpeakerError("The Sonos group changed. Try again after discovery.")
        return player, group

    def _stream_url(self, address: str) -> str:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect((address, 1400))
            local = route.getsockname()[0]
        port = f":{self.stream_port}" if self.stream_port != 80 else ""
        return f"http://{local}{port}{MOUNT}"

    def transport(self, room_id: str) -> Transport:
        player, group = self._coordinator(room_id)
        uri = player.avTransport.GetMediaInfo([("InstanceID", 0)])["CurrentURI"]
        state = player.get_current_transport_info()["current_transport_state"]
        members = frozenset(member.uid for member in group.members if member.is_visible)
        return Transport(uri, state, self._stream_url(player.ip_address), members)

    def start(self, room_id: str, uri: str) -> None:
        player, _ = self._coordinator(room_id)
        player.play_uri(uri, title="Turntablestreamer", force_radio=True)

    def stop(self, room_id: str, uri: str) -> None:
        player, _ = self._coordinator(room_id)
        current = player.avTransport.GetMediaInfo([("InstanceID", 0)])["CurrentURI"]
        if stream_key(current) == stream_key(uri):
            player.stop()

    def alert_targets(self, coordinator: str, uri: str) -> list[Room]:
        current = self.transport(coordinator)
        if current.state != "PLAYING" or stream_key(current.uri) != stream_key(uri):
            return []
        targets = []
        for uid in current.members:
            if uid not in self.rooms:
                continue
            player = self._player(uid)
            room = replace(self.rooms[uid], volume=player.volume, muted=player.mute)
            if room.coordinator == coordinator and room.volume and not room.muted:
                targets.append(room)
        return targets

    async def play_alert(self, room: Room) -> bool:
        # The clip has its own volume. Never change the speaker's music level.
        client = SonosWebsocket(room.address, player_id=room.id, timeout=2)
        try:
            url = urljoin(self._stream_url(room.address), "/end-alert.wav")
            async with asyncio.timeout(3):
                header, _ = await client.play_clip(url, volume=min(room.volume + 10, 100))
            return bool(header.get("success"))
        except (SonosWebsocketError, OSError, ValueError, TimeoutError) as exc:
            LOG.warning("Sonos clip failed (%s)", type(exc).__name__)
            return False
        finally:
            await client.close()

    def adjust(self, room_id: str, volume: int | None, mute: bool | None) -> Room:
        player = self._player(room_id)
        if volume is not None:
            player.volume = volume
        if mute is not None:
            player.mute = mute
        room = self._describe(player)
        self.rooms[room.id] = room
        return room

    def group(self, room_id: str, coordinator_id: str | None, *, expected_coordinator: str | None = None) -> None:
        speaker = self._player(room_id)
        group = speaker.group
        if group is None:
            raise SpeakerError("The Sonos group is unavailable")
        if expected_coordinator is not None and group.coordinator.uid != expected_coordinator:
            raise SpeakerError("The Sonos group changed")
        if coordinator_id is None:
            speaker.unjoin()
            return
        if group.coordinator.uid == coordinator_id:
            return
        if group.coordinator.uid == room_id and sum(member.is_visible for member in group.members) > 1:
            raise SpeakerError("Ungroup this coordinator's rooms before moving it")
        lead, _ = self._coordinator(coordinator_id)
        speaker.join(lead)


class SimulatedSonos:
    def __init__(self):
        self.rooms = {
            "sim-living": Room("sim-living", "Vardagsrum", "sim-living", 34, model="Sonos Beam"),
            "sim-kitchen": Room("sim-kitchen", "Kök", "sim-kitchen", 26, model="Sonos One"),
            "sim-study": Room("sim-study", "Arbetsrum", "sim-study", 20, available=False, model="Sonos Roam"),
        }
        self.playing: dict[str, str] = {}

    def discover(self) -> dict[str, Room]:
        return self.rooms.copy()

    def _room(self, room_id: str) -> Room:
        room = self.rooms.get(room_id)
        if room is None or not room.available:
            raise SpeakerError("Simulated speaker unavailable")
        return room

    def transport(self, room_id: str) -> Transport:
        self._room(room_id)
        uri = self.playing.get(room_id, "")
        members = frozenset(room.id for room in self.rooms.values() if room.coordinator == room_id)
        return Transport(uri, "PLAYING" if uri else "STOPPED", "http://127.0.0.1" + MOUNT, members)

    def start(self, room_id: str, uri: str) -> None:
        self._room(room_id)
        self.playing[room_id] = uri

    def stop(self, room_id: str, uri: str) -> None:
        if self.playing.get(room_id) == uri:
            self.playing.pop(room_id)

    def alert_targets(self, coordinator: str, uri: str) -> list[Room]:
        return []

    async def play_alert(self, room: Room) -> bool:
        return False

    def adjust(self, room_id: str, volume: int | None, mute: bool | None) -> Room:
        room = self._room(room_id)
        room = replace(room, volume=room.volume if volume is None else volume,
                       muted=room.muted if mute is None else mute)
        self.rooms[room_id] = room
        return room

    def group(self, room_id: str, coordinator_id: str | None, *, expected_coordinator: str | None = None) -> None:
        room = self._room(room_id)
        if expected_coordinator is not None and room.coordinator != expected_coordinator:
            raise SpeakerError("The Sonos group changed")
        destination = self._room(coordinator_id).coordinator if coordinator_id else room.id
        if coordinator_id and destination != coordinator_id:
            raise SpeakerError("The destination group changed")
        if room.id == room.coordinator and destination != room.id:
            if any(other.id != room.id and other.coordinator == room.id for other in self.rooms.values()):
                raise SpeakerError("Ungroup this coordinator's rooms before moving it")
            self.playing.pop(room.id, None)
        self.rooms[room_id] = replace(room, coordinator=destination)
