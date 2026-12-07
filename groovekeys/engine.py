"""Ears -> Brain -> Hands: listens to what's playing, finds the beats, and flips
the keyboard light at the moment each beat comes out of the speakers.

Two ways to find the beats:
- kick flashes (always on): the analyzer's kick range, flashed as hits arrive.
- beat following (optional, `beats="every" | "half" | "accent"`): Beat This!
  finds the song's pulse every few seconds and predicts the next beats
  (livebeat.py); while it's sure, flashes come from the predicted beats and the
  kick flashes are ignored. At the start of a song, or when it isn't sure, the
  kick flashes take over again.
"""
import math
import os
import sys
import threading
import time

from .beatflash import BeatFlasher
from .lights.output import LightOutput
from .listen import Listener
from .stepper import StepMapper
from .timing import predicted_delay

TYPING_HOLD = 2.0         # after the last keypress, wait this long before flashing again
USER_CHECK = 0.1          # how often to look for Fn+Space changes
IDLE_SLEEP = 0.05         # the light thread's nap while the light is the user's
LOOKAHEAD = 0.2           # schedule predicted beats this far ahead of their flash
# The beat model would take every core for 1-2.5 s every few seconds; then the
# light thread has to wait its turn and flashes come late (user: "a lot of
# delays"). So the model gets a few cores and the light thread a high priority.
# On the IdeaPad Slim 5 (6 cores): 1 thread 6.6 s per analysis, 2 -> 3.2 s,
# 3 -> 2.2 s, 4 -> 1.8 s, all 6 -> 2.5 s (slower: everything fights for the CPU).
MODEL_THREADS = max(2, min(3, (os.cpu_count() or 4) // 2))


class Engine:
    def __init__(self, light, settings=None, beats=None, log=None, model=None, idle_after=None,
                 typing=None):
        """beats: None (kick flashes only) or a beatflash pattern. model: a loaded
        BeatThis to reuse; if given, the pattern can also be switched while running.
        idle_after: seconds of quiet after which the light is handed back to the user
        (their own level, Fn+Space works); groovekeys takes it again when music plays.
        None = always drive the light (developer tool).
        typing: a typingwatch.TypingWatch; while you type the light is handed back too
        (needs idle_after)."""
        self.light = light
        self.idle_after = idle_after
        self.typing = typing
        self.idle = idle_after is not None      # start idle: don't touch the light before music plays
        self.idle_reason = "quiet" if self.idle else None   # quiet | typing
        self._timer = False                     # holding Windows' 1 ms timer
        self._user_mode = None                  # the light's setting while it's the user's
        self._next_mode_read = 0.0
        self.model = model
        self.output = LightOutput(light)
        self.listener = Listener(settings)
        self.listener.paused = self.idle
        self.mapper = StepMapper(light.levels)
        self.level = 0.0          # latest 0..1 level from the analyzer
        self.flashes = 0          # times the light hit its top step
        self.running = False
        self._thread = None
        self.beats_mode = beats   # None or one of beatflash.PATTERNS
        self.live = None          # LiveBeats, when following the beat
        self.flasher = None
        self.following = False
        self._scheduled_until = -math.inf
        self._beat_delay = 0.0
        self.bt_offset = 0.0      # extra timing for Bluetooth headphones (s), from the sync test
        self.log_path = log       # "flight recorder": every line is written at once, so closing
        self._log_file = None     # the window (instead of Ctrl+C) can't lose it
        self._log_lock = threading.Lock()
        self._t0 = time.perf_counter()
        if log:
            os.makedirs(os.path.dirname(os.path.abspath(log)), exist_ok=True)
            self._log_file = open(log, "w", encoding="utf-8", buffering=1)

    def _log(self, kind, text):
        if self._log_file:
            with self._log_lock:
                self._log_file.write(f"{time.perf_counter() - self._t0:8.3f}  {kind:9s} {text}\n")
                self._log_file.flush()

    @property
    def device(self):
        return self.listener.capture.device

    @property
    def device_changes(self):
        return self.listener.device_changes

    @property
    def light_errors(self):
        return self.output.errors

    @property
    def beat_period(self):
        plan = self.live.plan if self.live and self.beats_mode else None
        return plan[1] if plan else None

    # ---------------------------------------------------------------- settings (live)
    def set_pattern(self, pattern):
        """None = kick flashes only, else a beatflash pattern. Needs the model for beats."""
        if pattern is not None and self.live is None:
            raise RuntimeError("beat following isn't available (model not loaded)")
        self.beats_mode = pattern
        if self.flasher is not None and pattern is not None:
            self.flasher.pattern = pattern
        if self.live is not None:
            self.live.enabled = pattern is not None

    def _device_offset(self, dev):
        """User's nudge, plus their Bluetooth timing (from the sync test) on Bluetooth."""
        return self.listener.offset + (self.bt_offset if dev is not None and dev.bluetooth else 0.0)

    def set_offset(self, ms):
        """Sync nudge in milliseconds: + = light later, - = earlier."""
        self.listener.offset = ms / 1000.0
        self._apply_offsets()

    def set_bt_offset(self, ms):
        """Timing for Bluetooth headphones only (ms, - = light earlier); see synctest.py."""
        self.bt_offset = ms / 1000.0
        self._apply_offsets()

    def _apply_offsets(self):
        dev = self.device
        if dev is not None:
            from .timing import output_delay
            off = self._device_offset(dev)
            self.listener.scheduler.delay = max(0.0, output_delay(dev.latency, dev.bluetooth) + off)
            self._beat_delay = predicted_delay(dev.latency, dev.bluetooth) + off

    def set_calm(self, seconds):
        """Shortest time between kick flashes."""
        self.mapper.min_gap = max(0.1, float(seconds))

    def snapshot(self):
        """What's going on, for the terminal screen."""
        dev = self.device
        shown = self.output.target if self.output.target is not None else self.mapper.step
        return {
            "running": self.running,
            "device": dev.name if dev else None,
            "bluetooth": bool(dev and dev.bluetooth),
            "level": round(self.level, 3),
            "shown": shown, "top": self.light.levels, "rest": self.mapper.rest,
            "pattern": self.beats_mode,
            "following": bool(self.following and self.beats_mode),
            "bpm": round(60 / self.beat_period, 1) if self.beat_period else None,
            "flashes": self.flashes,
            "errors": self.light_errors,
            "idle": self.idle,
            "idle_reason": self.idle_reason,
            "energy": self.listener.energy.style,
        }

    # ---------------------------------------------------------------- control
    def start(self):
        if self.model is None and self.beats_mode:
            from .beatthis import BeatThis       # loads the model (~1 s); raises if files are missing
            self.model = BeatThis(threads=MODEL_THREADS)
        if self.model is not None:
            from .livebeat import LiveBeats
            model = self.model
            self.flasher = BeatFlasher(self.beats_mode or "every", top=self.light.levels,
                                       rest=self.mapper.rest, mid=self.mapper.mid)

            def analysis(window_end, ms, n_beats, plan, why):
                tempo = f"{60 / plan[1]:.1f} BPM, {plan[2]}/bar" if plan else "-"
                self._log("analysis", f"{ms:.0f} ms, {n_beats} beats in window, plan: {tempo} ({why})")

            def new_device(dev):
                if self.live is None:
                    self.live = LiveBeats(dev.samplerate, model)
                    self.live.on_analysis = analysis
                    self.live.enabled = self.beats_mode is not None
                else:
                    self.live.reset(dev.samplerate)
                self._beat_delay = predicted_delay(dev.latency, dev.bluetooth) + self._device_offset(dev)
                self._log("device", f"{dev.name} bluetooth={dev.bluetooth} rate={dev.samplerate} "
                                    f"beat delay {self._beat_delay * 1000:.0f} ms, model threads {MODEL_THREADS}")

            self.listener.on_device = new_device
            self.listener.on_audio = lambda samples, t, rate: self.live.feed(samples, t, rate)
            self.listener.on_kick = lambda t: self.live.nudge(t)
        self.listener.start()
        if self.live is not None:
            self.live.start()
        self._set_timer(not self.idle)
        if not self.idle:
            self.output.set(self.mapper.rest, time.perf_counter())   # resting light: Low on Lenovo
        self.running = True
        self._thread = threading.Thread(target=self._show_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.running = False
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
        if self.live is not None:
            self.live.stop()
        self._set_timer(False)
        self.listener.stop()
        self.light.restore()
        if self._log_file:
            with self._log_lock:
                self._log_file.close()
                self._log_file = None

    # ---------------------------------------------------------------- idle
    @property
    def healthy(self):
        """Still working: the light thread is alive (used by the background copy's watchdog)."""
        return self.running and self._thread is not None and self._thread.is_alive()

    def _light_is_off(self, now):
        """Has the user switched the keyboard light off? Then groovekeys stays away."""
        if not self.idle:
            return self.light.original == 0            # (Fn+Space while flashing is adopted)
        if now >= self._next_mode_read:
            self._next_mode_read = now + USER_CHECK
            try:
                self._user_mode = self.light.mode()
            except Exception:
                self._user_mode = None
        return self._user_mode == 0

    def _check_user_change(self):
        """Is the light still what groovekeys last set? If not, the user changed it
        (Fn+Space, e.g. to Auto): remember that, so it's what they get back."""
        shown = self.output.shown
        if shown is None:
            return False
        try:
            mode = self.light.mode()
        except Exception:
            return False
        if mode is None or mode == shown:
            return False
        self.light.adopt(mode)
        self._log("user", f"keyboard set to {mode} by the user: that's what goes back")
        return True

    def _set_timer(self, on):
        """Windows' 1 ms timer makes MID flipping smooth, but keeps the processor from
        resting (heat, fan). So it's only held while groovekeys drives the light."""
        if on == self._timer or sys.platform != "win32":
            return
        import ctypes
        (ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod)(1)
        self._timer = on

    def _update_idle(self, now):
        """Hand the light back after idle_after s of quiet or while you type; take it
        again when music plays (and you've stopped typing). Returns idle."""
        if self.idle_after is None:
            return False
        reason = None
        if now - self.listener.last_sound > self.idle_after:
            reason = "quiet"
        elif self._light_is_off(now):
            reason = "off"                             # the user switched it off: leave it off
        elif self.typing is not None and self.typing.typed_within(TYPING_HOLD, now):
            reason = "typing"
        self.listener.paused = reason == "quiet"       # typing: keep following the music underneath
        if self.live is not None:                      # light off: no beat model running (CPU, fan)
            self.live.enabled = self.beats_mode is not None and reason != "off"
        if reason and not self.idle:
            self._check_user_change()                  # never write over a change they just made
            self.idle = True
            if self.flasher is not None:
                self.flasher.clear()
            self.output.target = self.output.shown = None
            self.light.give_back()                     # the user's own setting, Auto too
            self._next_mode_read = 0.0
            self._set_timer(False)
            self._log("idle", f"{reason}: light handed back")
        elif not reason and self.idle:
            self.idle = False
            self._set_timer(True)
            self.light.remember()                      # their level right now, to give back later
            self.mapper.reset()
            self.output.shown = None
            self.output.set(self.mapper.rest, now)
            self._scheduled_until = -math.inf
            self._log("idle", "music: taking the light")
        self.idle_reason = reason
        return self.idle

    # ---------------------------------------------------------------- show loop
    def _show_loop(self):
        """Applies each light change when its sound comes out, and keeps any
        in-between (MID) level flipping."""
        if sys.platform == "win32":
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.SetThreadPriority(k32.GetCurrentThread(), 2)      # THREAD_PRIORITY_HIGHEST
        top = self.light.levels
        last_wake = time.perf_counter()
        next_user_check = 0.0
        while self.running:
            now = time.perf_counter()
            if now - last_wake > 0.02:
                self._log("stall", f"light thread waited {(now - last_wake) * 1000:.0f} ms")
            last_wake = now
            kick_steps = []
            for level in self.listener.scheduler.due(now):
                self.level = level
                step = self.mapper.update(level, now)
                if step is not None:
                    kick_steps.append(step)
            if self._update_idle(now):                 # no music: the light is the user's
                self.following = False
                time.sleep(IDLE_SLEEP)
                last_wake = time.perf_counter()            # (a nap isn't a stall)
                continue
            following = (self.beats_mode is not None and self.live is not None
                         and self.live.ready)            # paused or re-syncing: no beat flashes
            if following != self.following and self.live is not None:
                why = "paused" if self.live.muted else ("re-syncing" if self.live.resync else self.live.why)
                self._log("mode", "following the beat" if following else f"kick flashes ({why})")
            if following:
                self._follow(now)
                shown = self.flasher.due(now)
                source = "beat"
            else:
                if self.following:                     # just lost the beat: back to kick flashes
                    self.flasher.clear()
                    kick_steps.append(self.mapper.step)
                self._scheduled_until = -math.inf
                shown = kick_steps
                source = "kick"
            self.following = following
            for step in shown:
                self.output.set(step, now)
                if step == top:
                    self.flashes += 1
                    late = f", {self.flasher.late * 1000:.0f} ms late" if source == "beat" else ""
                    self._log("flash", f"{source}{late}")
            if now >= next_user_check and not self.output.dithering:
                next_user_check = now + USER_CHECK
                self._check_user_change()
            self.output.tick(now)
            time.sleep(0.0005 if self.output.dithering else 0.002)

    def _follow(self, now):
        """Schedule the predicted beats that flash within the next LOOKAHEAD seconds."""
        delay = self._beat_delay
        after = max(self._scheduled_until, now - delay)          # never schedule beats already past
        for t, position in self.live.upcoming(after, now - delay + LOOKAHEAD):
            self.flasher.add_beat(t + delay, position, self.listener.energy.style)
            self._scheduled_until = t
