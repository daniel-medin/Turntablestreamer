import numpy as np
import pytest

from turntablestreamer.config import VinylEQ
from turntablestreamer.tone import ToneControl


@pytest.mark.parametrize("rate", [32000, 44100, 48000])
@pytest.mark.parametrize("band,hz,expected", [
    (0, 20, -6), (0, 80, -3), (0, 1000, 0), (1, 1000, -6),
    (2, 3500, -6), (3, 8000, -3), (3, 15000, -6), (3, 1000, 0),
])
def test_stereo_filters(rate, band, hz, expected):
    tone = ToneControl(rate)
    samples = np.sin(np.arange(rate // 2) * (2 * np.pi * hz / rate))
    frames = (samples[:, None] * [24000, -12000]).astype("<i2")
    gains = [0] * 4
    gains[band] = -6
    eq = VinylEQ(enabled=True, gains_db=gains)
    pcm = b"".join(tone.process(part.tobytes(), eq) for part in np.array_split(frames, 10))
    output = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2)
    window = slice(rate // 4, None)
    response = np.std(output[window], axis=0) / np.std(frames[window], axis=0)
    assert 20 * np.log10(response) == pytest.approx([expected, expected], abs=0.16)


def test_flat_bypass_headroom_and_crossfade():
    tone = ToneControl(48000)
    samples = np.sin(np.arange(2400) * (2 * np.pi * 1000 / 48000))
    block = (samples[:, None] * [32000, 0]).astype("<i2").tobytes()
    assert tone.process(block, VinylEQ(enabled=True)) is block
    boosted = VinylEQ(enabled=True, gains_db=(12, 12, 12, 12))
    tone.process(block, boosted)
    result = np.frombuffer(tone.process(block, boosted), dtype="<i2").reshape(-1, 2)
    assert 30000 < result[:, 0].max() <= 31000
    assert not result[:, 1].any()
    # Let the gain envelope settle before comparing two consecutive periods.
    result = np.frombuffer(tone.process(block, boosted), dtype="<i2").reshape(-1, 2)
    bypass = boosted.model_copy(update={"enabled": False})
    fade = tone.process(block, bypass)
    assert fade[:4] == result[0].tobytes() and fade[-4:] == block[-4:]
    assert tone.process(block, bypass) is block


@pytest.mark.parametrize("frequency,db", [(20, 5), (1000, 0), (8000, 4.25), (16000, 8.4)])
def test_shelf_boost_preserves_midrange_until_real_peaks_need_limiting(frequency, db):
    tone = ToneControl(48000)
    samples = np.sin(np.arange(2400) * (2 * np.pi * frequency / 48000))
    frames = (samples[:, None] * [3000, -1500]).astype("<i2")
    eq = VinylEQ(enabled=True, gains_db=(5, 0, 0, 8.5))
    tone.process(frames.tobytes(), eq)
    output = np.frombuffer(tone.process(frames.tobytes(), eq), dtype="<i2").reshape(-1, 2)
    response = np.std(output, axis=0) / np.std(frames, axis=0)
    assert 20 * np.log10(response) == pytest.approx([db, db], abs=0.15)
    assert tone.reduction == 0


def test_stereo_limiter_tracks_actual_peaks_and_releases_between_blocks():
    tone = ToneControl(48000)
    frames = np.ones((2400, 2)) * [4000, -2000]
    frames[1200] = [100000, -50000]
    output = tone._limit(frames)
    assert np.abs(output).max() <= 31000.01
    assert np.allclose(output[:, 0], -2 * output[:, 1])
    assert output[1199, 0] < output[0, 0]
    frames[1200] = frames[0]
    next_block = tone._limit(frames)
    assert next_block[0, 0] == pytest.approx(output[-1, 0])
    assert next_block[-1, 0] > next_block[0, 0]
    for _ in range(65):
        output = tone._limit(frames)
    assert np.array_equal(output, frames)
