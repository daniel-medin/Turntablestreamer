import math
import shutil
import struct
import subprocess

import pytest

from turntablestreamer.config import AudioSettings, EQBand, EqualizerSettings, SettingsStore
from turntablestreamer.streaming import audio_filter_options


def test_equalizer_bypass_and_persistence(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.path.write_text('{"audio":{"sample_rate":44100}}')
    old = store.load()
    assert not old.audio.equalizer.enabled
    assert len(old.audio.equalizer.bands) == 5
    assert audio_filter_options(old.audio) == []
    audio = AudioSettings(equalizer=EqualizerSettings(
        enabled=True, headroom_db=3, bands=(EQBand(frequency_hz=1000, gain_db=6, q=2),),
    ))
    updated = old.model_copy(update={"audio": audio})
    store.save(updated)
    assert store.load() == updated
    assert audio_filter_options(audio) == [
        "-af", "volume=-3.0dB,equalizer=f=1000:t=q:w=2.0:g=6.0:precision=f32",
    ]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg needed to verify the filter")
def test_equalizer_boosts_center_frequency_in_both_channels():
    rate = 48000
    frames = b"".join(struct.pack("<hh", round(2500 * math.sin(math.tau * 1000 * index / rate)),
                                 round(1250 * math.sin(math.tau * 1000 * index / rate)))
                      for index in range(rate // 2))
    audio = AudioSettings(equalizer=EqualizerSettings(
        enabled=True, headroom_db=3, bands=(EQBand(frequency_hz=1000, gain_db=6, q=2),),
    ))
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(rate), "-ac", "2",
         "-i", "pipe:0", *audio_filter_options(audio), "-f", "s16le", "pipe:1"],
        input=frames, capture_output=True, check=True, timeout=10,
    )
    left, right = zip(*struct.iter_unpack("<hh", result.stdout[len(frames) // 2:]))
    factor = 10 ** (3 / 20)
    assert max(left) == pytest.approx(2500 * factor, abs=5)
    assert max(right) == pytest.approx(1250 * factor, abs=5)
