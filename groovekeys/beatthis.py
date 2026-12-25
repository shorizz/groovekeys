"""Beat This! (CPJKU, JKU Linz, ISMIR 2024) via onnxruntime: finds beats and
downbeats in audio. MIT license, code and weights:
  Copyright (c) 2024 Institute of Computational Perception, JKU Linz, Austria.
ONNX export of the official checkpoint final0 by OpenMIRLab
(huggingface.co/openmirlab/beat-this-onnx, MIT), which takes any number of frames, so a
short window is fast (10 s of audio ~0.5 s on the IdeaPad, 30 s ~2 s). The mel filterbank
comes from musetric's export (huggingface.co/musetric/beat-this-onnx). Files in
models/beat_this/ (git-ignored; ~83 MB).

Preprocessing follows beat_this/preprocessing.py exactly: mono 22050 Hz, STFT
n_fft 1024 / hop 441 (50 frames/s), periodic Hann, centered with reflect padding,
magnitude / sqrt(n_fft), 128 mel bands (the shipped filterbank), log1p(1000 x).
Long audio is split into windows of 1500 frames (30 s) with 6-frame borders and
stitched keeping the earlier chunk, like the reference code.
Postprocessing is the reference "minimal" one: logit peaks > 0 within +-3 frames.
"""
import os
from pathlib import Path

import numpy as np


MODEL_FILE = "beat_this_final0.onnx"


def find_model_dir():
    """Where the model files are: $GROOVEKEYS_MODELS, else models/beat_this next to the
    source code (a git checkout), else the installer's place under %LOCALAPPDATA%."""
    env = os.environ.get("GROOVEKEYS_MODELS")
    if env:
        return Path(env) / "beat_this"
    repo = Path(__file__).resolve().parent.parent / "models" / "beat_this"
    if (repo / MODEL_FILE).exists():
        return repo
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "groovekeys" / "models" / "beat_this"


MODEL_DIR = find_model_dir()
SR = 22050
N_FFT = 1024
HOP = 441
FPS = SR / HOP              # 50
CHUNK = 1500
BORDER = 6


def resample(x, rate):
    """Resample mono float audio to 22050 Hz: windowed-sinc low-pass, then interpolate."""
    if rate == SR:
        return x.astype(np.float32)
    cutoff = 0.95 * min(SR, rate) / 2
    taps = 255
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * cutoff / rate * n) * np.blackman(taps)
    h /= h.sum()
    y = np.convolve(x, h, mode="same")
    t_out = np.arange(int(len(x) * SR / rate)) / SR
    return np.interp(t_out, np.arange(len(x)) / rate, y).astype(np.float32)


class BeatThis:
    def __init__(self, model_dir=MODEL_DIR, threads=None):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.log_severity_level = 3          # errors only: the export has harmless unused-weight warnings
        if threads:
            opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(Path(model_dir) / MODEL_FILE), opts,
                                            providers=["CPUExecutionProvider"])
        self.fb = np.fromfile(Path(model_dir) / "mel-filterbank.bin", dtype=np.float32).reshape(513, 128)
        self.window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)

    def spectrogram(self, audio22k):
        """(frames, 128) log-mel spectrogram, 50 frames/s."""
        x = np.pad(audio22k, (N_FFT // 2, N_FFT // 2), mode="reflect")
        n = 1 + (len(x) - N_FFT) // HOP
        idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n)[:, None]
        mag = np.abs(np.fft.rfft(x[idx] * self.window, axis=1)) / np.sqrt(N_FFT)
        return np.log1p(1000.0 * (mag.astype(np.float32) @ self.fb)).astype(np.float32)

    def run(self, spect):
        """Beat and downbeat logits for a (frames, 128) spectrogram, in one go."""
        b, d = self.session.run(["beat", "downbeat"], {"spect": np.asarray(spect, np.float32)[None]})
        return b[0], d[0]

    def logits(self, spect):
        """Beat and downbeat logits per frame, for a spectrogram of any length."""
        n = len(spect)
        beat = np.full(n, -1000.0, np.float32)
        down = np.full(n, -1000.0, np.float32)
        filled = np.zeros(n, bool)
        starts = list(range(-BORDER, n - BORDER, CHUNK - 2 * BORDER))
        if n > CHUNK - BORDER and starts[-1] > n - (CHUNK - BORDER):
            starts[-1] = n - (CHUNK - BORDER)                   # avoid a short last chunk
        for s in starts:
            window = np.zeros((CHUNK, 128), np.float32)
            lo, hi = max(0, s), min(n, s + CHUNK)
            window[lo - s:hi - s] = spect[lo:hi]
            b, d = self.session.run(["beat", "downbeat"], {"spect": window[None]})
            keep_lo, keep_hi = max(0, s + BORDER), min(n, s + CHUNK - BORDER)
            sel = np.arange(keep_lo, keep_hi)
            new = sel[~filled[sel]]                              # keep_first
            beat[new] = b[0, new - s]
            down[new] = d[0, new - s]
            filled[new] = True
        return beat, down

    @staticmethod
    def peaks(logit):
        """Reference 'minimal' postprocessing: maxima within +-3 frames with logit > 0."""
        n = len(logit)
        padded = np.pad(logit, 3, constant_values=-np.inf)
        pooled = np.max(np.stack([padded[i:i + n] for i in range(7)]), axis=0)
        frames = np.flatnonzero((logit == pooled) & (logit > 0))
        out = []
        for f in frames:                                         # merge adjacent peaks
            if out and f - out[-1][-1] <= 1:
                out[-1].append(f)
            else:
                out.append([f])
        return np.array([np.mean(g) for g in out]) / FPS

    def beats(self, audio, rate):
        """(beat times, downbeat times) in seconds for mono audio at `rate`."""
        spect = self.spectrogram(resample(audio, rate))
        b, d = self.logits(spect)
        beats, downs = self.peaks(b), self.peaks(d)
        if len(beats) and len(downs):                            # snap downbeats onto beats
            downs = np.unique([beats[np.argmin(np.abs(beats - t))] for t in downs])
        return beats, downs
