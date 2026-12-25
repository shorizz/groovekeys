"""Settings and the background runner, without a keyboard or audio."""
import json

import pytest

from groovekeys import controller as ctl


@pytest.fixture(autouse=True)
def private_files(tmp_path, monkeypatch):
    monkeypatch.setattr(ctl, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(ctl, "LOG_FILE", tmp_path / "groovekeys.log")


def test_settings_are_cleaned():
    assert ctl.clean({"offset": 50, "pattern": "half", "autostart": False}) == {"bt_offset_ms": 0, "enabled": True}
    assert ctl.clean({"bt_offset_ms": -9999})["bt_offset_ms"] == -400
    assert ctl.clean({"bt_offset_ms": "nonsense"})["bt_offset_ms"] == 0


def test_settings_round_trip(tmp_path):
    ctl.save_settings({"bt_offset_ms": -80})
    assert ctl.load_settings() == {"bt_offset_ms": -80, "enabled": True}
    (tmp_path / "settings.json").write_text("not json")
    assert ctl.load_settings() == ctl.DEFAULTS


def test_state_when_not_running():
    s = ctl.Controller(preview=True).state()
    assert s["running"] is False and s["model"] == "loading" and s["preview"] is True
    json.dumps(s)                                          # must be sendable to --status


class FakeEngine:
    def __init__(self, healthy=True):
        self.healthy = healthy
        self.stopped = False
        self.bt = None

    def stop(self):
        self.stopped = True

    def set_bt_offset(self, ms):
        self.bt = ms


def test_check_restarts_an_engine_that_stopped_working():
    c = ctl.Controller(preview=True)
    c.model_status = "ready"
    broken = FakeEngine(healthy=False)
    c.engine = broken
    started = []
    c.start = lambda: started.append(True)
    c.check()
    assert broken.stopped and started == [True] and c.restarts == 1


def test_check_starts_when_not_running_and_waits_for_the_model():
    c = ctl.Controller(preview=True)
    started = []
    c.start = lambda: started.append(True)
    c.check()                                              # model still loading: wait
    assert started == []
    c.model_status = "unavailable: test"
    c.check()                                              # kick flashes still worth starting
    assert started == [True]


def test_check_picks_up_a_new_bluetooth_timing():
    c = ctl.Controller(preview=True)
    c.model_status = "ready"
    c.engine = FakeEngine()
    ctl.save_settings({"bt_offset_ms": -90})
    c.check()
    assert c.engine.bt == -90


def test_failures_are_logged_once(tmp_path):
    c = ctl.Controller(preview=True)
    c._fail("no sound device")
    c._fail("no sound device")
    assert (tmp_path / "groovekeys.log").read_text().count("no sound device") == 1


def test_bluetooth_timing_only_applies_to_bluetooth():
    from groovekeys.audio import Device
    from groovekeys.engine import Engine
    from groovekeys.lights import PreviewLight
    e = Engine(PreviewLight())
    e.bt_offset = -0.12
    assert e._device_offset(Device("x", "Earbuds", True, 48000)) == pytest.approx(-0.12)
    assert e._device_offset(Device("y", "Speakers", False, 48000)) == 0.0


def test_the_switch_is_remembered():
    c = ctl.Controller(preview=True)
    c._switched(False)
    assert ctl.load_settings()["enabled"] is False          # off stays off after a restart
    assert ctl.Controller(preview=True).settings["enabled"] is False
    c._switched(True)
    assert ctl.load_settings()["enabled"] is True
