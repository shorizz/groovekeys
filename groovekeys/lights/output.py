"""Shows a light level, including fake in-between levels.

Whole numbers are the keyboard's real steps. A fraction between two steps (e.g.
1.8 between Low=1 and High=2) is faked by flipping between them fast, 200 times
a second ("dithering"), with the fraction as the share of time on the upper step.

Tests on the IdeaPad Slim 5 (experiments/dither.py, pickmid.py, staircase.py):
- 200 switches/s ran exactly on time, ~0.45 ms per switch, no wrong readbacks.
- Most mixes flickered or looked like Low (the backlight's own fade-in drags short
  High bursts down). 80% High looked steady, "almost High", and as a short flash
  next to a real High flash it was clearly different. So MID = rest + 0.8.
- Staircase after a kick (High -> Mid ~0.1 s -> Low) was the user's favourite.
"""
PERIOD = 0.01          # one Low->High->Low cycle: 100 cycles/s = 200 switches/s


class LightOutput:
    def __init__(self, light):
        self.light = light
        self.target = None
        self.shown = None
        self.errors = 0

    @property
    def dithering(self):
        return self.target is not None and self.target != int(self.target)

    def set(self, level, now):
        """Show this level from now on (a float like 1.8 is dithered)."""
        self.target = level
        self._apply(now)

    def tick(self, now):
        """Call often (every ~0.5 ms while dithering) to keep the flipping going."""
        if self.dithering:
            self._apply(now)

    def _apply(self, now):
        level = self.target
        base = int(level)
        if level == base:
            want = base
        else:
            phase = (now % PERIOD) / PERIOD
            want = base + 1 if phase < level - base else base
        if want != self.shown:
            try:
                self.light.set(want)
                self.shown = want
            except Exception:
                self.errors += 1          # a driver hiccup shouldn't stop the music
