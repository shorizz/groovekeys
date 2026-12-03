"""Online beat tracker: finds the song's pulse and predicts the next beats.

Why: flashing on every detected deep hit misses quiet main kicks and fires on
toms, bass notes and fills ("hallucinations"), and a false flash can block the
real one that follows. Following the pulse fixes all three: flash on each main
beat as it happens, ignore what's in between, and since the next beat is
predicted, the flash can land exactly on time.

How (the standard recipe, made to run live):
  1. Onset strength: every frame, how much new sound arrived across ~24 bands
     (log-compressed spectral flux), with the local average removed.
  2. Tempo: every half second, autocorrelate the last few seconds of onset
     strength and pick the beat period (0.25-1.5 s) that best explains it, with
     a mild preference for typical tempos and for periods whose double also fits.
  3. Phase: slide a comb of beats at that period over the recent onset strength
     and take the alignment that hits the most onsets; that predicts the next beat.
  4. Confidence: how much the comb's best alignment stands out from average.
     Below it, report no beats (better nothing than a wrong pulse).
"""
from collections import deque

import numpy as np

MIN_PERIOD, MAX_PERIOD = 0.25, 1.5
HISTORY = 8.0              # seconds of onset strength used for tempo and phase
STICKY = 0.10              # a new tempo must beat the current one (within 4%) by this share...
CONFIRM = 2                # ...in this many updates in a row before the tracker switches
UPDATE_EVERY = 0.5         # seconds between tempo/phase updates
PRIOR_CENTER = 0.6         # seconds per beat the tempo prior leans toward (100 BPM)
PRIOR_WIDTH = 1.0          # in octaves
MIN_CONFIDENCE = 1.6       # comb best / comb average; tuned on the user's recordings
N_BANDS = 24


class BeatTracker:
    def __init__(self, freqs, fps):
        self.fps = fps
        edges = np.geomspace(30, min(16000, freqs[-1]), N_BANDS + 1)
        self.band_of = np.digitize(freqs, edges) - 1
        self.valid = (freqs >= edges[0]) & (freqs < edges[-1])
        self.prev = None
        self.size = int(HISTORY * fps)
        self.ose = deque(maxlen=self.size)       # onset strength, one value per frame
        self.raw = deque(maxlen=int(0.5 * fps))  # for removing the local average
        self.frame = 0
        self.period = None                       # seconds per beat
        self.next_beat = None                    # predicted time of the next beat
        self.confidence = 0.0
        self._next_update = UPDATE_EVERY
        self._challenger = None                  # (period, times confirmed)

    # ------------------------------------------------------------------ input
    def update(self, power, now):
        """Feed one frame's power spectrum. Returns True if a beat falls now."""
        self.frame += 1
        bands = np.bincount(self.band_of[self.valid], weights=power[self.valid], minlength=N_BANDS)[:N_BANDS]
        logb = np.log1p(1000.0 * bands / (bands.sum() + 1e-12) + 1e-3 * np.log1p(bands))
        flux = 0.0 if self.prev is None else float(np.sum(np.maximum(0.0, logb - self.prev)))
        self.prev = logb
        self.raw.append(flux)
        self.ose.append(max(0.0, flux - float(np.mean(self.raw))))
        if now >= self._next_update and len(self.ose) >= self.size // 2:
            self._next_update = now + UPDATE_EVERY
            self._estimate(now)
        if self.next_beat is not None and now >= self.next_beat:
            beat = self.confidence >= MIN_CONFIDENCE
            while self.next_beat <= now:
                self.next_beat += self.period
            return beat
        return False

    # ------------------------------------------------------------------ estimate
    def _estimate(self, now):
        x = np.asarray(self.ose, dtype=float)
        x = x - x.mean()
        n = len(x)
        spec = np.fft.rfft(x, 2 * n)
        ac = np.fft.irfft(spec * np.conj(spec))[:n]
        if ac[0] <= 0:
            self.confidence = 0.0
            return
        lags = np.arange(int(MIN_PERIOD * self.fps), min(int(MAX_PERIOD * self.fps), n // 2))
        if not len(lags):
            return
        score = (ac[lags] + 0.5 * ac[np.minimum(2 * lags, n - 1)]       # a real pulse repeats at 2x...
                 + 0.25 * ac[np.minimum(4 * lags, n - 1)])              # ...and 4x (a bar)
        prior = np.exp(-0.5 * (np.log2(lags / (PRIOR_CENTER * self.fps)) / PRIOR_WIDTH) ** 2)
        total = score * prior
        cand = int(lags[np.argmax(total)])
        if self.period is None:
            best = cand
        else:
            # stick with the current tempo unless a different one is clearly and repeatedly better
            cur = (lags >= self.period * self.fps * 0.96) & (lags <= self.period * self.fps * 1.04)
            cur_best = int(lags[cur][np.argmax(total[cur])]) if cur.any() else cand
            if cur.any() and total[lags == cand][0] <= (1 + STICKY) * total[lags == cur_best][0]:
                best, self._challenger = cur_best, None
            else:
                same = self._challenger and abs(self._challenger[0] - cand) <= max(2, 0.04 * cand)
                self._challenger = (cand, self._challenger[1] + 1 if same else 1)
                best = cand if self._challenger[1] >= CONFIRM else cur_best
                if best == cand:
                    self._challenger = None
        period = best / self.fps
        # phase: which offset of a comb at this period hits the most onset strength
        k = np.arange(0, n // best)
        weights = 0.8 ** k                                               # recent beats count more
        phases = np.arange(best)
        comb = np.array([np.sum(weights * x[np.clip(n - 1 - p - k * best, 0, n - 1)]) for p in phases])
        p = int(np.argmax(comb))
        spread = comb - comb.min()
        self.confidence = float(spread.max() / (spread.mean() + 1e-9))
        last_beat = now - p / self.fps
        predicted = last_beat + period
        while predicted <= now:
            predicted += period
        if self.next_beat is None or self.period is None or abs(period - self.period) / self.period > 0.05:
            self.next_beat = predicted                                  # new or changed tempo: jump
        else:
            # same tempo: nudge the schedule toward the new estimate instead of jumping
            err = (predicted - self.next_beat + period / 2) % period - period / 2
            self.next_beat += 0.5 * err
        self.period = period
