"""End-to-end checks of the core on synthetic audio: a kick drum should give one
High flash per beat, on time, with the light back on its resting step between."""
import numpy as np

from groovekeys.offline import run

RATE = 44100
SNARE_SPLIT = {"mode": "steps", "triggers": {"kick", "bass", "low"}, "soft": {"bass", "low"},
               "targets": {"low": 4.0}}


def kick_track(bpm=120, seconds=10, rate=RATE):
    rng = np.random.default_rng(0)
    out = 0.002 * rng.standard_normal(seconds * rate).astype(np.float32)   # faint noise floor
    t = np.arange(int(0.25 * rate)) / rate
    kick = 0.8 * np.sin(2 * np.pi * (60 + 60 * np.exp(-t * 30)) * t) * np.exp(-t * 18)
    beats = np.arange(0.5, seconds - 0.3, 60 / bpm)
    for b in beats:
        i = int(b * rate)
        out[i:i + len(kick)] += kick.astype(np.float32)
    return out, beats


def snare(rate=RATE):
    """Noise burst kept above 350 Hz, so it lands in the snare range, not the bass."""
    rng = np.random.default_rng(1)
    n = int(0.12 * rate)
    pad = int(0.02 * rate)                       # room for the filter to ring in, so no click
    burst = np.zeros(n + 2 * pad)
    burst[pad:pad + n] = rng.standard_normal(n) * np.exp(-np.arange(n) / rate * 35)
    spec = np.fft.rfft(burst)                    # envelope first, then filter: no low leftovers
    spec[np.fft.rfftfreq(len(burst), 1 / rate) < 350] = 0
    burst = np.fft.irfft(spec, len(burst))[pad:]
    return (0.5 * burst / np.abs(burst).max()).astype(np.float32)


def kick_snare_track():
    audio, kicks = kick_track(bpm=70, seconds=12)    # kick every 0.86 s
    sn = snare()
    snares = kicks + 30 / 70                          # snare on the off-beat (0.43 s later)
    snares = snares[snares < 11.7]                    # all within the 12 s track
    for b in snares:
        i = int(b * RATE)
        audio[i:i + len(sn)] += sn[:len(audio) - i]
    return audio, kicks, snares


def step_near(changes, t):
    ons = [s for c, s in changes if 0 <= c - t <= 0.035]
    return max(ons) if ons else None


def test_silence_rests_on_low():
    levels, changes = run(np.zeros(3 * RATE, dtype=np.float32), RATE)
    assert levels.max() == 0.0 and changes == []      # never leaves the resting step


def test_kick_track_flashes_high_on_each_beat_and_rests_between():
    audio, beats = kick_track()
    _, changes = run(audio, RATE)
    highs = [t for t, s in changes if s == 2]
    late_beats = beats[beats > 1.5]                     # analyzer needs a moment to learn the song
    hit = [b for b in late_beats if any(0 <= h - b <= 0.035 for h in highs)]
    assert len(hit) >= 0.9 * len(late_beats), (highs, late_beats)
    assert sum(s == 0 for _, s in changes) <= 2         # no snares here, so (almost) no blinks
    rests = [t for t, s in changes if s == 1]
    gaps = list(zip(late_beats, late_beats[1:]))
    assert sum(any(a < r < b for r in rests) for a, b in gaps) >= 0.9 * len(gaps)


def test_default_snare_does_nothing():
    audio, kicks, snares = kick_snare_track()
    _, changes = run(audio, RATE)
    late = lambda xs: [x for x in xs if 2.0 < x < 11.5]
    kick_steps = [step_near(changes, t) for t in late(kicks)]
    snare_steps = [step_near(changes, t) for t in late(snares)]
    assert kick_steps.count(2) >= 0.9 * len(kick_steps), kick_steps
    assert all(s is None for s in snare_steps), snare_steps


def test_snare_option_kick_high_snare_mid():
    from groovekeys.listen import SNARE_BLINKS
    audio, kicks, snares = kick_snare_track()
    _, changes = run(audio, RATE, settings=dict(SNARE_BLINKS))
    late = lambda xs: [x for x in xs if 2.0 < x < 11.5]
    kick_steps = [step_near(changes, t) for t in late(kicks)]
    snare_steps = [step_near(changes, t) for t in late(snares)]
    assert kick_steps.count(2) >= 0.9 * len(kick_steps), kick_steps
    assert sum(s == 1.8 for s in snare_steps) >= 0.7 * len(snare_steps), snare_steps
    assert snare_steps.count(2) <= 0.1 * len(snare_steps), snare_steps


def test_snare_split_kick_high_snare_low_on_dark_rest():
    audio, kicks, snares = kick_snare_track()
    _, changes = run(audio, RATE, settings=dict(SNARE_SPLIT), rest=0)
    late = lambda xs: [x for x in xs if 2.0 < x < 11.5]
    kick_steps = [step_near(changes, t) for t in late(kicks)]
    snare_steps = [step_near(changes, t) for t in late(snares)]
    assert kick_steps.count(2) >= 0.9 * len(kick_steps), kick_steps
    assert snare_steps.count(1) >= 0.7 * len(snare_steps), snare_steps


def test_busy_song_flashes_at_most_every_0_35_s():
    audio, _ = kick_track(bpm=360)                      # kicks every 1/6 s
    _, changes = run(audio, RATE)
    flashes = [t for t, s in changes if s == 2]
    assert np.all(np.diff(flashes) >= 0.35 - 1e-9)


def test_change_rate_stays_within_hardware_limit():
    audio, _ = kick_track(bpm=180)
    _, changes = run(audio, RATE)
    times = np.array([t for t, _ in changes])
    assert np.all(np.diff(times) >= 1 / 50 - 1e-9)   # never faster than Phase 0 proved safe
