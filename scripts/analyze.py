"""Local analysis of short CFR reference films. Outputs hypotheses and unmodified review frames."""

import itertools
from argparse import ArgumentParser

from common import frame, fresh, need, read, read_audio, save, table, video, write_image

# Load optional per-project libraries via common.py before importing the media stack.
# isort: split
import cv2 as cv
import numpy as np

cv.setNumThreads(4)


def rhythm(file):
    from scipy import signal

    sr = 22050
    audio = np.frombuffer(read_audio(file, sr), dtype="<f4")
    need(audio.size > 1024, "Audio too short")
    freq, t, s = signal.stft(audio, sr, nperseg=1024, noverlap=914, nfft=2048)
    mag = np.abs(s)
    spec = np.log1p(mag * 190)
    flux = np.maximum(0, spec[:, 2:] - spec[:, :-2]).mean(0)

    def peaks(v, offset, gap, prom):
        if v.max() <= 1e-8:
            return []
        ids = signal.find_peaks(v, distance=gap, prominence=prom * v.max())[0]
        return [
            {"sec": round(float(t[i + offset]), 4), "strength": round(float(v[i] / v.max()), 3)}
            for i in ids
        ]

    r = {"duration": len(audio) / sr, "onsets": peaks(flux, 1, 32, 0.08)}
    for key, lo, hi in [("bass", 38, 150), ("high", 2800, 9000)]:
        v = np.linalg.norm(mag[(freq > lo) & (freq < hi)], axis=0)
        r[key] = peaks(signal.savgol_filter(v, 21, 2) if v.size > 21 else v, 0, 47, 0.16)
    return r


def motion(group):
    acc = np.eye(3)
    diffs = []
    moving = []
    good = 0
    for u, v in itertools.pairwise(group):
        pts = cv.goodFeaturesToTrack(u, 500, 0.006, 4)
        mat = None
        if pts is not None and len(pts) > 5:
            after, ok, err = cv.calcOpticalFlowPyrLK(u, v, pts, None, winSize=(19, 19), maxLevel=3)
            if after is not None:
                keep = ((ok > 0) & (err < 28)).ravel()
                if keep.sum() >= 5:
                    mat, mask = cv.estimateAffinePartial2D(
                        pts[keep], after[keep], ransacReprojThreshold=1.5
                    )
                    if mat is not None and mask.sum() < 5:
                        mat = None
        if mat is None:
            mat = np.eye(3)[:2]
        else:
            good += 1
        acc = np.vstack([mat, [0, 0, 1]]) @ acc
        moved = cv.warpAffine(
            u, mat, (u.shape[1], u.shape[0]), flags=cv.INTER_CUBIC, borderMode=cv.BORDER_REPLICATE
        )
        residual = cv.absdiff(v, moved)[10:-10, 14:-14]
        moving.append(float((residual > 16).mean() * 100))
        diffs.append(float(residual.mean()))
    return {
        "zoom": round(float(np.linalg.norm(acc[:2, 0])), 4),
        "valid_pairs": good,
        "residual": round(float(np.mean(diffs or [0.0])), 2),
        "moving_pct": round(float(np.mean(moving or [0.0])), 2),
    }


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("folder")
    p.add_argument("--threshold", type=float, default=22)
    p.add_argument("--cuts", help="JSON array including 0 and total frame count")
    p.add_argument("--music")
    p.add_argument("--mute", action="store_true")
    p.add_argument("--audio-only", action="store_true")
    args = p.parse_args()
    dest = fresh(args.folder, True)
    if args.audio_only:
        save(dest / "rhythm.json", rhythm(args.input))
        return
    cap, (w, h, n, fps) = video(args.input)
    size = (round(512 * w / max(w, h)), round(512 * h / max(w, h)))
    prev = None
    diff = []
    times = []
    cuts = [0]
    for k in range(n):
        sm = cv.resize(frame(cap), (384, 216), interpolation=cv.INTER_AREA)
        times.append(float(cap.get(cv.CAP_PROP_POS_MSEC)))
        val = float(cv.absdiff(sm, prev).mean()) if k else 0.0
        if val > args.threshold:
            cuts.append(k)
        diff.append(round(val, 3))
        prev = sm
    cap.release()
    cuts.append(n)
    if args.cuts:
        cuts = read(args.cuts)
    need(
        cuts[0] == 0
        and cuts[-1] == n
        and all(type(i) is int for i in cuts)
        and all(b > a for a, b in itertools.pairwise(cuts)),
        "Invalid cuts",
    )
    warnings = []
    if times[-1] <= 0 or abs(np.array(times) - np.arange(n) * 1000 / fps).max() > 500 / fps:
        warnings.append("Check frame timestamps or convert VFR to CFR before making an EDL.")
    save(dest / "cuts.json", cuts)
    save(
        dest / "probe.json",
        {
            "size": [w, h],
            "fps": fps,
            "frames": n,
            "seconds": n / fps,
            "frame_diff": diff,
            "warnings": warnings,
        },
    )
    beats = []
    if not args.mute:
        data = rhythm(args.music or args.input)
        save(dest / "rhythm.json", data)
        beats = data["onsets"]
    cap, _ = video(args.input)
    rows = []
    samples = fresh(dest / "frames", True)
    for j, (a, b) in enumerate(itertools.pairwise(cuts), 1):
        group = []
        for k in range(a, b):
            im = frame(cap)
            if k in {a, (a + b) // 2, b - 1}:
                write_image(
                    samples / f"{j:02d}_{k:06d}.jpg",
                    cv.resize(im, (640, round(h * 640 / w)), interpolation=cv.INTER_AREA),
                )
            group.append(
                cv.resize(cv.cvtColor(im, cv.COLOR_BGR2GRAY), size, interpolation=cv.INTER_AREA)
            )
        nearest = min(beats, key=lambda x: abs(x["sec"] - a / fps)) if beats else None
        rows.append(
            dict(
                id=j,
                start=a,
                end=b,
                seconds=round((b - a) / fps, 4),
                cut_score=diff[a],
                attack_minus_cut_ms=round(1000 * (nearest["sec"] - a / fps), 1) if nearest else "",
                **motion(group),
            )
        )
    cap.release()
    table(dest / "review.csv", rows)
    print(n, "frames;", len(rows), "candidate shots;", len(beats), "audio attacks.", *warnings)


if __name__ == "__main__":
    main()
