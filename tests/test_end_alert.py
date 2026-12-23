import numpy as np
import pytest

from turntablestreamer.config import AutomaticSettings
from turntablestreamer.signal import SignalDetector
from turntablestreamer.tone import EndAlert


@pytest.mark.parametrize("rate", [32000, 44100, 48000])
@pytest.mark.parametrize("music,groove", [(-21, -35), (-35, -51), (-25, -62)])
def test_three_beeps_after_a_minute_then_every_30_seconds_despite_pops(rate, music, groove):
    alert = EndAlert(rate)
    silence = bytes(4 * (rate // 20))
    for _ in range(1400):
        assert alert.process(silence, groove, True) is silence  # No music yet.
    for _ in range(200):
        alert.process(silence, music, True)
    for i in range(151 * 20):
        # One loud pop per revolution, including during the cue.
        level = -9 if i % 36 == 0 or i % 600 == 1 else groove
        output = alert.process(silence, level, True)
        if i >= 1200 and i % 600 < 10:
            if i % 600 == 0:
                pcm = b""
            pcm += output
            if i % 600 == 9:
                stereo = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2)
                assert np.array_equal(stereo[:, 0], stereo[:, 1])
                assert 2500 <= np.max(np.abs(stereo)) <= 2600
                for start_ms in (0, 160, 320):
                    start = rate * start_ms // 1000
                    end = start + rate * 90 // 1000
                    assert np.std(stereo[start:end]) > 1600
                    assert not stereo[end:end + rate * 70 // 1000].any()
        else:
            assert output is silence
        if i == 1199 or i == 1799:
            assert alert.next_beep == 30


@pytest.mark.parametrize("rpm", [100/3, 45])
def test_repeating_noisy_groove_with_small_level_drop(rpm):
    alert = EndAlert(48000)
    block = bytes(2400 * 4)
    for _ in range(400):
        alert.process(block, -21, True)
    starts = []
    for i in range(110 * 20):
        # Just 7 dB quieter than the music. One click per turn.
        level = -10 if (i * rpm / 1200) % 1 < 0.045 else -28
        if alert.process(block, level, True) is not block and alert.offset == 2400:
            starts.append(i)
    assert starts == [60 * 20, 90 * 20]


@pytest.mark.parametrize("event", ["lift", "music", "disable"])
def test_alert_stops_and_does_not_restart_from_a_single_click(event):
    alert = EndAlert(48000)
    block = bytes(2400 * 4)
    for _ in range(60):
        alert.process(block, -21, True)
    for _ in range(1220):
        alert.process(block, -55, True)
    assert alert.next_beep == 29
    for _ in range(200):
        alert.process(block, -72 if event == "lift" else -22, event != "disable")
    assert alert.next_beep is None
    for i in range(2000):
        level = -18 if i == 800 else -71 if event == "lift" else -24
        assert alert.process(block, level, True) is block


def test_dynamic_music_and_short_pauses_do_not_trigger():
    alert = EndAlert(48000)
    block = bytes(2400 * 4)
    rng = np.random.default_rng(42)
    for i in range(5000):
        level = -56 if i % 900 > 650 else rng.normal(-29, 6)
        assert alert.process(block, level, True) is block


def test_automatic_stop_waits_for_repeated_reminders_then_releases_on_lift():
    settings = AutomaticSettings(silence_seconds=3)
    detector = SignalDetector()
    alert = EndAlert(48000)
    block = bytes(2400 * 4)
    for i in range(3100):
        level = -20 if i < 80 else -55 if i < 2900 else -72
        alert.process(block, level, True)
        detector.update(level, 0.05, settings, hold=alert.pending)
        if 80 <= i < 2900:
            assert detector.present
    assert not detector.present
