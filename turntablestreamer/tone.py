"""Live stereo tone controls between the raw meter and the output queues."""

import io
import math
import wave
from collections import deque
from typing import Callable

import numpy as np
from scipy.signal import sosfilt

from .config import VinylEQ


class EndAlert:
    """Detect the runout from raw levels and mix reminders into the shared stream."""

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

    def wav(self) -> bytes:
        """Serve the same three notes as a standalone Sonos notification."""
        data = io.BytesIO()
        with wave.open(data, "wb") as stream:
            stream.setparams((1, 2, self.rate, 0, "NONE", "not compressed"))
            stream.writeframes(self.cue.astype("<i2").tobytes())
        return data.getvalue()

    def reset(self):
        self.levels = deque(maxlen=8 * 20)  # 8 seconds of 50 ms RMS readings
        self.music = deque(maxlen=20)       # one median per second of music
        self.frames = self.elapsed = self.candidate = 0
        self.offset = len(self.cue)
        self.fallback = False

    def mix_fallback(self) -> None:
        self.fallback = True
        self.offset = 0

    @property
    def pending(self) -> bool:
        # Keep an existing automatic session alive through every reminder.
        return self.elapsed > 0

    @property
    def next_beep(self) -> int | None:
        if not self.pending:
            return None
        return 60 - self.elapsed if self.elapsed < 60 else 30 - self.elapsed % 30

    def _repeats(self) -> bool:
        # Compare the level envelope one revolution apart. At 20 Hz the
        # periods are 36 readings (33⅓ rpm) and 26⅔ readings (45 rpm).
        if len(self.levels) < self.levels.maxlen:
            return False
        envelope = np.asarray(self.levels, dtype=float)
        # Spread narrow clicks over a neighbouring bin for fractional periods.
        envelope = np.convolve(envelope, [0.25, 0.5, 0.25], mode="valid")
        envelope -= envelope.mean()
        energy = envelope @ envelope
        if energy < len(envelope):  # less than 1 dB of variation
            return False
        return any(envelope[lag:] @ envelope[:-lag] > 0.55 * energy
                   for lag in (36, 27, 26))

    def _observe_second(self) -> None:
        readings = list(self.levels)
        window = sorted(readings[-20:])
        median = window[10]
        drop = 0.0
        if len(self.music) >= 2:
            reference = sorted(self.music)[len(self.music) * 3 // 4]
            drop = reference - median
            # Ignore isolated pops. A noisy groove needs less level separation
            # if its pattern repeats, or the background stays very even.
            steady = window[15] - window[5] < 4
            quiet = drop >= 15 or (drop >= 9 and steady)
            periodic = not quiet and drop >= 5 and self._repeats()
            if quiet or periodic:
                # Count the quieter turns used to confirm the repeating pattern.
                self.elapsed += 1 + (self.candidate if periodic else 0)
                self.candidate = 0
                if self.elapsed >= 60 and self.elapsed % 30 == 0:
                    self.offset = 0
                return
        self.candidate = min(7, self.candidate + 1) if drop >= 5 else 0
        self.elapsed = 0
        self.offset = len(self.cue)
        if median >= -48 and self.candidate in (0, 7):
            self.music.append(median)

    def process(self, block: bytes, level: float, enabled: bool,
                notify: Callable[[], bool] | None = None) -> bytes:
        frames = len(block) // 4
        if not enabled:
            if self.levels:
                self.reset()
            return block
        self.levels.append(level)
        self.frames += frames
        # Start each reminder on the block following the full interval.
        start = self.offset
        if start == 0 and not self.fallback and notify and notify():
            # A separate Sonos clip already contains all three notes.
            start = len(self.cue)
        self.fallback = False
        self.offset = min(len(self.cue), start + frames)
        if self.frames >= self.rate:
            self.frames -= self.rate
            self._observe_second()
        if start >= len(self.cue):
            return block
        samples = self.cue[start:start + frames]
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
