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
            return None                 # a setting the driver can't describe
    light = AutoLight()
    light.remember()
    light.set(2)
    light.restore()
    assert light.level == 0 and not light.restores_exactly


class FakeLenovo(PreviewLight):
    """Like the Lenovo driver: has an Auto mode that can be read and set."""
    def __init__(self):
        super().__init__()
        self.auto = False

    def mode(self):
        return "auto" if self.auto else self.get()

    def set(self, level):
        self.auto = False
        super().set(level)

    def set_mode(self, mode):
        if mode == "auto":
            self.auto = True
        else:
            super().set_mode(mode)


def test_auto_is_handed_back_and_restored_as_auto():
    light = FakeLenovo()
    light.auto = True
    light.remember()
    light.set(2)                        # flashing
    light.give_back()                   # quiet: back to Auto
    assert light.auto
    light.set(1)
    light.restore()
    assert light.auto and light.restores_exactly


def test_auto_survives_the_idle_cycle():
    from groovekeys.engine import Engine
    light = FakeLenovo()
    light.auto = True
    e = Engine(light, idle_after=5.0)
    e.listener.last_sound = 1.0
    e._update_idle(1.0)                 # music: groovekeys takes it (rests on Low)
    assert not light.auto and light.level == 1
    e._update_idle(10.0)                # quiet: Auto again
    assert light.auto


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


def test_fn_space_to_auto_while_flashing_is_what_goes_back():
    from groovekeys.engine import Engine
    light = FakeLenovo()
    light.set(2)                        # user had High
    e = Engine(light, idle_after=5.0)
    e.listener.last_sound = 1.0
    e._update_idle(1.0)                 # music: groovekeys takes it (remembers High)
    light.auto = True                   # user presses Fn+Space -> Auto while it flashes
    assert e._check_user_change()
    e._update_idle(10.0)                # quiet: hand back
    assert light.auto                   # Auto, not the old High


def test_hand_back_does_not_overwrite_a_change_made_that_instant():
    from groovekeys.engine import Engine
    from groovekeys.typingwatch import TypingWatch
    light = FakeLenovo()
    light.set(2)
    keys = [False]
    e = Engine(light, idle_after=5.0, typing=TypingWatch(pressed=lambda: keys[0]))
    e.listener.last_sound = 1.0
    e._update_idle(1.0)
    light.auto = True; keys[0] = True   # Fn+Space: firmware sets Auto, Space looks like typing
    e.listener.last_sound = 1.2
    assert e._update_idle(1.2) and e.idle_reason == "typing"
    assert light.auto                   # kept, not replaced by High
