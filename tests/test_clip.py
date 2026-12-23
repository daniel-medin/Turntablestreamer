import asyncio
import io
import wave
from unittest.mock import AsyncMock, Mock

from turntablestreamer.audio import AudioEngine
from turntablestreamer.config import Settings, SettingsStore
from turntablestreamer.runtime import Appliance
from turntablestreamer.speakers import Room, SimulatedSonos, Sonos, Transport
from turntablestreamer.tone import EndAlert


def test_clip_volume_is_relative_live_capped_and_independent_of_music(monkeypatch):
    output = Sonos()
    uri = "http://example.test/vinyl.mp3"
    volumes = [24, 23, 96, 0, 34]
    players = [Mock(volume=v, mute=i == 4) for i, v in enumerate(volumes)]
    for i, player in enumerate(players):
        uid = str(i)
        output.players[uid] = player
        output.rooms[uid] = Room(uid, uid, "0", 10, address="192.0.2." + str(i + 1))
    state = Transport(uri, "PLAYING", uri, frozenset(output.rooms))
    monkeypatch.setattr(output, "transport", lambda uid: state)
    monkeypatch.setattr(output, "_stream_url", lambda addr: uri)
    client = AsyncMock()
    client.play_clip.return_value = [{"success": True}, {}]
    monkeypatch.setattr("turntablestreamer.speakers.SonosWebsocket", Mock(return_value=client))
    assert output.alert_targets("0", "http://example.test/different") == []
    targets = output.alert_targets("0", uri)
    assert {room.id for room in targets} == {"0", "1", "2"}
    for room in targets:
        assert asyncio.run(output.play_alert(room))
    assert sorted(c.kwargs["volume"] for c in client.play_clip.await_args_list) == [33, 34, 100]
    assert [p.volume for p in players] == volumes and players[4].mute


def test_separate_clip_plays_once_and_fallback_cannot_loop():
    alert = EndAlert(48000)
    with wave.open(io.BytesIO(alert.wav())) as clip:
        assert clip.getframerate() == 48000
        assert clip.getnframes() == len(alert.cue)
    block = bytes(2400 * 4)
    notify = Mock(return_value=True)
    for i in range(1300):
        level = -19 if i < 80 else -43
        assert alert.process(block, level, True, notify) is block
    notify.assert_called_once()
    alert.mix_fallback()
    assert alert.process(block, -43, True, notify) != block
    notify.assert_called_once()


def test_manual_and_automatic_streams_stop_without_stopping_someone_elses_music(tmp_path):
    async def verify(manual, other_audio):
        audio = AudioEngine(None, True)
        audio.ready = audio.capturing = True
        output = SimulatedSonos()
        appliance = Appliance(SettingsStore(tmp_path / "test.json"), audio, output)
        appliance.settings = Settings(selected=("sim-living",))
        appliance.rooms = output.discover()
        for _ in range(60):
            audio._observe(-24)
        if manual:
            appliance.request_playback(True)
        await appliance.reconcile()
        assert "sim-living" in output.playing
        if other_audio:
            output.playing["sim-living"] = "other"
        audio.alert = EndAlert(48000)
        audio.alert.elapsed = 80
        appliance.wake.clear()
        for _ in range(599):
            audio._observe(-62)
        assert appliance.desired()
        audio._observe(-62)
        assert not appliance.desired() and not appliance.manual
        assert appliance.wake.is_set() and not audio.alert.pending
        await appliance.reconcile()
        assert output.playing == ({"sim-living": "other"} if other_audio else {})
    for manual in (False, True):
        for other_audio in (False, True):
            asyncio.run(verify(manual, other_audio))
