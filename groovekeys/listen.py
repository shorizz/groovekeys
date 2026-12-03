"""Capture -> analysis -> delayed light levels (the audio half of the engine).
Run it to see what the keyboard would do without touching it.

    uv run python -m groovekeys.listen
"""
import queue
import threading
import time

import numpy as np

from .analysis import Analyzer, HOP
from .audio import Rechunker, open_capture
from .timing import Scheduler, output_delay

# Only the kick drum (40-150 Hz, also deep 808 bass) moves the keyboard: a full
# flash, so it pulses UP from Low to High. "steps" mode = fixed flash per hit.
# Tried and dropped after the user's test videos:
# - vocals, melody, hi-hats, bass notes: constant flicker, busy
# - snare as a blink DOWN to Off (SNARE_BLINKS below): the snare range (300-600 Hz)
#   also catches singing, so blinks came at random times (video 3, "Pal Pal": kick
#   flashes steady, blinks irregular) and the up/down mix looked like flicker.
DEFAULT_SETTINGS = {"mode": "steps", "triggers": {"kick"}}
# A per-hit kick filter (experiments/kick.py) was tried and dropped: on the user's busy drum recording it cut the
# flashes from 1.4/s to 0.6/s, but on normal songs it threw away most real kicks
# (Pal Pal 1.7/s -> 0.27/s). Single-instant checks can't tell a main kick from an
# in-between deep hit; following the beat (rhythm.py) is the next thing to try.
# Kept as an option. The snare range also hears kick overtones, so it aims for
# 4 hits/s instead of 2, or its self-tuning turns strict and stops catching snares.
SNARE_BLINKS = {"mode": "steps", "triggers": {"kick", "low"}, "soft": {"low"}, "targets": {"low": 4.0}}

FOLLOW_EVERY = 1.0     # seconds between checks for a new default output device
SILENCE_GAP = 0.05     # no audio for this long = feed silence (WASAPI sends nothing when quiet)


class Listener:
    """Capture -> analysis -> delayed levels. Everything audio-side runs on one
    worker thread, so device switches never race with the analyzer."""

    def __init__(self, settings=None):
        self.settings = settings if settings is not None else dict(DEFAULT_SETTINGS)
        self.chunks = queue.Queue(maxsize=4000)
        self.capture = open_capture(self._on_chunk)
        self.scheduler = Scheduler()
        self.running = False
        self.device_changes = 0
        self.error = None
        self.offset = 0.0          # user's sync nudge in seconds: + = light later, - = earlier
        # optional listeners, all called from the worker thread:
        self.on_audio = None       # f(samples, t, rate): every chunk of captured audio
        self.on_kick = None        # f(t): the analyzer's kick range fired
        self.on_device = None      # f(device): a (new) output device is being followed

    def _on_chunk(self, samples, t):
        try:
            self.chunks.put_nowait((samples, t))
        except queue.Full:
            pass                                     # analysis fell behind: drop rather than lag

    def _setup_device(self):
        dev = self.capture.device
        self.analyzer = Analyzer(self.settings, dev.samplerate)
        self.rechunker = Rechunker(HOP)
        # the light can't come before we've heard the sound, so the delay stops at 0
        self.scheduler.set_delay(max(0.0, output_delay(dev.latency, dev.bluetooth) + self.offset))
        if self.on_device:
            self.on_device(dev)

    def start(self):
        self.capture.start()
        self._setup_device()
        self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.running = False
        self.capture.stop()

    def _run(self):
        next_follow = time.perf_counter() + FOLLOW_EVERY
        while self.running:
            try:
                samples, t = self.chunks.get(timeout=SILENCE_GAP)
            except queue.Empty:
                t = time.perf_counter()
                samples = np.zeros(int(SILENCE_GAP * self.analyzer.samplerate), dtype=np.float32)
            kick_band = self.analyzer.bands[0][2]
            for hop in self.rechunker.push(samples):
                self.scheduler.push(t, self.analyzer.feed(hop))
                if self.on_kick and kick_band.since == 0:
                    self.on_kick(t)
            if self.on_audio:
                self.on_audio(samples, t, self.analyzer.samplerate)
            if t >= next_follow:
                next_follow = t + FOLLOW_EVERY
                try:
                    if self.capture.follow():
                        while not self.chunks.empty():
                            self.chunks.get_nowait()   # leftovers from the old device
                        self._setup_device()
                        self.device_changes += 1
                except Exception as e:                 # e.g. device vanished mid-switch: retry next time
                    self.error = str(e) or e.__class__.__name__


def main():
    from .cli import main as cli_main
    cli_main(["--preview"])


if __name__ == "__main__":
    main()
