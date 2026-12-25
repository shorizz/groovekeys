"""LiveBeats logic with made-up beats (no model file, no audio device needed)."""
import numpy as np
import pytest

from groovekeys.beatthis import BeatThis
from groovekeys.livebeat import LiveBeats, StreamResampler


class FakeModel:
    fb = np.zeros((513, 128), np.float32)
    peaks = staticmethod(BeatThis.peaks)


def make(rate=48000):
    return LiveBeats(rate, FakeModel())


def test_steady_beats_give_a_plan_and_predictions():
    lb = make()
    beats = np.arange(0.0, 10.0, 0.5)
    downs = beats[::4]
    lb._plan_from(beats, downs, window_end=10.0)
    anchor, period, per_bar, _ = lb.plan
    assert period == pytest.approx(0.5, abs=1e-3) and per_bar == 4
    up = lb.upcoming(10.0 - 1e-6, 12.0 + 1e-6)
    assert [t for t, _ in up] == pytest.approx([10.0, 10.5, 11.0, 11.5, 12.0], abs=1e-3)
    assert [pos for _, pos in up] == [0, 1, 2, 3, 0]        # beat 1 lands on the downbeats


def test_three_beats_per_bar():
    lb = make()
    beats = np.arange(0.0, 10.0, 0.6)
    lb._plan_from(beats, beats[::3], window_end=10.0)
    assert lb.plan[2] == 3


def test_too_few_or_unsteady_beats_give_no_plan():
    lb = make()
    lb._plan_from(np.array([1.0, 2.0, 3.0]), np.array([]), window_end=10.0)
    assert lb.plan is None
    rng = np.random.default_rng(0)
    messy = np.sort(rng.uniform(2, 10, 20))
    lb._plan_from(messy, np.array([]), window_end=10.0)
    assert lb.plan is None


def test_stale_beats_mean_the_music_stopped():
    lb = make()
    beats = np.arange(0.0, 5.0, 0.5)                      # nothing in the last 5 s
    lb._plan_from(beats, beats[::4], window_end=10.0)
    assert lb.plan is None


def test_live_kick_nudges_the_grid():
    lb = make()
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    before = lb.plan[0]
    lb.nudge(10.53)                                        # kick 30 ms after a predicted beat
    assert lb.plan[0] - before == pytest.approx(0.3 * 0.03, abs=1e-6)
    lb.nudge(10.25)                                        # off-beat kick: ignored
    assert lb.plan[0] - before == pytest.approx(0.3 * 0.03, abs=1e-6)


def feed_silence(lb, start, seconds):
    n = int(round(seconds / 0.05))
    for i in range(n):
        lb.feed(np.zeros(2400, np.float32), start + 0.05 * (i + 1), 48000)
    return start + 0.05 * n


def test_pause_mutes_quickly_but_keeps_the_beat_for_a_short_pause():
    lb = make()
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    t = feed_silence(lb, 10.0, 0.30)                       # paused for 0.3 s
    assert lb.muted and lb.plan is not None                # flashes stop, beat remembered
    lb.feed(np.full(2400, 0.1, np.float32), t + 0.05, 48000)   # music is back
    assert not lb.muted and lb.plan is not None
    assert lb._wake.is_set()                               # re-check the beat soon


def paused_and_resumed(pause=1.0):
    """A plan at 0.5 s/beat, then a pause, then music again. Returns (lb, resume time)."""
    lb = make()
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    lb._plan_from(beats, beats[::4], window_end=10.0)     # two re-checks agreed: trusted
    t = feed_silence(lb, 10.0, pause)
    t += 0.05
    lb.feed(np.full(2400, 0.1, np.float32), t, 48000)
    return lb, t


def test_after_resume_it_waits_to_relock_instead_of_flashing_the_old_grid():
    lb, t = paused_and_resumed()
    assert lb.resync and not lb.ready
    assert lb.plan[1] == pytest.approx(0.5, abs=1e-3)      # tempo remembered


def test_kicks_dont_relock_after_a_pause_only_the_model_does():
    lb, t = paused_and_resumed()
    plan = lb.plan
    lb.nudge(t + 0.13)                                     # song came back at a new phase
    lb.nudge(t + 0.63)                                     # 0.5 s later: one beat (or a bass note)
    assert lb.resync and not lb.ready and lb.plan == plan


def test_random_kicks_dont_relock():
    lb, t = paused_and_resumed()
    lb.nudge(t + 0.10)
    lb.nudge(t + 0.41)                                     # 0.31 s: not 1 or 2 beats
    assert lb.resync


def test_recheck_after_resume_ignores_beats_from_before_the_pause():
    lb, t = paused_and_resumed()
    old = np.arange(0.0, 10.0, 0.5)                        # before the pause
    new = t + 0.2 + np.arange(0, 4) * 0.5                  # 4 beats after, at a new phase
    lb._plan_from(np.concatenate([old, new]), np.array([]), window_end=new[-1] + 0.6)
    assert lb.ready
    assert lb.plan[0] == pytest.approx(new[-1], abs=0.01)


def test_new_song_after_resume_needs_enough_beats():
    lb, t = paused_and_resumed()
    new = t + 0.2 + np.arange(0, 3) * 0.4                  # a different tempo, only 3 beats
    lb._plan_from(new, np.array([]), window_end=new[-1] + 0.6)
    assert lb.resync and not lb.ready                      # not trusted yet: the light rests


def test_long_silence_forgets_the_beat():
    lb = make()
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    feed_silence(lb, 10.0, 3.2)
    assert lb.muted and lb.plan is None


def test_looks_often_until_sure_then_settles():
    from groovekeys.livebeat import ANALYZE_EVERY, ANALYZE_LEARNING, ANALYZE_STEADY
    lb = make()
    assert lb.next_wait() == ANALYZE_LEARNING                 # no plan yet
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    assert lb.next_wait() == ANALYZE_LEARNING                 # a first guess: check again soon
    lb._plan_from(beats, beats[::4], window_end=10.0)
    assert lb.ready and lb.next_wait() == ANALYZE_EVERY       # two looks agreed: sure
    lb.next_wait()
    assert lb.next_wait() == ANALYZE_STEADY                   # tempo held 3 runs
    lb.plan = None
    assert lb.next_wait() == ANALYZE_LEARNING                 # lost: look often again


def test_first_beats_after_two_seconds_are_enough():
    lb = make()
    beats = np.arange(0.1, 2.0, 0.47)                         # 4 beats in the first 2 s
    lb._plan_from(beats, np.array([]), window_end=2.0)
    lb._plan_from(beats, np.array([]), window_end=2.0)
    assert lb.ready and lb.plan[1] == pytest.approx(0.47, abs=1e-3)


def test_resampler_keeps_the_right_amount_of_audio():
    r = StreamResampler(48000)
    out = sum(len(r.push(np.zeros(480, np.float32))) for _ in range(100))   # 1 s in 10 ms chunks
    lead = r.delay * 22050 / 48000                       # the filter's start-up delay (~1.3 ms)
    assert out == pytest.approx(22050 - lead, abs=3)


def test_feed_makes_50_frames_per_second():
    lb = make()
    for i in range(100):                                   # 2 s of quiet noise
        lb.feed(np.full(960, 0.01, np.float32), 0.02 * (i + 1), 48000)
    assert len(lb.frames) == pytest.approx(100, abs=2)
    gaps = np.diff(np.array(lb.frame_times))
    assert np.median(gaps) == pytest.approx(0.02, abs=1e-3)


def test_one_stray_beat_does_not_tilt_the_tempo():
    from groovekeys.livebeat import fit_grid
    rng = np.random.default_rng(0)
    beats = np.arange(24) * 0.512 + rng.normal(0, 0.008, 24)      # ~117 BPM, 8 ms model jitter
    beats = np.sort(np.append(beats, [beats[17] + 0.23]))          # a stray off-beat detection
    anchor, period, wobble, used = fit_grid(beats, 0.512)
    assert abs(period - 0.512) < 0.002                             # tempo within 0.4%
    assert abs(anchor - 23 * 0.512) < 0.015 and wobble < 0.05
    assert len(used) == 24                                         # the stray one was left out


def test_each_beat_is_scheduled_once_even_when_the_grid_moves_later():
    from groovekeys.engine import Engine
    from groovekeys.lights import PreviewLight

    class Live:
        plan = (10.0, 0.5, 4, 0)
        def upcoming(self, after, until):
            a, p = self.plan[0], self.plan[1]
            k = int(np.floor((after - a) / p)) + 1
            out = []
            while a + k * p <= until:
                out.append((a + k * p, k % 4)); k += 1
            return out

    e = Engine(PreviewLight(), beats="every")
    from groovekeys.beatflash import BeatFlasher
    e.flasher = BeatFlasher("every", top=2, rest=1, mid=1.8)
    e.live = Live()
    e.beats_mode = "every"
    e._beat_delay = 0.0
    added = []
    e.flasher.add_beat = lambda at, pos, style="normal": added.append(round(at, 3))
    for i in range(80):                                            # 8 s, every 10 ms
        now = 10.0 + i * 0.01
        if i == 30:
            e.live.plan = (10.08, 0.5, 4, 0)                       # a re-check moves the grid 80 ms later
        e._follow(now)
    assert added == sorted(set(added))                             # no beat twice
    assert all(b - a > 0.25 for a, b in zip(added, added[1:]))     # no double flashes


def test_a_first_guess_is_not_followed_until_a_recheck_agrees():
    lb = make()
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    assert lb.plan is not None and not lb.ready            # one guess: kick flashes still
    lb._plan_from(beats * 1.04, beats[::4] * 1.04, window_end=10.4)
    assert not lb.ready                                    # 4% different tempo: disagrees
    lb._plan_from(beats * 1.04, beats[::4] * 1.04, window_end=10.4)
    assert lb.ready                                        # same again: follow it
