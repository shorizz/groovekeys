import pytest

from groovekeys.lights import PreviewLight
from groovekeys.lights.output import LightOutput


def run_for(output, start, seconds, dt=0.0005):
    t = start
    while t < start + seconds:
        output.tick(t)
        yield t, output.shown
        t += dt


def test_whole_levels_are_set_once():
    light = PreviewLight()
    out = LightOutput(light)
    out.set(1, 0.0)
    list(run_for(out, 0.0, 0.05))
    out.set(2, 0.05)
    assert light.history == [1, 2] and not out.dithering


def test_mid_flips_with_80_percent_on_high():
    light = PreviewLight()
    out = LightOutput(light)
    out.set(1.8, 0.0)
    assert out.dithering
    shown = [s for _, s in run_for(out, 0.0, 0.1)]
    assert set(shown) == {1, 2}
    assert shown.count(2) / len(shown) == pytest.approx(0.8, abs=0.06)
    switches = len(light.history)
    assert 15 <= switches <= 25                 # ~200 switches/s for 0.1 s


def test_driver_errors_are_counted_not_raised():
    class Broken(PreviewLight):
        def set(self, level):
            raise OSError("hiccup")
    out = LightOutput(Broken())
    out.set(2, 0.0)
    assert out.errors == 1
