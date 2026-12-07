"""The earbud delay measurement, with fake recordings where the answer is known."""
import threading
import time

import numpy as np
import pytest

from groovekeys import calibrate as cal


def fake_streams(delay, noise=0.002, heard=True):
    """A loopback capture and a microphone that 'hear' the clicks `delay` s apart."""
    rate = 48000
    t0 = time.perf_counter() + 0.6
    clicks = [t0 + 1.0 + k * cal.GAP for k in range(cal.CLICKS)]
    t = np.arange(int(0.03 * rate)) / rate
    click = 0.8 * np.sin(2 * np.pi * 2500 * t) * np.hanning(len(t))

    def stream(callback, shift, amp):
        def run():
            rng = np.random.default_rng(1)
            start = t0
            n = int((1.0 + cal.CLICKS * cal.GAP + 1.0) * rate)
            x = noise * rng.standard_normal(n)
            for c in clicks:
                i = int((c + shift - start) * rate)
                if 0 <= i < n - len(click):
                    x[i:i + len(click)] += amp * click
            for j in range(0, n, 480):                      # 10 ms chunks, timestamped like the app
                callback(x[j:j + 480].astype(np.float32), start + (j + 479) / rate)
        th = threading.Thread(target=run, daemon=True)
        th.start()
        return th

    class Capture:
        def __init__(self, on_chunk):
            self.on_chunk = on_chunk
            self.device = type("D", (), {"samplerate": rate})()

        def start(self):
            self.th = stream(lambda x, t: self.on_chunk(x, t), 0.0, 1.0)

        def stop(self):
            self.th.join()

    def mic(callback):
        th = stream(lambda x, t: callback(x, t, rate), delay, 0.3 if heard else 0.0)

        class M:
            def close(self):
                th.join()
        return M()

    return Capture, mic


@pytest.mark.parametrize("delay", [0.15, 0.04])
def test_measures_a_known_delay(delay, monkeypatch):
    monkeypatch.setattr(cal.time, "sleep", lambda s: None)
    capture, mic = fake_streams(delay)
    d, n, spread = cal.measure(capture, mic, lambda: None)
    assert d + cal.MIC_LAG == pytest.approx(delay, abs=0.003)
    assert n >= cal.MIN_MATCHES


def test_explains_when_the_mic_hears_nothing(monkeypatch):
    monkeypatch.setattr(cal.time, "sleep", lambda s: None)
    capture, mic = fake_streams(0.15, heard=False)
    with pytest.raises(RuntimeError, match="microphone"):
        cal.measure(capture, mic, lambda: None)


def test_offset_from_delay():
    # the app already assumes ~30 ms of output delay: only the rest is added
    assert cal.bt_offset_for(0.15) == 120
    assert cal.bt_offset_for(-0.05) == -80
