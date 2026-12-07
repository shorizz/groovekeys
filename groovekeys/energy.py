"""Auto energy: how intense the music is right now, compared with the same song a
little earlier. Calm parts get soft flashes, loud parts and drops hard ones; nothing
to set, it adapts to each song (and to your volume, since it only compares).

    calm     the last couple of seconds are among the quietest of the last ~30 s
    normal   in between (also while it's still listening to a new song)
    intense  among the loudest
"""
from collections import deque

import numpy as np

BLOCK = 0.1            # seconds per loudness reading
HISTORY = 30.0         # compare with this much of the song
SHORT = 1.5            # "right now" = the last this many seconds
MIN_HISTORY = 8.0      # listen this long before leaving "normal"
SMOOTH = 2.0           # seconds; the energy follows the music this slowly
NEW_SONG_GAP = 3.0     # this much quiet: a new song, start over
QUIET_DB = -70.0       # blocks quieter than this don't count (pauses, gaps)
MIN_RANGE_DB = 3.0     # a song with less loud/quiet difference than this stays "normal"
# (enter, leave) thresholds on the 0..1 energy; the gap stops it flipping back and forth
CALM = (0.25, 0.38)
INTENSE = (0.75, 0.62)
STYLES = ("calm", "normal", "intense")


class EnergyMeter:
    def __init__(self):
        self.reset()

    def reset(self):
        self.blocks = deque(maxlen=int(HISTORY / BLOCK))
        self._sum = 0.0
        self._n = 0
        self._block_samples = 0
        self._rate = None
        self._quiet = 0.0
        self.energy = 0.5
        self.style = "normal"

    def feed(self, samples, rate):
        samples = np.asarray(samples, np.float32)
        if not len(samples):
            return
        self._rate = rate
        self._sum += float(np.dot(samples, samples))
        self._n += len(samples)
        if self._n >= BLOCK * rate:
            db = 10 * np.log10(self._sum / self._n + 1e-12)
            self._sum, self._n = 0.0, 0
            self._block(db)

    def _block(self, db):
        if db < QUIET_DB:
            self._quiet += BLOCK
            if self._quiet >= NEW_SONG_GAP and self.blocks:
                self.reset()
            return
        self._quiet = 0.0
        self.blocks.append(db)
        if len(self.blocks) * BLOCK < MIN_HISTORY:
            return
        hist = np.array(self.blocks)
        lo, hi = np.percentile(hist, 10), np.percentile(hist, 95)
        if hi - lo < MIN_RANGE_DB:
            raw = 0.5
        else:
            now_db = 10 * np.log10(np.mean(10 ** (hist[-int(SHORT / BLOCK):] / 10)))
            raw = float(np.clip((now_db - lo) / (hi - lo), 0.0, 1.0))
        self.energy += (raw - self.energy) * min(1.0, BLOCK / SMOOTH)
        self._update_style()

    def _update_style(self):
        e, s = self.energy, self.style
        if s == "calm":
            if e > CALM[1]:
                s = "intense" if e > INTENSE[0] else "normal"
        elif s == "intense":
            if e < INTENSE[1]:
                s = "calm" if e < CALM[0] else "normal"
        else:
            if e < CALM[0]:
                s = "calm"
            elif e > INTENSE[0]:
                s = "intense"
        self.style = s
