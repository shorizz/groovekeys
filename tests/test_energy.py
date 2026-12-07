"""Auto energy: calm / normal / intense, compared with the same song."""
import numpy as np

from groovekeys.energy import EnergyMeter

RATE = 8000


def noise(seconds, db, seed=0):
    rng = np.random.default_rng(seed)
    return (rng.standard_normal(int(seconds * RATE)) * 10 ** (db / 20)).astype(np.float32)


def play(meter, audio):
    styles = []
    for i in range(0, len(audio), RATE // 20):
        meter.feed(audio[i:i + RATE // 20], RATE)
        styles.append(meter.style)
    return styles


def test_steady_music_is_normal():
    m = EnergyMeter()
    assert set(play(m, noise(30, -20))) == {"normal"}


def test_loud_after_quiet_is_intense_and_quiet_after_loud_is_calm():
    m = EnergyMeter()
    play(m, noise(20, -30))
    assert play(m, noise(6, -18, 1))[-1] == "intense"
    play(m, noise(10, -18, 2))
    assert play(m, noise(8, -32, 3))[-1] == "calm"


def test_small_wobble_does_not_switch():
    m = EnergyMeter()
    wobble = np.concatenate([noise(2, -20 + (i % 2) * 1.0, i) for i in range(20)])
    assert set(play(m, wobble)) == {"normal"}


def test_a_long_pause_starts_a_new_song():
    m = EnergyMeter()
    play(m, noise(20, -30)); play(m, noise(6, -15, 1))
    assert m.style == "intense"
    play(m, np.zeros(4 * RATE, np.float32))
    assert m.style == "normal" and not m.blocks
