"""Shared pieces for listening to whatever the computer is playing."""
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

# Rough time from "sound captured" to "sound comes out" on wired speakers or
# headphones (Windows shared-mode buffer plus hardware). Bluetooth is handled
# separately in timing.output_delay. An estimate; the app can offer a nudge later.
WIRED_LATENCY = 0.03


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    bluetooth: bool
    samplerate: int
    latency: float = WIRED_LATENCY


class Capture(ABC):
    """Records the system's playback (loopback) from the current default output.

    on_chunk(samples, captured_at) is called from a background thread with mono
    float32 samples and the time.perf_counter() moment they were captured.
    When nothing is playing, some systems (WASAPI) send no chunks at all."""

    def __init__(self, on_chunk):
        self.on_chunk = on_chunk
        self.device: Device | None = None

    @abstractmethod
    def start(self): ...

    @abstractmethod
    def stop(self): ...

    @abstractmethod
    def default_id(self):
        """Id of the system's current default output device, or None."""

    def follow(self):
        """If the default output changed (headphones, Bluetooth...), switch to it.
        Returns True when it switched."""
        if self.device is not None and self.default_id() == self.device.id:
            return False
        self.stop()
        self.start()
        return True


class Rechunker:
    """Cuts a stream of arbitrary-size chunks into fixed-size ones."""

    def __init__(self, size):
        self.size = size
        self._buf = np.zeros(0, dtype=np.float32)

    def push(self, samples):
        self._buf = np.concatenate((self._buf, np.asarray(samples, dtype=np.float32)))
        n = len(self._buf) // self.size
        out = [self._buf[i * self.size:(i + 1) * self.size] for i in range(n)]
        self._buf = self._buf[n * self.size:]
        return out
