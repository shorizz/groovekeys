"""Typing pauses the flashing; it comes back a moment after you stop."""
from groovekeys.engine import TYPING_HOLD, Engine
from groovekeys.lights import PreviewLight
from groovekeys.typingwatch import TypingWatch


class Keys:
    def __init__(self):
        self.down = False

    def __call__(self):
        return self.down


def test_watch_remembers_only_when():
    keys = Keys()
    w = TypingWatch(pressed=keys)
    assert not w.typed_within(2.0, now=1.0)
    keys.down = True
    assert w.typed_within(2.0, now=1.1)
    keys.down = False
    assert w.typed_within(2.0, now=2.5)
    assert not w.typed_within(2.0, now=3.2)


def test_no_detector_means_never_typing():
    assert not TypingWatch(pressed=lambda: (_ for _ in ()).throw(OSError())).typed_within(2.0, now=5.0)


def test_typing_hands_the_light_back_while_music_plays():
    light = PreviewLight()
    light.set(2); light.remember()
    keys = Keys()
    e = Engine(light, idle_after=5.0, typing=TypingWatch(pressed=keys))
    e.listener.last_sound = 10.0
    assert e._update_idle(10.0) is False and light.level == 1      # music: flashing (rest Low)
    keys.down = True
    e.listener.last_sound = 10.5
    assert e._update_idle(10.5) is True and e.idle_reason == "typing"
    assert light.level == 2                                        # their own setting while typing
    assert not e.listener.paused                                   # still following the music
    keys.down = False
    e.listener.last_sound = 11.0
    assert e._update_idle(11.0) is True                            # just stopped: wait a moment
    e.listener.last_sound = 10.5 + TYPING_HOLD + 0.1
    assert e._update_idle(10.5 + TYPING_HOLD + 0.1) is False       # back on the beat
    assert light.level == 1


def test_typing_without_music_is_just_quiet():
    keys = Keys(); keys.down = True
    e = Engine(PreviewLight(), idle_after=5.0, typing=TypingWatch(pressed=keys))
    e.listener.last_sound = -100
    assert e._update_idle(1.0) and e.idle_reason == "quiet" and e.listener.paused
