import argparse

import pytest

from groovekeys.record import seconds


@pytest.mark.parametrize("text", ["30", "30s", "30sec", "30 seconds", "0:30", " 30.0 "])
def test_seconds_accepts_common_spellings(text):
    assert seconds(text) == 30.0


@pytest.mark.parametrize("text", ["abc", "0", "-5"])
def test_seconds_rejects_nonsense_with_a_clear_message(text):
    with pytest.raises(argparse.ArgumentTypeError):
        seconds(text)
