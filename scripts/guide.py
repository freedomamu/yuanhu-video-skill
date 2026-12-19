"""Optional original temp music for a short assembly. Not a replacement for supplied music."""

import argparse

from common import fresh, need, plan

# Load optional per-project libraries via common.py before importing the media stack.
# isort: split
import numpy as np
from scipy import signal
from scipy.io.wavfile import write


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan")
    ap.add_argument("out")
    ap.add_argument("--seed", type=int, default=8246)
    args = ap.parse_args()
    c = plan(args.plan)
    sr = 48000
    duration = c["frames"] / c["fps"]
    n = round(sr * duration)
    need(0.5 <= duration <= 120, "For a longer cut, use a dedicated score session")
    dest = fresh(args.out)
    need(dest.suffix.lower() == ".wav", "Output must be WAV")
    bus = np.zeros((n, 2), dtype=np.float32)
    rng = np.random.default_rng(args.seed)
    pi = np.pi
    sec = lambda t: np.arange(round(t * sr)) / sr
    hz = lambda p: 440 * 2 ** ((p - 69) / 12)

    def mix(start, sig, vol, pan=0.0):
        a = round(sr * start)
        b = min(n, a + len(sig))
        if b > a:
            bus[a:b] += vol * sig[: b - a, None] * np.sqrt([1 - pan, 1 + pan])

    def air(t):
        y = signal.sosfilt(
            signal.butter(2, [1600, 9400], fs=sr, btype="band", output="sos"), rng.normal(size=t.size)
        )
        return y / (np.std(y) + 1e-6)

    def pluck(start, note, vol, tail, pan, glass=False):
        t = sec(tail)
        f = hz(note)
        sig = np.zeros_like(t)
        for k, g in zip(
            ([1.0, 2.0, 2.76, 4.1, 5.39] if glass else [1.0, 2.001, 3.01, 4.022, 5.046]),
            [1, 0.42, 0.24, 0.12, 0.08],
        ):
            sig += g * np.sin(2 * pi * f * k * t) * np.exp(-t * (3 + k) / tail)
        mix(start, sig * (1 - np.exp(-t * 620)) + 0.08 * air(t) * np.exp(-t * 90), vol, pan)

    def hit(start, vol):
        t = sec(0.6)
        pitch = 62 * t + 1.6 * (1 - np.exp(-t * 56))
        mix(
            start,
            (np.sin(2 * pi * pitch) + 0.03 * air(t)) * (1 - np.exp(-t * 600)) * np.exp(-t * 11),
            vol,
        )

    def pad(start, stop, chord):
        t = sec(stop - start)
        env = np.minimum(1, t / 0.32) * np.minimum(1, (stop - start - t) / 0.45)
        for j, p in enumerate(chord):
            for side in [-1, 1]:
                sig = np.sin(2 * pi * hz(p) * (1 + side * 0.0016) * t + rng.uniform(0, 2 * pi))
                mix(start, sig * env, 0.014, side * 0.55)

    end = c["shots"][-1]
    resolve = end["start"] / c["fps"] if end.get("tv") else duration * 0.82
    chords = [[47, 54, 61, 66], [43, 50, 57, 62], [45, 52, 59, 62], [42, 49, 57, 61], [38, 45, 54, 64]]
    times = np.r_[np.linspace(0, resolve, 5), duration]
    for a, b, ch in zip(times, times[1:], chords):
        if b > a:
            pad(a, min(b + 0.36, duration), ch)
    melody = [74, 69, 76, 78, 76, 71, 69, 74, 81, 76, 78, 74, 71, 69, 66, 76]
    last = -0.2
    for j, s in enumerate(c["shots"]):
        start = s["start"] / c["fps"]
        progress = start / duration
        if start - last < 0.09:
            continue
        last = start
        if s.get("tv"):
            hit(start, 0.28)
            for k, note in enumerate([74, 81, 78]):
                pluck(start + k * 0.62, note, 0.115, 2.0, 0.15 * (-1) ** k, True)
            continue
        pluck(
            start,
            melody[j % len(melody)],
            0.15 if j % 4 == 0 else 0.11,
            1.45 - progress,
            0.2 * (-1) ** j,
        )
        if j % 4 == 0 or 0.35 < progress < 0.8:
            hit(start, 0.16 if j % 4 else 0.25)
        if "fx" in s:
            t = sec(min(0.4, (s["end"] - s["start"]) / c["fps"]))
            mix(start, air(t) * np.sin(np.linspace(0, pi, len(t))) ** 2, 0.012, 0.24 * (-1) ** j)
    t = sec(1.4)
    ir = air(t) * np.exp(-t * 4.3)
    ir[:1200] = 0
    ir /= np.linalg.norm(ir)
    for ch in [0, 1]:
        bus[:, ch] += 0.095 * signal.fftconvolve(bus[:, ch], ir)[:n]
    bus = np.tanh(bus * 1.48)
    bus *= 0.90 / (np.max(abs(bus)) + 1e-9)
    bus[-round(0.33 * sr) :] *= np.linspace(1, 0, round(0.33 * sr))[:, None] ** 1.3
    write(str(dest), sr, (bus * 32767).round().astype(np.int16))
    print("TEMP guide:", dest, n, "samples/channel")


if __name__ == "__main__":
    main()
