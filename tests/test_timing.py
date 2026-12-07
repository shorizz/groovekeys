import pytest

from groovekeys.timing import Scheduler, output_delay, predicted_delay


def test_output_delay_subtracts_keyboard_and_pipeline_lag_and_clamps():
    assert output_delay(0.080) == pytest.approx(0.030)
    assert output_delay(0.030) == 0.0          # wired speakers: flash as fast as possible
    assert output_delay(2.0) == 0.6


def test_no_extra_wait_for_bluetooth():
    # user's call: Bluetooth headphones are timed exactly like speakers
    for latency in (0.030, 0.080):
        assert output_delay(latency, bluetooth=True) == output_delay(latency)
        assert predicted_delay(latency, bluetooth=True) == predicted_delay(latency)


def test_scheduler_releases_values_in_order_after_delay():
    s = Scheduler(delay=0.1)
    s.push(1.0, "a")
    s.push(1.05, "b")
    assert s.due(1.09) == []
    assert s.due(1.10) == ["a"]
    assert s.due(2.0) == ["b"]
    assert len(s) == 0


def test_set_delay_drops_queued_values():
    s = Scheduler(delay=0.1)
    s.push(1.0, "a")
    s.set_delay(0.2)
    assert s.due(5.0) == [] and s.delay == 0.2
