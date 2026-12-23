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
    assert 20000 < result[:, 0].max() < 32100
    assert not result[:, 1].any()
    bypass = boosted.model_copy(update={"enabled": False})
    fade = tone.process(block, bypass)
    assert fade[:4] == result[0].tobytes() and fade[-4:] == block[-4:]
    assert tone.process(block, bypass) is block
