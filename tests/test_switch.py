"""Ctrl+Alt+G switches groovekeys off and on; and it leaves the light alone while it isn't
sure there's a beat (films, talking)."""
from groovekeys.engine import UNSURE_HOLD, Engine
from groovekeys.lights import PreviewLight
from groovekeys.typingwatch import HOTKEY_POLL, HotkeyWatch


class Held:
    def __init__(self):
        self.down = False

    def __call__(self):
        return self.down


def test_hotkey_counts_each_press_once():
    keys = Held()
    w = HotkeyWatch(held=keys)
    assert not w.pressed_now(1.0)
    keys.down = True
    assert w.pressed_now(1.1)
    assert not w.pressed_now(1.2)                   # still held: not a new press
    keys.down = False
    assert not w.pressed_now(1.3)
    keys.down = True
    assert w.pressed_now(1.4)


def test_no_detector_means_never_pressed():
    w = HotkeyWatch(held=lambda: (_ for _ in ()).throw(OSError()))
    assert not w.pressed_now(1.0) and not w.pressed_now(2.0)


def music_engine(user_level=2, enabled=True):
    light = PreviewLight()
    light.set(user_level); light.remember()
    keys = Held()
    e = Engine(light, idle_after=5.0, hotkey=HotkeyWatch(held=keys), enabled=enabled)
    return e, light, keys


def test_shortcut_switches_off_and_on_with_blinks(monkeypatch):
    monkeypatch.setattr("groovekeys.engine.time.sleep", lambda s: None)
    e, light, keys = music_engine()
    saved = []
    e.on_switch = saved.append
    e.listener.last_sound = 10.0
    assert e._update_idle(10.0) is False                       # music: flashing
    keys.down = True
    light.history.clear()
    assert e._update_idle(10.1) is True and e.idle_reason == "switched off"
    assert saved == [False] and light.level == 2               # the user's own light again
    assert light.history.count(0) == 2                         # two blinks: off
    assert e.listener.paused                                   # nothing analysed while off
    keys.down = False
    e.listener.last_sound = 20.0
    assert e._update_idle(20.0) is True                        # music, but switched off
    keys.down = True
    light.history.clear()
    assert e._update_idle(20.0 + HOTKEY_POLL) is False         # on again: takes the light
    assert saved == [False, True] and light.history == [1, 2, 1]    # takes over (Low), one blink


def test_starts_switched_off_when_saved_so():
    e, light, keys = music_engine(enabled=False)
    e.listener.last_sound = 10.0
    light.history.clear()
    assert e._update_idle(10.0) is True and e.idle_reason == "switched off"
    assert light.history == []                                 # never touched


def test_no_blink_when_the_light_is_off(monkeypatch):
    monkeypatch.setattr("groovekeys.engine.time.sleep", lambda s: None)
    e, light, keys = music_engine(user_level=0)
    light.history.clear()
    keys.down = True
    e.listener.last_sound = -100
    e._update_idle(1.0)
    assert not e.enabled and light.history == []


class FakeLive:
    ready = False
    enabled = True
    plan = None


def test_sound_without_a_sure_beat_leaves_the_light_alone():
    light = PreviewLight()
    light.set(2); light.remember(); light.history.clear()
    e = Engine(light, idle_after=5.0, beats="every")
    e.live = FakeLive()
    e.listener.last_sound = 10.0
    assert e._update_idle(10.0) is True and e.idle_reason == "unsure"   # a film: not touched
    assert light.history == [] and not e.listener.paused and e.live.enabled
    e.live.ready = True
    assert e._update_idle(10.5) is False and light.level == 1           # a beat: take over
    e.live.ready = False
    assert e._update_idle(11.0) is False                                # lost it: wait a moment
    assert e._update_idle(11.0 + UNSURE_HOLD) is True and e.idle_reason == "unsure"
    assert light.level == 2                                             # handed back
