import numpy as np
import pytest

from turntablestreamer.config import AutomaticSettings
from turntablestreamer.signal import SignalDetector
from turntablestreamer.tone import EndAlert


@pytest.mark.parametrize("rate", [32000, 44100, 48000])
def test_three_beeps_after_one_quiet_minute_once_per_side(rate):
    alert = EndAlert(rate)
    silence = bytes(4 * (rate // 20))

    def quiet(blocks):
        for _ in range(blocks):
            assert alert.process(silence, -30.01, True) is silence

    quiet(1300)  # Idle at boot.
    for _ in range(2):
        for _ in range(20):
            alert.process(silence, -20, True)
        quiet(1199)
        alert.process(silence, -30, True)  # Reaching the threshold resets the timer.
        quiet(1200)
        pcm = b"".join(alert.process(silence, -50, True) for _ in range(10))
        stereo = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2)
        assert np.array_equal(stereo[:, 0], stereo[:, 1])
        assert 2500 <= np.max(np.abs(stereo)) <= 2600
        for start_ms in (0, 160, 320):
            start = rate * start_ms // 1000
            end = start + rate * 90 // 1000
            assert np.std(stereo[start:end]) > 1600
            assert not stereo[end:end + rate * 70 // 1000].any()
        quiet(2400)
        assert not alert.pending


def test_disable_or_music_cancels_alert_and_a_click_cannot_rearm_it():
    alert = EndAlert(48000)
    block = bytes(2400 * 4)
    for level, enabled in ((-60, False), (-20, True)):
        for _ in range(20):
            alert.process(block, -21, True)
        for _ in range(1200):
            alert.process(block, -55, True)
        assert alert.process(block, -55, True) != block
        assert alert.process(block, level, enabled) is block
        for _ in range(1400):
            assert alert.process(block, -55, True) is block


def test_short_automatic_timeout_allows_the_cue_to_play():
    settings = AutomaticSettings(silence_seconds=3)
    detector = SignalDetector()
    alert = EndAlert(48000)
    block = bytes(2400 * 4)
    for i in range(1400):
        level = -20 if i < 40 else -60
        alert.process(block, level, True)
        detector.update(level, 0.05, settings, hold=alert.pending)
        if 40 <= i <= 1340:
            assert detector.present
    assert not detector.present
