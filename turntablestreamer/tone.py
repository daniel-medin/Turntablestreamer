"""Live stereo tone controls between the raw meter and the output queues."""

import math

import numpy as np
from scipy.signal import freqz_sos, sosfilt

from .config import VinylEQ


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
        # Reserve only the peak boost of the combined curve, including overlap.
        if max(gains) > 0:
            _, response = freqz_sos(self.sos, worN=2048)
            self.sos[0, :3] /= max(1.0, np.abs(response).max())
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

    def process(self, block: bytes, settings: VinylEQ) -> bytes:
        gains = settings.gains_db if settings.enabled and any(settings.gains_db) else None
        previous, self.previous = self.previous, block
        if gains is None and self.curve is None:
            return block
        frames = np.frombuffer(block, dtype="<i2").reshape(-1, 2)
        old = self.curve
        if gains != self.gains:
            self.gains = gains
            self.curve = _Curve(self.rate, gains) if gains else None
            if self.curve and previous:
                self.curve.filter(np.frombuffer(previous, dtype="<i2").reshape(-1, 2))
        result = self.curve.filter(frames) if self.curve else frames
        if old is not self.curve and previous:
            # Crossfade over one capture block to avoid clicks, including bypass.
            before = old.filter(frames) if old else frames
            fade = np.linspace(0, 1, len(frames))[:, None]
            result = before * (1 - fade) + result * fade
        return np.clip(np.rint(result), -32768, 32767).astype("<i2").tobytes()
