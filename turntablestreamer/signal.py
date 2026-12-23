import math
import struct
from dataclasses import dataclass

from .config import AutomaticSettings

FLOOR = -96.0
FULL_SCALE = 32768


def dbfs(amplitude: float) -> float:
    return max(FLOOR, 20 * math.log10(max(amplitude, 0.00001) / FULL_SCALE))


@dataclass(frozen=True)
class Channel:
    rms: float = FLOOR
    peak: float = FLOOR
    hold: float = FLOOR
    clipping: bool = False


class Meter:
    def __init__(self):
        self.channels = (Channel(), Channel())
        self._hold_until = [0.0, 0.0]
        self._clip_until = [0.0, 0.0]

    def update(self, block: bytes, now: float) -> tuple[Channel, Channel]:
        left_square = right_square = left_peak = right_peak = 0
        for left, right in struct.iter_unpack("<hh", block):
            left_square += left * left
            right_square += right * right
            left_peak = max(left_peak, abs(left))
            right_peak = max(right_peak, abs(right))
        frames = len(block) // 4
        self.channels = (
            self._channel(0, left_square / frames, left_peak, now),
            self._channel(1, right_square / frames, right_peak, now),
        )
        return self.channels

    def _channel(self, index: int, average_square: float, peak: int, now: float) -> Channel:
        peak_db = dbfs(peak)
        hold = self.channels[index].hold
        if peak_db >= hold or now >= self._hold_until[index]:
            hold = peak_db
            self._hold_until[index] = now + 1.2
        if peak >= FULL_SCALE - 1:
            self._clip_until[index] = now + 1.5
        return Channel(dbfs(math.sqrt(average_square)), peak_db, hold, now < self._clip_until[index])


class SignalDetector:
    def __init__(self):
        self.present = False
        self._above = 0.0
        self._below = 0.0
        self._quiet = 0.0
        self.player_off = False

    def restart_off_timer(self) -> None:
        if self.player_off:
            self.player_off = False
            self._quiet = 0.0

    def update(self, level: float, seconds: float, settings: AutomaticSettings, *, hold: bool = False) -> bool:
        # A continuous low input overrides both manual play and runout reminders.
        self._quiet = self._quiet + seconds if level < -50 else 0
        self.player_off = self._quiet >= 30 - 1e-9
        if self.player_off:
            self.present = False
            self._above = self._below = 0.0
            return False
        if self.present:
            release = settings.threshold_db - settings.hysteresis_db
            self._below = self._below + seconds if level < release else 0
            if self._below >= settings.silence_seconds and not hold:
                self.present = False
                self._above = 0
        else:
            self._above = self._above + seconds if level >= max(-50, settings.threshold_db) else 0
            if self._above >= settings.activation_seconds:
                self.present = True
                self._below = 0
        return self.present
