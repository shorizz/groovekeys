"""Live beat following with Beat This! (see beatthis.py).

The model is too slow to run on every hop (~0.5 s for a 12 s window on the
IdeaPad Slim 5), but beats are steady, so:
  - keep the last WINDOW seconds of playback as a 22.05 kHz log-mel spectrogram
    (cheap, updated incrementally as audio arrives),
  - every ANALYZE_EVERY seconds, in a background thread, find the beats and
    downbeats in that window,
  - from the recent reliable beats, take the tempo and the bar position and
    PREDICT the beats ahead, so flashes can land exactly on time.
When the window has too few steady beats, or the last ones are too old (music
stopped), it predicts nothing and the engine just rests the light (no kick flashes:
the kick detector also fires on bass guitar).

Times are in the capture clock (time.perf_counter() when the audio was read),
like the rest of the engine; the engine adds the output delay.
"""
import threading
import time
from collections import deque

import numpy as np

from .beatthis import FPS, HOP, N_FFT, SR, BeatThis

# User, 2026-12-25 ("Chop Suey!", tempo drifting 123-132 BPM): with the 30 s window the model
# took ~2 s a look, so the grid was predicted up to ~8 s ahead and drifted off. The OpenMIRLab
# export takes any length: a 12 s window costs ~0.5 s, so it can look much more often.
WINDOW = 12.0              # seconds of audio the model looks at
ANALYZE_EVERY = 1.5        # seconds between model runs once it's sure
ANALYZE_LEARNING = 0.5     # ...while it isn't sure yet (start of a song, after a pause)
ANALYZE_STEADY = 1.5       # ...once the tempo has held for STEADY_RUNS runs (looking less often
                           #    let drifting songs slide off the beat; the AI is busy ~22% anyway,
                           #    less than the old 30 s window's ~35%)
STEADY_RUNS = 3
STEADY_TEMPO = 0.015
MIN_AUDIO = 1.5            # seconds of audio before the first analysis
EDGE = 0.25                # beats this close to the window end are less sure: not used
MIN_BEATS = 4              # steady beats needed in the window to trust it
STALE = 2.5                # beat periods without a detected beat = music stopped/changed
FIT_SECONDS = 6.0          # tempo/phase fitted on the beats of the last this-many seconds...
FIT_HALF_LIFE = 3.0        # ...newer beats counting more (a beat this much older counts half)
# Replay of 5 recordings (share of flashes within 50 ms of a beat): the installed 30 s window / 10 s
# fit got Chop Suey 28-45%, drums 80%; this (12 s window, 6 s fit, a look every 1.5 s) Chop Suey
# 74-94%, drums 74%, clear_snare 58 -> 89%, the steady songs 100%. Longer fits, a curved (speeding
# up) fit, picking the fit length per song, and blending looks were all worse overall.
OUTLIER = 0.10             # beats further than this share of a period off the grid are ignored
MIN_FILLED = 0.6           # ...and most grid slots must have a beat (random hits fit a too-fast grid)
# Don't follow a first guess: two re-checks in a row must agree on the tempo and where the
# beats are (flight log: the first guesses went 110.6 -> 113.1 -> 118.5 BPM with the grid
# jumping 128 and 219 ms; until they agree, flashes come from the real kick drum).
AGREE_TEMPO = 0.015        # tempo within 1.5%
AGREE_SHIFT = 0.05         # beats within 50 ms
MAX_RESIDUAL = 0.08        # remaining beats wobbling more than this (std / period) = not steady
# User, 2026-12-24: "the AI is hallucinating a bit in the middle of the song". Flight log: the tempo
# estimate wobbled 114-119 BPM on a ~117 BPM song and the grid jumped 100-250 ms at re-checks. One
# stray or misplaced beat in the old 6 s plain fit was enough. Offline with one stray beat per 5 s:
# old fit 41-75 ms median error (over half the flashes visibly off), this one 6-11 ms.
NUDGE = 0.3                # share of a live kick's timing error applied to the grid
NUDGE_WINDOW = 0.15        # only kicks within this share of a beat period of a predicted beat
SILENCE_RMS = 1e-4         # audio quieter than this counts as silence (a paused player sends ~0)
QUIET_HOLD = 0.25          # this much silence: stop flashing beats at once ("muted")
SILENCE_STOP = 3.0         # this much: forget the beat plan (a short pause keeps it)
RESUME_WAIT = 1.0          # after the music comes back, re-check the beat this soon
# After a pause the song's beats no longer line up with the old grid (the clock kept
# going), and a re-check that mixed beats from before and after looked "unsteady" and
# threw the beat away (user: "the tempo gets disturbed and it misses a lot of beats").
# So on resume: keep the tempo, forget the phase ("resync", no flashes meanwhile); the
# model re-check only uses beats after the resume, and accepts as few as
# MIN_BEATS_RESUMED if they match the known tempo.
RESYNC_TOLERANCE = 0.08    # beat gap within this share of the known period
MIN_BEATS_RESUMED = 3
# Video test 4 ("Smells Like Teen Spirit"): after pausing YouTube the keyboard
# still flashed ~0.4 s later, because flashes only stopped after 1 s of silence.


def fit_grid(beats, period):
    """A steady grid through the beats: (anchor, period, wobble, beats used). Weighted
    least squares (newer beats count more), refitted twice without beats that are clearly
    off the grid, so one stray or misplaced beat can't tilt the tempo. anchor = the grid
    point nearest the newest beat; wobble = leftover spread (std / period)."""
    b = np.asarray(beats, float)
    anchor = b[-1]
    for _ in range(3):
        idx = np.round((b - anchor) / period)
        w = np.sqrt(0.5 ** ((b[-1] - b) / FIT_HALF_LIFE))
        A = np.vstack([idx, np.ones_like(idx)]).T * w[:, None]
        period, anchor = np.linalg.lstsq(A, b * w, rcond=None)[0]
        res = b - (anchor + np.round((b - anchor) / period) * period)
        keep = np.abs(res) < OUTLIER * period
        if keep.sum() < 4 or keep.all():
            break
        b = b[keep]
    res = b - (anchor + np.round((b - anchor) / period) * period)
    anchor = anchor + np.round((b[-1] - anchor) / period) * period
    return float(anchor), float(period), float(np.std(res) / period), b


class StreamResampler:
    """Streaming windowed-sinc low-pass + linear interpolation to 22050 Hz."""

    def __init__(self, rate, taps=127):
        self.rate = rate
        cutoff = 0.95 * min(SR, rate) / 2
        n = np.arange(taps) - (taps - 1) / 2
        h = np.sinc(2 * cutoff / rate * n) * np.blackman(taps)
        self.h = (h / h.sum()).astype(np.float32)
        self.hist = np.zeros(taps - 1, np.float32)
        self.pos = 0.0                     # next output time, in input samples since start
        self.consumed = 0                  # input samples consumed so far
        self.step = rate / SR
        self.delay = (taps - 1) / 2        # filter delay in input samples

    def push(self, x):
        if self.rate == SR:
            return x.astype(np.float32)
        y = np.convolve(np.concatenate((self.hist, x)), self.h, mode="valid")   # len == len(x)
        self.hist = np.concatenate((self.hist, x))[-(len(self.h) - 1):]
        start = self.consumed - self.delay           # input time of y[0]
        self.consumed += len(x)
        end = start + len(y) - 1
        if self.pos > end:
            return np.zeros(0, np.float32)
        times = np.arange(self.pos, end, self.step)
        self.pos = times[-1] + self.step if len(times) else self.pos
        return np.interp(times - start, np.arange(len(y)), y).astype(np.float32)


class LiveBeats:
    def __init__(self, rate, model=None):
        self.model = model or BeatThis()
        self.window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)  # periodic Hann
        self.lock = threading.Lock()
        self.analysis_ms = 0.0
        self.why = "starting"                          # why there is / isn't a plan (for the log)
        self.enabled = True                            # False: don't run the model at all
        self.on_analysis = None                        # f(window_end, ms, n_beats, plan, why)
        self._thread = None
        self._stop = threading.Event()
        self._wake = threading.Event()                 # set when the music comes back after a pause
        self.reset(rate)

    def reset(self, rate):
        """Start over, e.g. for a new output device (maybe another sample rate)."""
        with self.lock:
            self.resampler = StreamResampler(rate)
            self.audio = np.zeros(N_FFT // 2, np.float32)  # recent 22.05 kHz samples (half a window of lead-in)
            self.frames = deque(maxlen=int(WINDOW * FPS))  # log-mel frames
            self.frame_times = deque(maxlen=int(WINDOW * FPS))  # capture time of each frame's centre
            self.plan = None                               # (anchor beat time, period, beats/bar, bar index of anchor)
            self.confirmed = False                         # two re-checks agreed on the plan
            self.last_analysis = None
            self.total_audio = 0.0
            self.quiet_since = None
            self.muted = False                             # True while the music is paused
            self.resync = False                            # True after a pause until the beat is re-locked
            self.resumed_at = -float("inf")                # when the music last came back
            self.tempos = deque(maxlen=STEADY_RUNS)        # recent plan periods, to spot a steady song
            self.generation = getattr(self, "generation", 0) + 1

    # ------------------------------------------------------------ audio in
    def feed(self, samples, t, rate):
        """Mono samples whose last one was captured at time t."""
        samples = np.asarray(samples, np.float32)
        if len(samples) and float(np.sqrt(np.mean(samples ** 2))) < SILENCE_RMS:
            if self.quiet_since is None:
                self.quiet_since = t
            quiet = t - self.quiet_since
            if quiet >= QUIET_HOLD:
                self.muted = True                      # paused: no beat flashes from now on
            if quiet >= SILENCE_STOP and self.plan is not None:
                self.plan, self.why = None, "silence"  # a long pause: forget the beat
        elif len(samples):
            if self.muted:                             # music is back: re-lock, re-check soon
                self.muted = False
                if self.plan is not None:
                    self.resync = True                 # tempo kept, phase unknown
                self.resumed_at = t
                self._wake.set()
            self.quiet_since = None
        y = self.resampler.push(samples)
        if not len(y):
            return
        self.total_audio += len(y) / SR
        self.audio = np.concatenate((self.audio, y))
        new, new_times = [], []
        k = 0
        while len(self.audio) - k * HOP >= N_FFT:      # one frame every HOP samples
            seg = self.audio[k * HOP:k * HOP + N_FFT]
            mag = np.abs(np.fft.rfft(seg * self.window)) / np.sqrt(N_FFT)
            new.append(np.log1p(1000.0 * (mag.astype(np.float32) @ self.model.fb)))
            centre = k * HOP + N_FFT // 2              # frame centre, index into self.audio
            new_times.append(t - (len(self.audio) - 1 - centre) / SR)
            k += 1
        self.audio = self.audio[k * HOP:]
        with self.lock:
            self.frames.extend(new)
            self.frame_times.extend(new_times)

    # ------------------------------------------------------------ analysis
    def analyze(self, now=None):
        """Run the model on the current window and update the beat plan."""
        with self.lock:
            if not self.enabled:                       # beat following switched off: no CPU spent
                self.plan, self.why = None, "off"
                return
            if self.total_audio < MIN_AUDIO or len(self.frames) < 50:
                return
            if self.quiet_since is not None:           # paused / between songs: don't spend CPU
                return                                 # (feed() drops the plan after SILENCE_STOP)
            spect = np.array(self.frames, np.float32)
            times = np.array(self.frame_times)
            generation = self.generation
        start = time.perf_counter()
        n = len(spect)
        b, d = self.model.run(spect)
        self.analysis_ms = (time.perf_counter() - start) * 1000
        beat_f = self.model.peaks(b)                   # in frames since window start (via /FPS)
        down_f = self.model.peaks(d)
        to_time = lambda sec: np.interp(sec * FPS, np.arange(n), times)
        beats = to_time(beat_f) if len(beat_f) else np.zeros(0)
        downs = to_time(down_f) if len(down_f) else np.zeros(0)
        if generation != self.generation:
            return                                     # the device changed while we were thinking
        self.last_analysis = (beats, downs)
        if self.quiet_since is None:                   # paused meanwhile: keep the plan as it was
            self._plan_from(beats, downs, times[-1])
        if self.on_analysis:
            self.on_analysis(times[-1], self.analysis_ms, len(beats), self.plan, self.why)

    @property
    def ready(self):
        """Predictions are good to flash: a plan, music playing, and in sync."""
        return self.plan is not None and self.confirmed and not self.muted and not self.resync

    def _give_up(self, why):
        if self.resync and self.plan is not None:
            self.why = f"re-syncing ({why})"           # keep the tempo for the next re-check
        else:
            self.plan, self.why = None, why

    def _plan_from(self, beats, downs, window_end):
        since = self.resumed_at - 0.05                 # beats from before a pause don't fit the new grid
        sure = beats[(beats < window_end - EDGE) & (beats >= since)]
        downs = downs[downs >= since]
        recent = sure[sure > window_end - FIT_SECONDS]
        known = self.plan[1] if self.plan is not None else None
        enough = len(recent) >= MIN_BEATS
        if not enough and known and len(recent) >= MIN_BEATS_RESUMED:
            enough = abs(float(np.median(np.diff(recent))) - known) / known <= RESYNC_TOLERANCE
        if not enough:
            return self._give_up(f"only {len(recent)} beats")
        period = float(np.median(np.diff(recent[-12:])))
        anchor, period, wobble, recent = fit_grid(recent, period)
        slots = round((recent[-1] - recent[0]) / period) + 1
        filled = len(np.unique(np.round((recent - anchor) / period)))
        if filled < MIN_FILLED * slots:
            return self._give_up(f"only {filled} of {slots} beats there")
        if len(recent) < (MIN_BEATS_RESUMED if known else MIN_BEATS):
            return self._give_up(f"only {len(recent)} beats on the grid")
        if wobble > MAX_RESIDUAL:
            return self._give_up(f"unsteady ({wobble:.2f})")
        if window_end - recent[-1] > STALE * period + EDGE:
            return self._give_up("no recent beats")
        self.why = "ok"
        self.resync = False
        # bar: beats per bar from downbeat spacing (3 or 4), and the anchor beat's place in the bar
        per_bar = 4
        d = downs[downs < window_end - EDGE]
        if len(d) >= 2:
            per_bar = 3 if round(float(np.median(np.diff(d))) / period) == 3 else 4
        bar_index = 0
        if len(d):
            k = int(round((anchor - d[-1]) / period))
            bar_index = k % per_bar
        old = self.plan
        agree = False
        if old is not None:
            d = (anchor - old[0]) % old[1]
            agree = (abs(period - old[1]) / old[1] <= AGREE_TEMPO
                     and min(d, old[1] - d) <= AGREE_SHIFT)
        self.confirmed = old is not None and (self.confirmed or agree)
        self.plan = (float(anchor), float(period), per_bar, bar_index)

    def nudge(self, t):
        """A live kick at time t: if it's near a predicted beat, pull the grid toward it.
        Keeps the predictions in sync between model runs when the tempo drifts."""
        plan = self.plan
        if plan is None or self.resync:                # after a pause only the model re-locks
            return
        anchor, period, per_bar, bar_index = plan
        k = round((t - anchor) / period)
        err = t - (anchor + k * period)
        if abs(err) <= NUDGE_WINDOW * period:
            self.plan = (anchor + NUDGE * err, period, per_bar, bar_index)

    def upcoming(self, after, until):
        """Predicted beats (time, position in bar) with after < time <= until."""
        plan = self.plan
        if plan is None:
            return []
        anchor, period, per_bar, bar_index = plan
        k0 = int(np.floor((after - anchor) / period)) + 1
        out = []
        k = k0
        while anchor + k * period <= until:
            out.append((anchor + k * period, (bar_index + k) % per_bar))
            k += 1
        return out

    # ------------------------------------------------------------ background
    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def next_wait(self):
        """Seconds until the next model run: often while learning, rarely once steady."""
        if self.plan is None or not self.confirmed or self.resync:
            if self.plan is None:
                self.tempos.clear()
            return ANALYZE_LEARNING
        self.tempos.append(self.plan[1])
        recent = list(self.tempos)[-STEADY_RUNS:]
        if len(recent) == STEADY_RUNS and (max(recent) - min(recent)) / min(recent) <= STEADY_TEMPO:
            return ANALYZE_STEADY
        return ANALYZE_EVERY

    def _run(self):
        wait = ANALYZE_LEARNING
        while not self._stop.is_set():
            resumed = self._wake.wait(wait)
            self._wake.clear()
            if self._stop.is_set():
                break
            if resumed and self._stop.wait(RESUME_WAIT):   # give it some new music first
                break
            try:
                self.analyze()
            except Exception:
                self.plan = None
            wait = self.next_wait()

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
