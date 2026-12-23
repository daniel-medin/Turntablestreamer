import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class SettingsModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EQBand(SettingsModel):
    frequency_hz: int = Field(ge=20, le=15000)
    gain_db: float = Field(default=0, ge=-12, le=12)
    q: float = Field(default=1, ge=0.1, le=10)


class EqualizerSettings(SettingsModel):
    enabled: bool = False
    headroom_db: float = Field(default=6, ge=0, le=24)
    bands: tuple[EQBand, ...] = Field(
        default=tuple(EQBand(frequency_hz=frequency) for frequency in (80, 250, 1000, 3500, 9000)),
        max_length=5,
    )


ToneGain = Annotated[float, Field(strict=True, ge=-12, le=12, multiple_of=0.5)]


class VinylEQ(SettingsModel):
    enabled: bool = Field(default=False, strict=True)
    gains_db: tuple[ToneGain, ToneGain, ToneGain, ToneGain] = (0, 0, 0, 0)


class AudioSettings(SettingsModel):
    device: str = Field(default="hw:CARD=CODEC,DEV=0", pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_:=,.-]{0,127}$")
    sample_rate: Literal[32000, 44100, 48000] = 48000
    bit_depth: Literal[16] = 16
    codec: Literal["mp3"] = "mp3"
    bitrate: Literal[128, 160, 192, 224, 256, 320] = 320
    capture_buffer_ms: int = Field(default=200, ge=50, le=1000)
    gain_db: float = Field(default=0, ge=-24, le=18)
    highpass_hz: int = Field(default=0, ge=0, le=100)
    equalizer: EqualizerSettings = EqualizerSettings()
    lossless_enabled: bool = False


class AutomaticSettings(SettingsModel):
    enabled: bool = True
    threshold_db: float = Field(default=-38, ge=-75, le=-6)
    activation_seconds: float = Field(default=1.5, ge=0.1, le=20)
    hysteresis_db: float = Field(default=5, ge=1, le=15)
    silence_seconds: float = Field(default=90, ge=3, le=3600)
    allow_interrupt: bool = False
    airplay_enabled: bool = False


SpeakerId = Annotated[str, Field(min_length=1, max_length=80)]


class Settings(SettingsModel):
    audio: AudioSettings = AudioSettings()
    vinyl_eq: VinylEQ = VinylEQ()
    end_alert: bool = True
    automatic: AutomaticSettings = AutomaticSettings()
    selected: tuple[SpeakerId, ...] = Field(default=(), max_length=32)
    selected_airplay: tuple[SpeakerId, ...] = Field(default=(), max_length=32)


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> Settings:
        try:
            return Settings.model_validate_json(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return Settings()

    def save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = NamedTemporaryFile(dir=self.path.parent, delete=False)
        pending = Path(temp.name)
        try:
            with temp:
                temp.write(settings.model_dump_json(indent=2).encode("utf-8") + b"\n")
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(pending, self.path)
        finally:
            pending.unlink(missing_ok=True)
