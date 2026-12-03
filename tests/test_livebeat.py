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
    t = feed_silence(lb, 10.0, pause)
    t += 0.05
    lb.feed(np.full(2400, 0.1, np.float32), t, 48000)
    return lb, t


def test_after_resume_it_waits_to_relock_instead_of_flashing_the_old_grid():
    lb, t = paused_and_resumed()
    assert lb.resync and not lb.ready
    assert lb.plan[1] == pytest.approx(0.5, abs=1e-3)      # tempo remembered


def test_two_kicks_one_beat_apart_relock_the_grid():
    lb, t = paused_and_resumed()
    lb.nudge(t + 0.13)                                     # song came back at a new phase
    assert lb.resync
    lb.nudge(t + 0.63)                                     # 0.5 s later: one beat
    assert lb.ready
    up = [b for b, _ in lb.upcoming(t + 0.64, t + 2.2)]
    assert up == pytest.approx([t + 1.13, t + 1.63, t + 2.13], abs=1e-6)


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
    new = t + 0.2 + np.arange(0, 4) * 0.4                  # a different tempo, only 4 beats
    lb._plan_from(new, np.array([]), window_end=new[-1] + 0.6)
    assert lb.resync and not lb.ready                      # not trusted yet: kick flashes go on


def test_long_silence_forgets_the_beat():
    lb = make()
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    feed_silence(lb, 10.0, 3.2)
    assert lb.muted and lb.plan is None


def test_analyses_slow_down_once_the_tempo_holds_and_speed_up_when_lost():
    from groovekeys.livebeat import ANALYZE_EVERY, ANALYZE_LEARNING, ANALYZE_STEADY
    lb = make()
    assert lb.next_wait() == ANALYZE_LEARNING                 # no plan yet
    beats = np.arange(0.0, 10.0, 0.5)
    lb._plan_from(beats, beats[::4], window_end=10.0)
    assert lb.next_wait() == ANALYZE_EVERY                    # 1 steady run
    assert lb.next_wait() == ANALYZE_EVERY                    # 2
    assert lb.next_wait() == ANALYZE_STEADY                   # 3 in a row: relax
    faster = np.arange(0.0, 10.0, 0.45)
    lb._plan_from(faster, faster[::4], window_end=10.0)
    assert lb.next_wait() == ANALYZE_EVERY                    # tempo changed: look more often
    lb.plan = None
    assert lb.next_wait() == ANALYZE_LEARNING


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
