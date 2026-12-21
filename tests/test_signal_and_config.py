import struct

import pytest
from pydantic import ValidationError

from turntablestreamer.audio import capture_command
from turntablestreamer.config import AudioSettings, AutomaticSettings, Settings, SettingsStore
from turntablestreamer.signal import FLOOR, Meter, SignalDetector


def test_stereo_meter_and_clipping_decay():
    meter = Meter()
    left, right = meter.update(struct.pack("<hhhh", -32768, 0, 0, 0), 10)
    assert left.rms == pytest.approx(-3.01, abs=0.01)
    assert left.peak == 0 and left.clipping
    assert right.peak == FLOOR and not right.clipping
    left, _ = meter.update(bytes(4), 11)
    assert left.hold == 0 and left.clipping
    left, _ = meter.update(bytes(4), 12)
    assert left.hold == FLOOR and not left.clipping


def test_activation_rejects_transients_and_track_gaps():
    detector = SignalDetector()
    settings = AutomaticSettings(threshold_db=-40, activation_seconds=1, hysteresis_db=5, silence_seconds=4)
    for level in [-60, -8, -60, -8, -60, -60]:
        assert not detector.update(level, 0.5, settings)
    assert not detector.update(-25, 0.5, settings)
    assert detector.update(-25, 0.5, settings)
    assert detector.update(-70, 2, settings)
    assert detector.update(-43, 0.5, settings)
    assert detector.update(-70, 3.5, settings)
    assert not detector.update(-70, 0.5, settings)


def test_settings_persist_and_capture_keeps_native_stereo(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    assert store.load() == Settings()
    audio = AudioSettings(device="hw:CARD=MyUSB,DEV=0", sample_rate=44100, capture_buffer_ms=150)
    settings = Settings(audio=audio, selected=("speaker1", "speaker2"))
    store.save(settings)
    assert store.load() == settings
    store.save(Settings())
    assert store.load() == Settings()
    assert list(tmp_path.iterdir()) == [store.path]
    command = capture_command(audio)
    for option, value in (("-D", audio.device), ("-f", "S16_LE"), ("-c", "2"),
                          ("-r", "44100"), ("--buffer-time", "150000")):
        assert command[command.index(option) + 1] == value
    with pytest.raises(ValidationError):
        AudioSettings(bit_depth=24)
