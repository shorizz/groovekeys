"""What `python -m groovekeys --status` says."""
import pytest

from groovekeys.main import describe


@pytest.mark.parametrize("state,text", [
    ({"running": True, "idle": True}, "waiting for music"),
    ({"running": True, "following": True, "bpm": 117.4}, "following the beat at 117.4 BPM"),
    ({"running": True, "following": False}, "listening for the beat"),
    ({"running": False}, "starting up"),
    ({"error": "Couldn't start listening: no device"}, "having trouble"),
])
def test_status_headline(state, text):
    assert text in describe(state)


def test_status_details():
    s = describe({"running": True, "idle": False, "following": True, "bpm": 120, "device": "Headphones (Nord Buds)",
                  "bluetooth": True, "light": "Lenovo keyboard backlight (EnergyDrv)", "model": "unavailable: x"})
    assert "Headphones (Nord Buds) (Bluetooth)" in s and "Lenovo keyboard backlight" in s and "kick drums" in s


def test_status_when_light_is_off():
    assert "light is off" in describe({"running": True, "idle": True, "idle_reason": "off"})
