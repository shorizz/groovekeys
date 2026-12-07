"""No music: the keyboard light goes back to the user; music: groovekeys takes it."""
from groovekeys.engine import Engine
from groovekeys.lights import PreviewLight


def engine_with(user_level):
    light = PreviewLight()
    light.set(user_level)
    light.remember()
    light.history.clear()
    e = Engine(light, idle_after=5.0)
    return e, light


def test_starts_idle_and_leaves_the_light_alone():
    e, light = engine_with(2)
    assert e.idle
    e.listener.last_sound = -100
    assert e._update_idle(0.0) is True
    assert light.history == []                     # nothing touched before any music


def test_music_takes_the_light_and_quiet_gives_it_back():
    e, light = engine_with(2)                      # user had the light on High
    e.listener.last_sound = 10.0
    assert e._update_idle(10.1) is False           # music: take over, rest on Low
    assert light.level == 1
    e.output.set(2, 11.0)                          # (a flash)
    assert e._update_idle(14.0) is False           # 4 s of quiet: still ours
    assert e._update_idle(15.2) is True            # 5 s: handed back
    assert light.level == 2                        # the user's own level again


def test_user_change_while_idle_is_respected():
    e, light = engine_with(1)
    e.listener.last_sound = 1.0
    e._update_idle(1.0)                            # music
    e._update_idle(10.0)                           # quiet: back to 1
    light.set(2)                                   # user presses Fn+Space while it's quiet
    e.listener.last_sound = 20.0
    e._update_idle(20.0)                           # music again: remembers their new level
    e._update_idle(30.0)                           # quiet
    assert light.level == 2


def test_developer_mode_never_idles():
    e = Engine(PreviewLight())                     # idle_after=None
    e.listener.last_sound = -100
    assert e._update_idle(1000.0) is False and not e.idle


def test_quiet_pauses_the_listener_and_music_wakes_it():
    e, light = engine_with(1)
    e.listener.last_sound = -100
    e._update_idle(0.0)
    assert e.listener.paused                       # silence isn't analysed while quiet
    e.listener.last_sound = 50.0
    e._update_idle(50.0)
    assert not e.listener.paused


def test_fast_timer_only_while_flashing(monkeypatch):
    e, light = engine_with(1)
    calls = []
    monkeypatch.setattr(e, "_set_timer", lambda on: calls.append(on))
    e.listener.last_sound = 1.0
    e._update_idle(1.0)                            # music: take it
    e._update_idle(10.0)                           # quiet: release it
    assert calls == [True, False]


def test_light_off_means_hands_off():
    e, light = engine_with(0)                      # user switched the light off
    e.listener.last_sound = 10.0
    assert e._update_idle(10.0) is True and e.idle_reason == "off"
    assert light.history == []                     # never popped up
    light.set(1)                                   # user turns it on (Fn+Space)
    light.history.clear()
    assert e._update_idle(10.5) is False           # now it joins in
    assert light.level == 1


def test_switching_off_while_flashing_stops_it():
    e, light = engine_with(2)
    e.listener.last_sound = 10.0
    e._update_idle(10.0)                           # flashing
    light.set(0)                                   # user: Fn+Space to Off
    assert e._check_user_change()
    assert e._update_idle(10.2) is True and e.idle_reason == "off"
    assert light.level == 0                        # and it stays off
    e.listener.last_sound = 20.0
    assert e._update_idle(20.0) is True
    assert light.level == 0
