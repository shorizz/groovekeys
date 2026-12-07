"""Measure how late your Bluetooth earbuds play sound, and fix the light's timing.

    python -m groovekeys.calibrate

Hold one earbud against the laptop's microphone. It plays a few clicks into the
earbuds and compares, for each click, when groovekeys "heard" it go out (the same
loopback recording the app uses) with when the microphone actually heard it from
the earbud. That difference is the earbuds' real delay; the light's Bluetooth
timing (settings `bt_offset_ms`) is set from it. No guessing by eye.

Why: with no Bluetooth wait the user saw the light come LATE on their earbuds,
so the right timing can't be assumed; it has to be measured.
"""
import argparse
import os
import queue
import tempfile
import time
import wave

import numpy as np

CLICKS = 10
GAP = 0.6                 # seconds between clicks
RATE = 48000
MIC_LAG = 0.01            # rough capture delay of the microphone itself, taken off the result
MIN_MATCHES = 5
MAX_SPREAD = 0.02         # measured delays must agree within this (s)


def click_wav(path, rate=RATE):
    """1 s of near-silence (wakes the earbuds), then short 2.5 kHz clicks."""
    n = int((1.0 + CLICKS * GAP + 1.0) * rate)
    x = np.zeros(n, np.float32)
    t = np.arange(int(0.03 * rate)) / rate
    click = (0.8 * np.sin(2 * np.pi * 2500 * t) * np.hanning(len(t))).astype(np.float32)
    for k in range(CLICKS):
        i = int((1.0 + k * GAP) * rate)
        x[i:i + len(click)] += click
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def timeline(chunks):
    """[(t_last_sample, samples, rate)] -> (sample times, samples)."""
    times, data = [], []
    for t_end, x, rate in chunks:
        n = len(x)
        times.append(t_end - (n - 1 - np.arange(n)) / rate)
        data.append(x)
    return np.concatenate(times), np.concatenate(data)


def onsets(t, x, rate, min_gap=0.3):
    """Times where a click starts: the 2-3 kHz band jumps well above its background."""
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / rate)
    spec[(f < 1800) | (f > 3200)] = 0
    y = np.abs(np.fft.irfft(spec, len(x)))
    win = max(1, int(0.002 * rate))
    env = np.convolve(y, np.ones(win) / win, mode="same")
    noise = np.median(env) + 1e-9
    peak = np.percentile(env, 99.9)
    if peak < 8 * noise:
        return np.zeros(0)                      # nothing click-like heard
    thr = noise + 0.25 * (peak - noise)
    above = np.flatnonzero(env > thr)
    out, last = [], -1e9
    for i in above:
        if t[i] - last > min_gap:
            out.append(t[i])
            last = t[i]
    return np.array(out)


def measure(capture_cls, mic_open, play):
    """Returns (delay in s, matched clicks, spread) or raises RuntimeError with a reason."""
    out_q, mic_q = queue.Queue(), queue.Queue()
    cap = capture_cls(lambda s, t: out_q.put((t, s.copy(), cap.device.samplerate)))
    cap.start()
    mic = mic_open(lambda s, t, rate: mic_q.put((t, s.copy(), rate)))
    try:
        time.sleep(0.5)
        play()
        time.sleep(1.0 + CLICKS * GAP + 1.5)
    finally:
        mic.close()
        cap.stop()
    out = [out_q.get() for _ in range(out_q.qsize())]
    heard = [mic_q.get() for _ in range(mic_q.qsize())]
    if not out:
        raise RuntimeError("groovekeys didn't hear the clicks go out. Is the sound playing on your earbuds?")
    if not heard:
        raise RuntimeError("The microphone recorded nothing. Allow microphone access for desktop apps in Windows Settings.")
    t_out, x_out = timeline(out)
    t_mic, x_mic = timeline(heard)
    sent = onsets(t_out, x_out, out[0][2])
    got = onsets(t_mic, x_mic, heard[0][2])
    if len(sent) < MIN_MATCHES:
        raise RuntimeError("Too few clicks went out; try again.")
    if len(got) == 0:
        raise RuntimeError("The microphone didn't hear the clicks. Hold the earbud right against the microphone.")
    delays = []
    for s in sent:
        later = got[(got > s - 0.2) & (got < s + 0.5)]
        if len(later):
            delays.append(later[0] - s)
    delays = np.array(delays)
    if len(delays) < MIN_MATCHES:
        raise RuntimeError(f"The microphone only caught {len(delays)} of {len(sent)} clicks. "
                           "Hold the earbud right against the microphone, in a quiet room.")
    d = float(np.median(delays))
    spread = float(np.median(np.abs(delays - d)))
    if spread > MAX_SPREAD:
        raise RuntimeError("The measurements didn't agree (noisy room?). Try again somewhere quieter.")
    return d - MIC_LAG, len(delays), spread


def windows_mic(callback):
    """Default microphone (WASAPI), calling callback(samples, t, rate) per chunk."""
    import pyaudiowpatch as pyaudio
    pa = pyaudio.PyAudio()
    info = pa.get_device_info_by_index(pa.get_host_api_info_by_type(pyaudio.paWASAPI)["defaultInputDevice"])
    rate, ch = int(info["defaultSampleRate"]), max(1, int(info["maxInputChannels"]))

    def cb(in_data, frames, time_info, status):
        x = np.frombuffer(in_data, dtype=np.float32).reshape(-1, ch).mean(axis=1)
        callback(x, time.perf_counter(), rate)
        return (None, pyaudio.paContinue)

    stream = pa.open(format=pyaudio.paFloat32, channels=ch, rate=rate, input=True,
                     input_device_index=info["index"], frames_per_buffer=256, stream_callback=cb)

    class Mic:
        def close(self):
            stream.stop_stream()
            stream.close()
            pa.terminate()
    return Mic()


def bt_offset_for(delay):
    """The light's Bluetooth timing (ms) for a measured earbud delay (s): the app already
    assumes a ~30 ms output delay (audio.base.WIRED_LATENCY), so add only the rest."""
    from .audio.base import WIRED_LATENCY
    return int(round((delay - WIRED_LATENCY) * 1000))


def main(argv=None):
    import winsound
    from .controller import load_settings, save_settings
    from .audio import open_capture
    from .audio.windows import WindowsCapture

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="measure and show, don't save")
    args = ap.parse_args(argv)

    probe = open_capture(lambda *_: None)
    probe.start()
    dev = probe.device
    probe.stop()
    if not dev.bluetooth:
        print(f"Your sound is going to '{dev.name}', which isn't Bluetooth.")
        print("Connect your earbuds, make sure sound plays on them, and run this again.")
        return
    print(f"Earbuds: {dev.name}")
    print("Hold ONE earbud right against your laptop's microphone, in a quiet room.")
    input("Press Enter when ready (you'll hear ~7 seconds of clicks)...")

    path = os.path.join(tempfile.gettempdir(), "groovekeys_calibrate.wav")
    click_wav(path)
    try:
        delay, n, spread = measure(WindowsCapture, windows_mic,
                                   lambda: winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC))
    except RuntimeError as e:
        print(f"\nCouldn't measure: {e}")
        return
    finally:
        winsound.PlaySound(None, 0)

    ms = bt_offset_for(delay)
    print(f"\nMeasured on {n} clicks: your earbuds play sound {delay * 1000:.0f} ms after groovekeys hears it "
          f"(consistent to +-{spread * 1000:.0f} ms).")
    if args.dry_run:
        print(f"(dry run: would set the Bluetooth timing to {ms:+d} ms)")
        return
    settings = load_settings()
    settings["bt_offset_ms"] = ms
    save_settings(settings)
    print("Saved. groovekeys uses it whenever Bluetooth headphones are connected "
          "(the running copy picks it up within a few seconds).")


if __name__ == "__main__":
    main()
