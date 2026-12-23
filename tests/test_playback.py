from dataclasses import replace
from unittest.mock import Mock

import soco

from turntablestreamer.playback import Playback
from turntablestreamer.speakers import SimulatedSonos, Sonos

BEAM = "sim-living"
KITCHEN = "sim-kitchen"


def reconcile(playback, output, selected=(BEAM,), *, desired=True, ready=True, interrupt=False):
    playback.reconcile(output.discover(), selected, desired=desired, ready=ready, interrupt=interrupt)


def test_auto_skips_other_audio_and_stop_respects_ownership():
    output = SimulatedSonos()
    playback = Playback(output)
    output.playing[BEAM] = "http://example.test/other.mp3"
    reconcile(playback, output)
    assert playback.notes[BEAM] == "Sonos is already in use"
    reconcile(playback, output, interrupt=True)
    assert output.playing[BEAM].endswith("/vinyl.mp3")
    output.playing[BEAM] = "http://example.test/new.mp3"
    reconcile(playback, output, interrupt=True)
    assert playback.notes[BEAM] == "Playback changed on Sonos"
    reconcile(playback, output, desired=False)
    assert output.playing[BEAM] == "http://example.test/new.mp3"


def test_group_starts_on_coordinator_and_can_stop_after_disconnect(monkeypatch):
    output = SimulatedSonos()
    playback = Playback(output)
    output.group(KITCHEN, BEAM)
    reconcile(playback, output, (KITCHEN,), ready=False)
    assert not output.playing
    reconcile(playback, output, (KITCHEN,))
    assert output.playing.keys() == {BEAM}
    reconcile(playback, output, (BEAM,))
    assert playback.active == {BEAM}
    original_stop = output.stop
    monkeypatch.setattr(output, "stop", Mock(side_effect=OSError))
    reconcile(playback, output, desired=False)
    assert playback.owned.keys() == {BEAM}
    monkeypatch.setattr(output, "stop", original_stop)
    reconcile(playback, output, desired=False)
    assert not playback.owned and not output.playing


def test_stale_group_does_not_redirect_playback_to_an_unselected_room():
    output = SimulatedSonos()
    playback = Playback(output)
    output.group(KITCHEN, BEAM)
    stale = output.discover()
    output.group(KITCHEN, None)
    playback.reconcile(stale, (KITCHEN,), desired=True, ready=True, interrupt=True)
    assert not output.playing
    reconcile(playback, output, (KITCHEN,))
    assert output.playing.keys() == {KITCHEN}


def test_sonos_adapter_plays_local_radio_and_uses_exact_transport_ownership(monkeypatch):
    player = Mock()
    player.uid = "beam"
    player.player_name = "Vardagsrum"
    player.ip_address = "192.168.10.15"
    player.volume = 32
    player.mute = False
    player.get_speaker_info.return_value = {"model_name": "Sonos Beam"}
    player.is_visible = True
    player.group.coordinator = player
    player.group.members = {player}
    player.get_current_transport_info.return_value = {"current_transport_state": "PLAYING"}
    monkeypatch.setattr(soco, "discover", lambda **kwargs: {player})
    output = Sonos()
    monkeypatch.setattr(output, "_stream_url", lambda addr: "http://192.168.10.2/vinyl.mp3")
    assert output.discover()["beam"].model == "Sonos Beam"
    uri = "http://192.168.10.2/vinyl.mp3"
    player.avTransport.GetMediaInfo.return_value = {"CurrentURI": "x-rincon-mp3radio://192.168.10.2/vinyl.mp3"}
    assert output.transport("beam").members == {"beam"}
    output.start("beam", uri)
    player.play_uri.assert_called_once_with(uri, title="Turntablestreamer", force_radio=True)
    output.stop("beam", uri)
    player.stop.assert_called_once()
    player.avTransport.GetMediaInfo.return_value = {"CurrentURI": "http://192.168.10.2/other.mp3"}
    output.stop("beam", uri)
    player.stop.assert_called_once()
    monkeypatch.setattr(soco, "discover", lambda **kwargs: set())
    assert output.discover()["beam"] == replace(output.rooms["beam"], available=False)
