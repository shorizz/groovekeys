import pytest

from groovekeys.beatflash import BeatFlasher


def timeline(flasher, until=3.0, dt=0.001):
    """(time, level) every time the shown level changes."""
    out, t = [], 0.0
    while t <= until:
        for level in flasher.due(t):
            out.append((round(t, 3), level))
        t += dt
    return out


def test_every_beat_is_a_staircase():
    f = BeatFlasher("every", top=2, rest=1, mid=1.8)
    for i in range(4):
        f.add_beat(0.5 * i, i % 4)
    levels = [lv for _, lv in timeline(f)]
    assert levels == [2, 1.8, 1] * 4


def test_half_flashes_beats_1_and_3_only():
    f = BeatFlasher("half", top=2, rest=1, mid=1.8)
    for i in range(8):
        f.add_beat(0.5 * i, i % 4)
    starts = [t for t, lv in timeline(f, until=5) if lv == 2]
    assert starts == pytest.approx([0.0, 1.0, 2.0, 3.0], abs=0.002)


def test_accent_makes_beat_1_longer():
    f = BeatFlasher("accent", top=2, rest=1, mid=1.8)
    for i in range(4):
        f.add_beat(0.5 * i, i % 4)
    tl = timeline(f)
    rests = [t for t, lv in tl if lv == 1]
    assert rests[0] == pytest.approx(0.30, abs=0.002)      # beat 1: 0.15 High + 0.15 MID
    assert rests[1] - 0.5 == pytest.approx(0.12, abs=0.002) # others: 0.07 + 0.05


def test_no_mid_means_no_tail():
    f = BeatFlasher("every", top=2, rest=1, mid=None)
    f.add_beat(0.0, 0)
    assert [lv for _, lv in timeline(f)] == [2, 1]


def test_a_new_beat_replaces_the_rest_of_the_last_flash():
    f = BeatFlasher("accent", top=2, rest=1, mid=1.8)
    f.add_beat(0.0, 0)          # would rest at 0.30
    f.add_beat(0.2, 1)          # comes during the tail
    tl = timeline(f)
    assert [lv for _, lv in tl] == [2, 1.8, 2, 1.8, 1]


def test_rejects_unknown_pattern():
    with pytest.raises(ValueError):
        BeatFlasher("sometimes", top=2, rest=1)


def test_calm_is_a_soft_flash_on_every_other_beat():
    f = BeatFlasher("every", top=2, rest=1, mid=1.8)
    for i in range(4):
        f.add_beat(0.5 * i, i % 4, "calm")
    tl = timeline(f)
    assert [lv for _, lv in tl] == [1.8, 1] * 2              # beats 1 and 3, never High
    assert [t for t, lv in tl if lv == 1.8] == [0.0, 1.0]


def test_intense_holds_high_longer():
    f = BeatFlasher("every", top=2, rest=1, mid=1.8)
    f.add_beat(0.0, 0, "intense")
    assert timeline(f) == [(0.0, 2), (0.15, 1.8), (0.27, 1)]


def test_styles_only_change_every():
    f = BeatFlasher("half", top=2, rest=1, mid=1.8)
    f.add_beat(0.0, 0, "calm")
    assert [lv for _, lv in timeline(f)] == [2, 1.8, 1]
