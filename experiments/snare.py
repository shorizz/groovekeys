"""A snare detector that tries not to fire on singing. EXPERIMENTAL: not used by
the app (accuracy below; random blinks looked like flicker in the user's tests).

The analyzer only knows *where* in pitch something changed. The snare and the
voice share 300-600 Hz, so a new sung syllable and a snare hit look alike there.
This looks at *what kind* of sound arrived. A snare hit is:
  1. a big rise in its crack (2-8 kHz) and a rise in its body (150-600 Hz),
  2. noise: the NEW energy (now minus ~17 ms ago), divided by each pitch's own
     recent average ("whitened"), is spread flat across 600-8000 Hz. A new sung
     note puts its new energy into a few harmonic peaks. Whitening matters: real
     music is much louder low than high, so real snare noise looks lumpy without it.

Thresholds come from the user tapping the snares of a clean loopback recording
(groovekeys.record + groovekeys.tap, song3, 36 snares). Compared with other
transients, tapped snares had crack rise ~15 dB vs ~5, flatness ~0.32 vs ~0.04.
Result on that song: finds ~60% of the snares, ~60% of its hits are real snares
(old pitch-range-only detection: 61% found but only 19% real). Some snares are
too buried in the mix for these features. One song only, so possibly overfit.
"""
from collections import deque

import numpy as np

BODY = (150, 600)
CRACK = (2000, 8000)
NOISE = (600, 8000)      # where we judge "noise burst" vs "new notes"
MIN_CRACK_DB = 11.0      # average rise over the crack range vs ~17 ms ago
MIN_BODY_DB = 6.0        # average rise over the body range
MIN_FLATNESS = 0.25      # flatness of the whitened new energy (1 = noise, ~0 = notes)
MIN_GAP = 0.15           # seconds between snare hits
AVERAGE_TIME = 1.0       # seconds of memory for each pitch's recent average


def flatness(x):
    """Spectral flatness: geometric / arithmetic mean (1 = flat noise, ~0 = peaky)."""
    x = x + 1e-3 * x.mean() + 1e-20                    # floor so a few silent bins don't zero it
    return float(np.exp(np.mean(np.log(x))) / np.mean(x))


class SnareDetector:
    def __init__(self, freqs, fps):
        self.body = (freqs >= BODY[0]) & (freqs < BODY[1])
        self.crack = (freqs >= CRACK[0]) & (freqs < CRACK[1])
        self.noise = (freqs >= NOISE[0]) & (freqs < NOISE[1])
        self.avg = None
        self.avg_k = 1.0 / (AVERAGE_TIME * fps)
        self.lookback = deque(maxlen=3)                 # compare with ~17 ms ago, like the analyzer
        self.min_gap = int(MIN_GAP * fps)
        self.since = 10 ** 6
        self.body_rise = self.crack_rise = self.flat = 0.0   # last values, for tuning

    def update(self, power, spec_db):
        """Feed one frame (power spectrum and the same in dB); True on a snare hit."""
        self.since += 1
        self.avg = power.copy() if self.avg is None else self.avg + (power - self.avg) * self.avg_k
        if len(self.lookback) < 3:
            self.lookback.append((power, spec_db))
            return False
        old_power, old_db = self.lookback[0]
        self.lookback.append((power, spec_db))
        if self.since < self.min_gap:
            return False
        rise = spec_db - old_db
        self.body_rise = float(np.mean(np.maximum(0.0, rise[self.body])))
        self.crack_rise = float(np.mean(np.maximum(0.0, rise[self.crack])))
        if self.crack_rise < MIN_CRACK_DB or self.body_rise < MIN_BODY_DB:
            return False
        new = np.maximum(0.0, power[self.noise] - old_power[self.noise]) / (self.avg[self.noise] + 1e-12)
        self.flat = flatness(new) if new.sum() > 0 else 0.0
        if self.flat < MIN_FLATNESS:
            return False
        self.since = 0
        return True
