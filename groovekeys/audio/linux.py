"""Linux: record what's playing from the PipeWire/PulseAudio monitor of the
default output (soundcard library). Untested on real hardware so far.
"""
import threading
import time

import soundcard as sc

from ..analysis import HOP
from .base import Capture, Device

RATE = 48000


class LinuxCapture(Capture):
    def __init__(self, on_chunk):
        super().__init__(on_chunk)
        self._stop = threading.Event()
        self._thread = None

    def default_id(self):
        try:
            return str(sc.default_speaker().id)
        except Exception:
            return None

    def start(self):
        speaker = sc.default_speaker()
        mic = sc.get_microphone(id=str(speaker.id), include_loopback=True)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(mic,), daemon=True)
        self._thread.start()
        sid = str(speaker.id)
        self.device = Device(id=sid, name=speaker.name, bluetooth="bluez" in sid.lower(), samplerate=RATE)

    def _run(self, mic):
        with mic.recorder(samplerate=RATE, blocksize=HOP) as rec:
            while not self._stop.is_set():
                data = rec.record(numframes=HOP)
                self.on_chunk(data.mean(axis=1).astype("float32"), time.perf_counter())

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
