"""The rhythm trick: only trust snare-like hits that land where snares keep landing.

A snare-like sound on its own is ambiguous (a sung "t" and a snare look alike,
and the snare detector alone was right only ~50% of the time on the user's
tapped song). But snares repeat: in most pop, hip-hop, rock and Bollywood/Punjabi
songs they land on the same spots of every bar (usually beats 2 and 4). A sung
consonant lands somewhere different each time. So:

  BeatTracker   follows the beat from the kick hits (a phase-locked loop: it
                predicts the next beat and nudges its timing toward the kicks).
  SnarePattern  splits each 4-beat bar into 16 slots (16th notes) and remembers,
                with a fading memory, how often snare-like hits landed in each.
                A hit counts as a snare only if its slot keeps repeating. When
                the beat isn't locked or no pattern stands out, nothing passes:
                better no snare flash than a random one.
"""
from collections import deque

import numpy as np

MIN_PERIOD, MAX_PERIOD = 0.30, 1.0   # seconds per beat (60-200 BPM)
SLOTS = 16                           # 16th notes in a 4-beat bar
LOCK_ERROR = 0.18                    # locked when recent onsets sit within this share of a beat


class BeatTracker:
    """Follows the beat from onset times (mainly kicks)."""

    def __init__(self):
        self.onsets = deque()            # recent onset times, for tempo estimates
        self.period = None               # seconds per beat
        self.next_beat = None
        self.last_beat = None
        self.beat_count = 0
        self.errors = deque(maxlen=8)    # recent |kick - predicted beat| / period
        self._last_estimate = -1e9
        self._pending = None             # tempo change waiting for confirmation

    @property
    def locked(self):
        """True when the recent kicks sit close to the predicted beats."""
        return (self.period is not None and len(self.errors) >= 4
                and float(np.median(self.errors)) < LOCK_ERROR)

    def estimate_period(self, now, window=8.0):
        """Tempo from the autocorrelation of recent onsets (10 ms grid)."""
        times = [t for t in self.onsets if t > now - window]
        if len(times) < 6:
            return None
        grid = np.zeros(int(window * 100) + 1)
        for t in times:
            grid[int((t - (now - window)) * 100)] = 1.0
        grid = np.convolve(grid, np.ones(3), mode="same")          # tolerate +-10 ms
        lags = np.arange(int(MIN_PERIOD * 100), int(MAX_PERIOD * 100) + 1)
        ac = np.array([np.dot(grid[:-lag], grid[lag:]) for lag in lags])
        ac *= np.exp(-0.5 * (np.log2(lags / 55.0) / 1.0) ** 2)    # mild preference for ~110 BPM
        if ac.max() <= 0:
            return None
        return lags[int(np.argmax(ac))] / 100.0

    def update(self, now, kick=False, other=False):
        """Call every frame. `kick`: a kick hit now (steers the beat). `other`: another
        rhythmic hit, e.g. snare-like (only helps estimate the tempo).
        Returns True when a beat passes."""
        if kick or other:
            self.onsets.append(now)
            while self.onsets and self.onsets[0] < now - 10.0:
                self.onsets.popleft()
        if now - self._last_estimate > 1.0:
            self._last_estimate = now
            p = self.estimate_period(now)
            if p is not None:
                if self.period is None:
                    self.period, self.next_beat = p, (self.onsets[-1] + p if self.onsets else now + p)
                elif abs(p - self.period) / self.period > 0.08:
                    if self._pending is not None and abs(p - self._pending) / p < 0.05:
                        self.period, self._pending = p, None             # confirmed tempo change
                        self.errors.clear()
                    else:
                        self._pending = p
                else:
                    self._pending = None
        if self.period is None:
            return False
        if kick and self.last_beat is not None:
            # nudge toward the kick if it's near a beat (off-beat kicks are ignored)
            candidates = (self.last_beat, self.next_beat)
            nearest = min(candidates, key=lambda b: abs(now - b))
            err = now - nearest
            if abs(err) < 0.25 * self.period:
                self.errors.append(abs(err) / self.period)
                self.next_beat += 0.25 * err
                self.period = float(np.clip(self.period + 0.05 * err, MIN_PERIOD, MAX_PERIOD))
        beat = False
        while now >= self.next_beat:
            self.last_beat = self.next_beat
            self.next_beat += self.period
            self.beat_count += 1
            beat = True
        return beat

    def slot(self, t):
        """Which 16th-note slot of the current 4-beat bar time t falls in."""
        if self.last_beat is None:
            return None
        pos = (self.beat_count % 4) + (t - self.last_beat) / self.period
        return int(round(pos * 4)) % SLOTS


class SnarePattern:
    """Remembers which bar slots get snare-like hits, and gates new hits by it."""

    def __init__(self, decay=0.8, min_weight=1.6, share=0.5):
        self.weights = np.zeros(SLOTS)
        self.decay = decay            # memory fades by this much per bar
        self.min_weight = min_weight  # ~ "seen in 2+ of the last few bars"
        self.share = share            # and at least this share of the busiest slot
        self._bar = None

    def new_bar(self):
        self.weights *= self.decay

    def check(self, slot):
        """Is this slot a repeating snare spot? (Decided before counting this hit.)"""
        w = self.weights
        near = max(w[slot], w[(slot - 1) % SLOTS], w[(slot + 1) % SLOTS])   # forgive 1 slot of timing
        return near >= self.min_weight and near >= self.share * w.max()

    def add(self, slot):
        self.weights[slot] += 1.0


class SnareGate:
    """Beat tracker + pattern memory. Feed it every frame; it says which
    snare-like candidates to trust."""

    def __init__(self):
        self.beats = BeatTracker()
        self.pattern = SnarePattern()

    def update(self, now, kick, candidate):
        """Returns True if `candidate` (a snare-like hit right now) is a trusted snare."""
        if self.beats.update(now, kick, candidate) and self.beats.beat_count % 4 == 0:
            self.pattern.new_bar()
        if not candidate or not self.beats.locked:
            return False
        slot = self.beats.slot(now)
        if slot is None:
            return False
        trusted = self.pattern.check(slot)
        self.pattern.add(slot)
        return trusted
