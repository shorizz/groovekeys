"""Turns predicted beats into flashes, in one of three patterns (user's choice):

  every   every beat: High, then MID, then rest (the staircase the user picked)
  half    every other beat (beats 1 and 3 of each bar): the pulse the user tapped
          on their drum recording
  accent  every beat, but beat 1 of each bar gets a longer High and MID tail,
          and the others a short one, so the bar can be felt

Auto energy (energy.py) picks a style per beat for "every":
  calm     every other beat, a soft flash (MID only, never High)
  normal   the staircase above
  intense  a longer High and MID tail on every beat

Levels are floats like the step mapper's: whole numbers are real steps, MID is
e.g. 1.8 (faked by lights/output.py). Without a MID level there's no tail.
"""
from collections import deque

PATTERNS = ("every", "half", "accent")
FLASH = {                     # (High seconds, MID tail seconds) for (beat 1, other beats)
    "every": ((0.10, 0.10), (0.10, 0.10)),
    "half": ((0.10, 0.10), (0.10, 0.10)),
    "accent": ((0.15, 0.15), (0.07, 0.05)),
}
CALM_FLASH = 0.15             # seconds of MID for a calm beat (High for 0.06 s without MID)
INTENSE_FLASH = (0.15, 0.12)  # (High, MID tail) for an intense beat


class BeatFlasher:
    def __init__(self, pattern, top, rest, mid=None):
        if pattern not in PATTERNS:
            raise ValueError(f"pattern must be one of {PATTERNS}")
        self.pattern = pattern
        self.top, self.rest, self.mid = top, rest, mid
        self.events = deque()                      # (time, level), in time order
        self.late = 0.0

    def add_beat(self, at, position, style="normal"):
        """A beat shows at time `at`; `position` is its place in the bar (0 = beat 1);
        style: calm / normal / intense (auto energy, used by "every")."""
        if self.pattern != "every":
            style = "normal"
        if (self.pattern == "half" or style == "calm") and position % 2:
            return
        first, other = FLASH[self.pattern]
        high, tail = first if position == 0 else other
        if style == "intense":
            high, tail = INTENSE_FLASH
        if self.mid is None:
            tail = 0.0
        while self.events and self.events[-1][0] >= at:   # a new beat replaces what's left of the last
            self.events.pop()
        if style == "calm":
            soft = self.mid if self.mid is not None else self.top
            self.events.append((at, soft))
            self.events.append((at + (CALM_FLASH if self.mid is not None else 0.06), self.rest))
            return
        self.events.append((at, self.top))
        if tail > 0:
            self.events.append((at + high, self.mid))
        self.events.append((at + high + tail, self.rest))

    def due(self, now):
        """Levels whose time has come, oldest first (the last one is what to show).
        self.late = how late the newest of them is being shown (seconds)."""
        out = []
        while self.events and self.events[0][0] <= now:
            at, level = self.events.popleft()
            self.late = now - at
            out.append(level)
        return out

    def clear(self):
        self.events.clear()

    @property
    def busy(self):
        return bool(self.events)
