import sys

import pytest

from groovekeys.lights import PreviewLight


def test_restore_brings_back_original_level_once():
    light = PreviewLight()
    light.set(1)
    light.remember()
    light.set(2)
    light.restore()
    light.restore()                     # second call does nothing
    assert light.level == 1 and light.history == [1, 2, 1]


def test_restore_turns_off_when_original_unknown():
    class AutoLight(PreviewLight):
        def get(self):
            return None                 # like Lenovo "Auto": readable, not settable
    light = AutoLight()
    light.remember()
    light.set(2)
    light.restore()
    assert light.level == 0 and not light.restores_exactly


def test_restore_survives_a_failing_driver():
    class Broken(PreviewLight):
        def set(self, level):
            raise OSError("driver hiccup")
    Broken().restore()                  # must not raise


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_energydrv_status_decoding_handles_both_value_sets():
    from groovekeys.lights.lenovo_win import decode_status
    assert [decode_status(v) for v in (0x1, 0x3, 0x5)] == [0, 1, 2]
    assert [decode_status(v) for v in (0x10001, 0x10003, 0x10005)] == [0, 1, 2]
    assert decode_status(0x10007) == "auto"
    assert decode_status(0x9) is None
