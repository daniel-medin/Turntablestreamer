"""Live stereo tone controls between the raw meter and the output queues."""

import math

import numpy as np
from scipy.signal import sosfilt

from .config import VinylEQ


class EndAlert:
    """Mix a single stereo cue after one minute of quiet phono input."""

    def __init__(self, rate: int):
        self.rate = rate
        # 90 ms notes with 5 ms fades to avoid clicks, separated by 70 ms.
        ramp = np.linspace(0, 1, round(rate * 0.005))
        note = 2600 * np.sin(np.arange(round(rate * 0.090)) * (2 * np.pi * 880 / rate))
        note[:len(ramp)] *= ramp
        note[-len(ramp):] *= ramp[::-1]
        gap = np.zeros(round(rate * 0.070))
        self.cue = np.rint(np.concatenate((note, gap, note, gap, note))).astype(np.int32)
        self.reset()

    def reset(self):
        self.music = self.quiet = self.remaining = 0
        self.offset = len(self.cue)

    @property
    def pending(self) -> bool:
        # Keep automatic playback alive through the receiver's audio buffer.
        return self.music >= self.rate // 2 or self.remaining > 0

    def process(self, block: bytes, level: float, enabled: bool) -> bytes:
        frames = len(block) // 4
        if not enabled:
            self.reset()
            return block
        if level >= -30:
            self.quiet = self.remaining = 0
            self.offset = len(self.cue)
            self.music = min(self.rate, self.music + frames)
            return block
        if self.music < self.rate // 2:
            self.music = 0
        elif self.quiet < 60 * self.rate:
            self.quiet += frames
            return block
        else:
            self.music = self.quiet = self.offset = 0
            self.remaining = 6 * self.rate
        self.remaining = max(0, self.remaining - frames)
        if self.offset >= len(self.cue):
            return block
        samples = self.cue[self.offset:self.offset + frames]
        self.offset += len(samples)
        stereo = np.frombuffer(block, dtype="<i2").reshape(-1, 2).astype(np.int32)
        stereo[:len(samples)] += samples[:, None]
        return stereo.clip(-32768, 32767).astype("<i2").tobytes()


def _section(rate: int, frequency: int, gain: float, q: float | None = None, *, high=False):
    """Normalized biquad from the W3C Audio EQ Cookbook. Shelves use slope S=1."""
    a = 10 ** (gain / 40)
    omega = math.tau * frequency / rate
    c, s = math.cos(omega), math.sin(omega)
    if q is not None:
        alpha = s / (2 * q)
        row = [1 + alpha * a, -2 * c, 1 - alpha * a,
               1 + alpha / a, -2 * c, 1 - alpha / a]
    else:
        sign = 1 if high else -1
        x = a + 1 + sign * (a - 1) * c
        y = a + 1 - sign * (a - 1) * c
        beta = math.sqrt(2 * a) * s
        row = [a * (x + beta), -2 * a * (c * (a + 1) + sign * (a - 1)), a * (x - beta),
               y + beta, -2 * (c * (a + 1) - sign * (a - 1)), y - beta]
    return np.array(row) / row[3]


class _Curve:
    def __init__(self, rate: int, gains: tuple[float, ...]):
        lo, mid, hi_mid, high = gains
        self.sos = np.stack((_section(rate, 80, lo), _section(rate, 1000, mid, 1.0),
                             _section(rate, 3500, hi_mid, 1.2), _section(rate, 8000, high, high=True)))
        self.memory = np.zeros((len(self.sos), 2, 2))

    def filter(self, frames):
        result, self.memory = sosfilt(self.sos, frames, axis=0, zi=self.memory)
        return result


class ToneControl:
    def __init__(self, rate: int):
        self.rate = rate
        self.gains = None
        self.curve = None
        self.previous = None
        self.reduction = 0.0

    def _limit(self, frames):
        """Limit actual stereo peaks together, using only the current capture block."""
        ceiling = 31000.0
        peaks = np.maximum(np.abs(frames[:, 0]), np.abs(frames[:, 1]))
        if self.reduction == 0 and peaks.max() <= ceiling:
            return frames
        required = 1 - ceiling / np.maximum(peaks, ceiling)
        # Anticipate peaks within this block, then release smoothly across blocks.
        t = np.arange(len(frames)) / self.rate
        attack = np.exp(-t / 0.004)
        envelope = np.maximum.accumulate((required * attack)[::-1])[::-1] / attack
        envelope[0] = max(envelope[0], self.reduction)
        release = np.exp(t / 0.250)
        envelope = np.maximum.accumulate(envelope * release) / release
        self.reduction = float(envelope[-1]) if envelope[-1] > 1e-5 else 0.0
        return frames * (1 - envelope[:, None])

    def process(self, block: bytes, settings: VinylEQ) -> bytes:
        gains = settings.gains_db if settings.enabled and any(settings.gains_db) else None
        previous, self.previous = self.previous, block
        if gains is None and self.curve is None:
            self.reduction = 0.0
            return block
        frames = np.frombuffer(block, dtype="<i2").reshape(-1, 2)
        old = self.curve
        if gains != self.gains:
            self.gains = gains
            self.curve = _Curve(self.rate, gains) if gains else None
            if self.curve and previous:
                self.curve.filter(np.frombuffer(previous, dtype="<i2").reshape(-1, 2))
        if self.curve is None:
            # Fade the limited signal back to the original PCM, including loud peaks.
            fade = np.linspace(0, 1, len(frames))[:, None]
            result = self._limit(old.filter(frames)) * (1 - fade) + frames * fade
            self.reduction = 0.0
        elif old is not self.curve and previous:
            # Crossfade over one capture block to avoid clicks, including bypass.
            before = old.filter(frames) if old else frames
            fade = np.linspace(0, 1, len(frames))[:, None]
            result = self._limit(before * (1 - fade) + self.curve.filter(frames) * fade)
        else:
            result = self._limit(self.curve.filter(frames))
        return np.clip(np.rint(result), -32768, 32767).astype("<i2").tobytes()
