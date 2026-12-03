"""Checks each hit of the analyzer's kick range (40-150 Hz) before it may flash.
EXPERIMENTAL, off by default (see listen.py): too strict on normal songs.

In a busy drum beat almost everything puts some energy at 40-150 Hz: toms, bass
notes, snares and crashes. On the user's drum recording the kick range fired
~2 times a second while the beat they felt was ~1 a second, and the extra
flashes looked like hallucinations. A hit only counts as a kick if:
  1. it isn't mainly a crash/snare: the crack (2-8 kHz) and hi-hat (8-16 kHz)
     ranges jump much less than the deep range,
  2. it isn't mainly a tom/bass note: 120-300 Hz doesn't jump more than 40-120 Hz,
  3. it's one of the big ones: its deep level is within LOUD_DB of the loudest
     kick-range hits of the last few seconds (the main kicks were ~40 dB, the
     in-between hits ~35 dB on that recording).
"""
from collections import deque

import numpy as np

SUB = (40, 120)
LOW = (120, 300)
CRACK = (2000, 8000)
HATS = (8000, 16000)
MAX_HIGH_SHARE = 0.6     # crack or hats rise may be at most this share of the sub rise
LOUD_DB = 3.0            # how far below the recent loudest kick-range hits a kick may be
MEMORY = 4.0             # seconds of recent hit levels to compare with


class KickFilter:
    def __init__(self, freqs, fps):
        self.masks = [(freqs >= a) & (freqs < b) for a, b in (SUB, LOW, CRACK, HATS)]
        self.fps = fps
        self.lookback = deque(maxlen=3)                 # compare with ~17 ms ago, like the analyzer
        self.recent = deque()                           # (frame, deep level) of recent hits
        self.frame = 0
        self.rises = (0.0, 0.0, 0.0, 0.0)
        self.level = -100.0
        self.reason = ""                                 # why the last hit was rejected (for tuning)

    def update(self, power, spec_db):
        """Call every frame, before asking about a hit."""
        self.frame += 1
        if len(self.lookback) == 3:
            rise = spec_db - self.lookback[0]
            self.rises = tuple(float(np.mean(np.maximum(0.0, rise[m]))) for m in self.masks)
        self.lookback.append(spec_db)
        self.level = 10.0 * np.log10(float(np.sum(power[self.masks[0]])) + 1e-10)

    def accept(self):
        """The kick range just fired: is it really a kick?"""
        sub, low, crack, hats = self.rises
        while self.recent and self.recent[0][0] < self.frame - MEMORY * self.fps:
            self.recent.popleft()
        self.recent.append((self.frame, self.level))
        if max(crack, hats) > MAX_HIGH_SHARE * sub:
            self.reason = "crash/snare"
            return False
        if low > sub:
            self.reason = "tom/bass"
            return False
        loudest = np.percentile([lv for _, lv in self.recent], 90)
        if self.level < loudest - LOUD_DB:
            self.reason = "quiet"
            return False
        self.reason = ""
        return True
