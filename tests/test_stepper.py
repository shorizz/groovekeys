import pytest

from groovekeys.stepper import StepMapper


def run(mapper, levels, dt=0.01, start=0.0):
    """Feed levels dt apart; return the step shown after each one."""
    out = []
    for i, x in enumerate(levels):
        mapper.update(x, start + i * dt)
        out.append(mapper.step)
    return out


def test_three_level_keyboard_rests_on_low():
    m = StepMapper(2)
    assert m.rest == 1 and m.step == 1
    assert run(m, [0.0] * 5) == [1] * 5


def test_big_beat_is_a_short_high_pulse_then_back_to_low():
    m = StepMapper(2, mid=None)
    # one hit at 0.9 that fades slowly, like the analyzer does
    steps = run(m, [0.0] + [0.9 * 0.97 ** i for i in range(40)])
    assert steps[1] == 2                        # flashes immediately
    assert steps[10] == 2                       # still up just under 0.1 s later
    assert all(s == 1 for s in steps[13:])      # back to Low, even though the fade continues


def test_kick_steps_down_through_mid_staircase():
    m = StepMapper(2)
    assert m.mid == pytest.approx(1.8)
    steps = run(m, [0.0] + [0.9 * 0.97 ** i for i in range(40)])
    assert steps[1] == 2                        # High...
    assert steps[15] == pytest.approx(1.8)      # ...then MID for ~0.1 s...
    assert all(s == 1 for s in steps[23:])      # ...then rest on Low


def test_snare_sized_hit_flashes_mid():
    steps = run(StepMapper(2), [0.0, 0.45] + [0.45 * 0.97 ** i for i in range(20)])
    assert steps[1] == pytest.approx(1.8)
    assert all(s == 1 for s in steps[13:])


def test_mid_only_where_tested():
    assert StepMapper(1).mid is None            # on/off keyboard
    assert StepMapper(10).mid is None           # many-step keyboard
    assert StepMapper(2, rest=0).mid is None    # dark-resting


def test_snare_sized_hit_blinks_down_without_mid():
    steps = run(StepMapper(2, mid=None), [0.0, 0.45] + [0.45 * 0.97 ** i for i in range(20)])
    assert steps[1] == 0                        # blinks off right away
    assert steps[7] == 0                        # ~70 ms later still off
    assert all(s == 1 for s in steps[10:])      # back to Low after ~80 ms


def test_faint_hit_does_nothing():
    assert run(StepMapper(2), [0.0, 0.2]) == [1, 1]


def test_kick_cuts_a_blink_short():
    m = StepMapper(2, mid=None)
    run(m, [0.0, 0.45, 0.45, 0.45])             # blinking at 0.01..
    assert m.step == 0
    assert m.update(1.0, 0.04) == 2             # kick 30 ms later: straight up


def test_blink_never_interrupts_a_kick():
    m = StepMapper(2, mid=None)
    run(m, [0.0, 1.0, 0.0, 0.45, 0.0])
    assert m.step == 2


def test_on_off_keyboard_has_no_blinks():
    assert run(StepMapper(1), [0.0, 0.45]) == [0, 0]


def test_dark_rest_still_possible():
    m = StepMapper(2, rest=0)
    assert run(m, [0.0, 0.4])[-1] == 1
    assert run(StepMapper(2, rest=0), [0.0, 0.2])[-1] == 0


def test_on_off_keyboard_rests_off_and_flashes_on_beats():
    m = StepMapper(1)
    assert m.rest == 0
    assert run(m, [0.0, 0.4])[-1] == 0
    assert run(StepMapper(1), [0.0, 0.9])[-1] == 1


def test_flashes_are_at_least_min_gap_apart():
    m = StepMapper(2, mid=None, min_gap=0.25)
    hits = [0.0, 0.9] + [0.0] * 14 + [0.9]      # second hit 0.15 s after the first
    run(m, hits)
    assert m.step == 1                          # too soon: ignored
    m.update(0.0, 0.29)
    assert m.update(0.9, 0.30) == 2             # 0.29 s after the first: allowed


def test_bigger_hit_upgrades_a_pulse():
    m = StepMapper(3, rest=0)                   # steps: 0.3 / 0.45 / 0.6
    assert run(m, [0.0, 0.4, 0.4, 0.9]) == [0, 1, 1, 3]


def test_rate_limit_delays_change_until_allowed():
    m = StepMapper(2, mid=None, pulse=0.04, min_gap=0.0, max_rate=10, max_up_rate=20)
    assert m.update(0.9, 0.00) == 2
    assert m.update(0.9, 0.05) is None          # pulse over but dimming too soon
    assert m.update(0.9, 0.10) == 1
    m.update(0.0, 0.12)
    assert m.update(0.9, 0.13) is None          # brightening too soon
    assert m.update(0.9, 0.16) == 2


def test_many_levels_rest_in_the_middle():
    m = StepMapper(10)
    assert m.rest == 5
    assert m.up[0] == pytest.approx(0.3) and m.up[-1] == pytest.approx(0.6)


def test_rejects_bad_levels():
    with pytest.raises(ValueError):
        StepMapper(0)
    with pytest.raises(ValueError):
        StepMapper(2, rest=2)
