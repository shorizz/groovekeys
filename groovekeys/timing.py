"""Makes each flash land when its sound comes out of the speakers.

We read the audio a little before you hear it, so each light change waits for the
output latency, minus the keyboard light's own lag. Based on the idea in
QWERTYgroove's engine.py.

Bluetooth: there's no extra wait for Bluetooth headphones (user's call). They
play sound ~0.1-0.2 s late, so the light may come slightly before the beat in
the earbuds. To bring the wait back, set BLUETOOTH_LATENCY to ~0.17.
"""
from collections import deque

# Time the light needs to look "on" after we set it. Video test 2 on the IdeaPad
# Slim 5: off->high takes ~45 ms on camera vs ~24 ms for high->off, so the
# backlight fades in a little by itself.
KEYBOARD_LAG = 0.04
# Capture chunks (~5 ms) + beat detection (~6 ms measured on synthetic kicks).
PIPELINE_LAG = 0.01
MAX_DELAY = 0.6            # never wait longer than this
BLUETOOTH_LATENCY = 0.0    # extra wait assumed for Bluetooth; 0 = none (was 0.17)


def output_delay(reported_latency, bluetooth=False):
    """How long to hold a light change after the audio was captured, so the light
    looks on when the sound comes out. 0 means 'as fast as possible'."""
    latency = max(reported_latency, BLUETOOTH_LATENCY) if bluetooth else reported_latency
    return min(MAX_DELAY, max(0.0, latency - KEYBOARD_LAG - PIPELINE_LAG))


def predicted_delay(reported_latency, bluetooth=False):
    """Like output_delay, for PREDICTED beats: there's no detection lag to make up
    for, and since the beat is known ahead, the light may even switch slightly
    before the capture moment (negative) to cover its own fade-in."""
    latency = max(reported_latency, BLUETOOTH_LATENCY) if bluetooth else reported_latency
    return min(MAX_DELAY, latency - KEYBOARD_LAG)


class Scheduler:
    """Holds light levels until their moment comes. One thread pushes, another calls
    due(); deque append/popleft are thread-safe for that in CPython."""

    def __init__(self, delay=0.0):
        self.delay = delay
        self._queue = deque()

    def push(self, heard_at, value):
        self._queue.append((heard_at + self.delay, value))

    def due(self, now):
        """All values whose time has come, oldest first."""
        out = []
        while self._queue and self._queue[0][0] <= now:
            out.append(self._queue.popleft()[1])
        return out

    def set_delay(self, delay):
        """New output device: change the delay and drop what was queued for the old one."""
        self.delay = delay
        self._queue.clear()

    def clear(self):
        self._queue.clear()

    def __len__(self):
        return len(self._queue)
