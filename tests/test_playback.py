from dataclasses import replace
from unittest.mock import Mock

import pytest
import soco

from turntablestreamer.playback import Playback
from turntablestreamer.speakers import SimulatedSonos, Sonos

BEAM = "sim-living"
KITCHEN = "sim-kitchen"
EXTRA = "sim-study"


def reconcile(playback, output, selected=(BEAM,), *, desired=True, ready=True, interrupt=False):
    playback.reconcile(output.discover(), selected, desired=desired, ready=ready, interrupt=interrupt)


TV = "x-sonos-htastream:beam:spdif"


def playing_group():
    output = SimulatedSonos()
    output.group(KITCHEN, BEAM)
    playback = Playback(output)
    reconcile(playback, output)
    reconcile(playback, output)
    return playback, output


def test_volume_recovers_once_if_tv_takes_over_during_adjustment():
    playback, output = playing_group()
    vinyl = output.playing[BEAM]
    kitchen = output.rooms[KITCHEN]
    playback.adjust(BEAM, 28, None)
    reconcile(playback, output)
    output.playing[BEAM] = TV
    playback.adjust(BEAM, 27, None)  # repeated arrow while the TV is taking over
    reconcile(playback, output)
    assert output.playing == {BEAM: vinyl}
    assert output.rooms[BEAM].volume == 27 and not output.rooms[BEAM].muted
    assert output.rooms[KITCHEN] == kitchen
    reconcile(playback, output)
    assert playback.active == {BEAM}
    output.playing[BEAM] = TV
    reconcile(playback, output, interrupt=True)
    assert output.playing[BEAM] == TV


@pytest.mark.parametrize("event", [
    "already_tv", "expired", "changed_group", "mute", "member", "other_music", "stopped",
    "paused", "unverified", "start_failed", "stream_down",
])
def test_volume_cannot_reclaim_other_playback(event, monkeypatch):
    playback, output = playing_group()
    clock = Mock(return_value=100)
    monkeypatch.setattr("turntablestreamer.playback.time", Mock(monotonic=clock))
    if event == "already_tv":
        output.playing[BEAM] = TV
    with monkeypatch.context() as patch:
        if event == "unverified":
            patch.setattr(output, "transport", Mock(side_effect=TimeoutError))
        if event == "mute":
            playback.adjust(BEAM, None, True)
        else:
            playback.adjust(KITCHEN if event == "member" else BEAM, 28, None)
    if event == "expired":
        clock.return_value += 4
    if event == "changed_group":
        output.group(KITCHEN, None)
    if event == "paused":
        paused = replace(output.transport(BEAM), state="PAUSED_PLAYBACK")
        with monkeypatch.context() as patch:
            patch.setattr(output, "transport", lambda uid: paused)
            reconcile(playback, output)
    if event == "stream_down":
        reconcile(playback, output, ready=False)
    new_source = "http://example.test/other.mp3" if event == "other_music" else TV
    output.playing[BEAM] = new_source
    if event == "start_failed":
        monkeypatch.setattr(output, "start", Mock(side_effect=TimeoutError))
    for _ in range(2):
        reconcile(playback, output, desired=event != "stopped", interrupt=True)
    assert output.playing[BEAM] == new_source
    if event == "start_failed":
        output.start.assert_called_once()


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


def test_add_and_remove_extra_room_preserves_original_group_and_levels():
    output = SimulatedSonos()
    playback = Playback(output)
    output.group(KITCHEN, BEAM)
    output.rooms[EXTRA] = replace(output.rooms[EXTRA], available=True, muted=True)
    original = output.discover()
    output.start = Mock(wraps=output.start)
    reconcile(playback, output, (KITCHEN,))
    reconcile(playback, output, (EXTRA, KITCHEN, BEAM))
    assert playback.joined == {EXTRA: BEAM}
    assert output.rooms[EXTRA] == replace(original[EXTRA], coordinator=BEAM)
    assert output.playing.keys() == {BEAM}
    reconcile(playback, output, (KITCHEN, BEAM))
    assert output.rooms == original and not playback.joined
    assert output.playing.keys() == {BEAM}
    reconcile(playback, output, (KITCHEN, EXTRA))
    reconcile(playback, output, desired=False)
    assert output.rooms == original and not output.playing
    output.start.assert_called_once()


def test_simultaneous_start_never_opens_second_stream_even_on_join_failure(monkeypatch):
    output = SimulatedSonos()
    playback = Playback(output)
    both = (KITCHEN, BEAM)
    reconcile(playback, output, both)
    assert output.playing.keys() == {KITCHEN}
    with monkeypatch.context() as patch:
        patch.setattr(output, "group", Mock(side_effect=OSError))
        reconcile(playback, output, both)
        assert BEAM in playback.notes and not playback.joined
        assert output.playing.keys() == {KITCHEN}
    reconcile(playback, output, both)
    assert playback.joined == {BEAM: KITCHEN}
    assert output.playing.keys() == {KITCHEN}


def test_automatic_join_respects_other_audio_and_external_changes():
    output = SimulatedSonos()
    playback = Playback(output)
    reconcile(playback, output)
    output.playing[KITCHEN] = "http://example.test/other.mp3"
    reconcile(playback, output, (BEAM, KITCHEN))
    assert playback.notes[KITCHEN] == "Sonos is already in use"
    assert output.rooms[KITCHEN].coordinator == KITCHEN
    output.playing.pop(KITCHEN)
    reconcile(playback, output, (BEAM, KITCHEN))
    assert playback.joined == {KITCHEN: BEAM}
    output.playing[BEAM] = "x-sonos-htastream:tv"
    reconcile(playback, output, desired=False)
    assert output.rooms[KITCHEN].coordinator == BEAM
    assert output.playing[BEAM] == "x-sonos-htastream:tv"


def test_leader_timeout_does_not_start_a_parallel_stream(monkeypatch):
    output = SimulatedSonos()
    playback = Playback(output)
    reconcile(playback, output)
    transport = output.transport

    def intermittent(room_id):
        if room_id == BEAM:
            raise TimeoutError
        return transport(room_id)

    monkeypatch.setattr(output, "transport", intermittent)
    reconcile(playback, output, (KITCHEN, BEAM))
    assert BEAM in playback.notes
    assert output.playing.keys() == {BEAM}


def test_existing_groups_are_never_dismantled_or_started_out_of_sync():
    output = SimulatedSonos()
    playback = Playback(output)
    output.group(KITCHEN, BEAM)
    output.rooms[EXTRA] = replace(output.rooms[EXTRA], available=True)
    output.rooms["fourth"] = replace(output.rooms[EXTRA], id="fourth")
    original = output.discover()
    for _ in range(2):
        reconcile(playback, output, (KITCHEN, EXTRA), interrupt=True)
    assert output.rooms == original and not playback.joined
    assert output.playing.keys() == {BEAM}
    assert playback.notes[EXTRA] == "Separate Sonos group"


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
