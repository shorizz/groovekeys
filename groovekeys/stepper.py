"""Turns the analyzer's 0..1 light level into short pulses on the few steps a
keyboard backlight has.

The light rests on a middle step (Low on a Lenovo Off/Low/High keyboard) so the
keyboard is always usable, and moves on the beat:
  - big beats (kick: the analyzer gives them 0.8..1.0) pulse UP to the top step,
    then step down through MID (a fake in-between level, see lights/output.py)
    for TAIL seconds before resting: the "staircase" the user picked,
  - accents that only reach the resting step (snare, ~0.45) flash MID if the
    keyboard has it, else BLINK DOWN one step, so they look different from kicks,
  - faint stuff is ignored,
  - pulses start at most every MIN_GAP seconds, so busy songs don't flicker;
    a kick may cut a snare flash short, a snare flash never interrupts a kick.
Levels are floats: whole numbers are real steps, MID is e.g. 1.8.
The analyzer was made for a dimmable Mac backlight (jump, then fade). Following
that fade on a 3-step keyboard left it glowing on Low (first real test video),
so pulses ignore the fade and drop straight back to rest.
A rate limit keeps changes within what the hardware handles reliably.
"""
import math

TOP = 0.6          # peak needed for the top step
BOTTOM = 0.3       # peak needed for the lowest lit step
RISE = 0.05        # a jump this big in the level counts as a new hit
PULSE = 0.10       # seconds a pulse stays up
BLINK = 0.08       # seconds a blink stays down
TAIL = 0.10        # seconds of MID after a kick's High (staircase "B", user's pick)
MID_SHARE = 0.8    # MID = rest + this; only 80% looked steady in the pick-mid test
MIN_GAP = 0.35     # shortest time from one flash to the next (max ~2.9/s, keeps up with
                   # kicks up to ~170 BPM). Video test 3 ("Pal Pal"): 0.25 let stray
                   # double hits through (1.7/s, irregular); 0.35 gave 1.5/s, steadier.
MAX_RATE = 30.0    # changes per second when dimming
MAX_UP_RATE = 50.0 # brightening may go faster so a beat isn't late; the IdeaPad
                   # Slim 5 switched reliably at 50/s in Phase 0


def default_rest(max_level):
    """Resting step: Low on Off/Low/High keyboards, off on on/off keyboards
    (they'd have nothing left to flash), the middle on many-step ones."""
    return max_level // 2


def default_mid(max_level, rest):
    """The fake in-between level, only where it's been tested: Off/Low/High
    keyboards resting on Low (MID = 1.8). None elsewhere."""
    return rest + MID_SHARE if max_level == 2 and rest == 1 else None


class StepMapper:
    def __init__(self, max_level, rest=None, mid="auto", top=TOP, bottom=BOTTOM, pulse=PULSE,
                 blink=BLINK, tail=TAIL, min_gap=MIN_GAP, max_rate=MAX_RATE, max_up_rate=MAX_UP_RATE):
        if max_level < 1:
            raise ValueError("max_level must be at least 1")
        self.max_level = max_level
        self.rest = default_rest(max_level) if rest is None else rest
        if not 0 <= self.rest < max_level:
            raise ValueError("rest must be below max_level")
        self.mid = default_mid(max_level, self.rest) if mid == "auto" else mid
        self.tail = tail
        if max_level == 1:
            self.up = [top]                       # on/off keyboards: only real beats light up
        else:                                     # peak thresholds for steps 1..max, evenly spread
            self.up = [bottom + (top - bottom) * i / (max_level - 1) for i in range(max_level)]
        self.pulse = pulse
        self.blink = blink
        self.min_gap = min_gap
        self.min_interval = 1.0 / max_rate if max_rate else 0.0
        self.min_up_interval = min(self.min_interval, 1.0 / max_up_rate if max_up_rate else 0.0)
        self.reset()

    def reset(self):
        self.step = self.rest         # what the light shows
        self.want = self.rest         # what the current pulse asks for
        self.phase = "rest"           # rest | kick | tail | snare | blink
        self.prev = 0.0
        self.pulse_until = -math.inf
        self.last_flash = -math.inf   # last pulse up (kick)
        self.last_pulse = -math.inf   # last pulse of any kind
        self.last_change = -math.inf

    def step_for(self, peak):
        """The step a hit of this peak deserves (0 = too faint)."""
        s = 0
        for i, threshold in enumerate(self.up, start=1):
            if peak >= threshold:
                s = i
        return s

    def update(self, level, now):
        """Feed the latest level. Returns the new step if the light should change
        now, else None. A change blocked by the rate limit happens on a later call."""
        rising = level - self.prev > RISE
        self.prev = level
        if rising:
            s = self.step_for(level)
            if s > self.rest:                                   # beat (kick): pulse up
                if self.phase == "kick":
                    if s > self.want:                           # a bigger hit: upgrade
                        self.want = s
                        self.pulse_until = now + self.pulse
                elif self.phase in ("snare", "blink") or now - self.last_flash >= self.min_gap:
                    self.phase = "kick"
                    self.last_flash = self.last_pulse = now
                    self.want = s
                    self.pulse_until = now + self.pulse
            elif s and s == self.rest and self.rest > 0:         # accent (snare)
                if self.phase == "rest" and now - self.last_pulse >= self.min_gap:
                    self.last_pulse = now
                    if self.mid is not None:                    # flash MID
                        self.phase, self.want = "snare", self.mid
                        self.pulse_until = now + self.pulse
                    else:                                       # no MID: blink down
                        self.phase, self.want = "blink", self.rest - 1
                        self.pulse_until = now + self.blink
        if self.phase != "rest" and now >= self.pulse_until:
            if self.phase == "kick" and self.mid is not None and self.tail > 0 and self.want == self.max_level:
                self.phase, self.want = "tail", self.mid        # staircase: High -> MID -> rest
                self.pulse_until = now + self.tail
            else:
                self.phase, self.want = "rest", self.rest
        if self.want == self.step:
            return None
        gap = self.min_up_interval if self.want > self.step else self.min_interval
        if now - self.last_change < gap - 1e-9:          # tolerance for float timestamps
            return None
        self.step = self.want
        self.last_change = now
        return self.step
