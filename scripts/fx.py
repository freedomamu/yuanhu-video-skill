"""Key live particle footage from user-supplied material into a full-length black screen pass."""

import argparse

from common import encoder, frame, fresh, need, read, video, write_image

# Load optional per-project libraries via common.py before importing the media stack.
# isort: split
import cv2 as cv
import numpy as np

cv.setNumThreads(4)


def isolate(im, kind, X, Y):
    b, g, r = cv.split(im)
    gray = cv.cvtColor(im, cv.COLOR_BGR2GRAY).astype(np.float32)
    color = im.astype(np.float32)
    mask = None
    unit = lambda u: np.clip(u, 0.0, 1.0)
    upper = lambda h, k, t: unit((h + k * X * X - Y) / t)
    hi = lambda radius: gray - cv.GaussianBlur(gray, (0, 0), radius)
    if kind == "drops":
        mask = upper(0.50, 0.47, 0.045) * unit((gray - 28) / 45)
    elif kind == "mist":
        mask = unit((hi(4) - 13) / 38) * upper(0.555, 0.45, 0.055) * unit((Y - 0.26) / 0.05)
    elif kind == "rain":
        mask = (
            unit((hi(9) - 8) / 39)
            * upper(0.485, 0.42, 0.048)
            * unit((np.abs(X) - 0.064) / 0.017)
            * unit((color[:, :, 0] - 30) / 50)
        )
        color[:] = np.maximum(gray[:, :, None] * 1.2 - 45, 0)
    elif kind == "dust":
        mask = upper(0.496, 0.32, 0.039)
        color = np.maximum(color - np.float32([32, 18, 12]), 0) * 1.55
    elif kind == "chips":
        mask = upper(0.49, 0.22, 0.055) * (unit((hi(6) - 2) / 29) + 0.14 * unit((gray - 45) / 92))
        color = np.maximum(0, color - np.float32([3, 10, 52])) * 1.29
    elif kind == "embers":
        key = (r > 71) & (g > 29) & (b < g) & (color[:, :, 1] > 0.28 * color[:, :, 2])
        _, labels, st, _ = cv.connectedComponentsWithStats(key.astype(np.uint8))
        area = st[:, cv.CC_STAT_AREA] * (1920 * 1080 / im.shape[0] / im.shape[1])
        good = (area < 1050) & (area > 3)
        good[0] = False
        mask = cv.GaussianBlur(good[labels].astype(np.float32), (0, 0), 1.1) * unit((0.27 - Y) / 0.083)
        mask *= unit((0.24 - cv.GaussianBlur((r > 40).astype(np.float32), (0, 0), 14)) / 0.15)
    elif kind == "gold":
        color = np.maximum(0, color - 11)
        mask = unit((0.903 - Y) / 0.135)
    elif kind == "streaks":
        bg = np.percentile(color[:, ::6, :], 6, axis=1).astype(np.float32)
        color = np.maximum(color - bg[:, None, :] * 0.94 - 3, 0) * 1.3
    elif kind == "points":
        color = np.maximum(0, color - np.float32([49, 23, 6])) * 1.12
        mask = unit((gray - 23) / 42)
    elif kind == "arc":
        color = np.maximum(0, color - 10) * 1.1
    elif kind == "screen":
        pass
    else:
        raise ValueError(f"Unknown key {kind}")
    if mask is not None:
        color *= mask[:, :, None]
    return np.ascontiguousarray(np.uint8(np.clip(color, 0, 255)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config")
    p.add_argument("source")
    p.add_argument("output")
    p.add_argument("--review")
    a = p.parse_args()
    c = read(a.config)
    cap, (w, h, n, fps) = video(a.source)
    need(
        [w, h] == c["size"] and n == c["frames"] and abs(c["fps"] - fps) < 0.001,
        "Recheck the source layout, timebase and FX windows",
    )
    marks = {}
    picks = {}
    for item in c["windows"]:
        start, end = item["start"], item["end"]
        need(0 <= start < end <= n, "Bad FX window")
        for k in range(start, end):
            need(k not in marks, "Overlapping effects: prepare separate passes")
            marks[k] = item["key"]
        picks[(start + end) // 2] = item["key"]
    target = fresh(a.output)
    review = fresh(a.review, True) if a.review else None
    proc = encoder(w, h, fps, target)
    Y, X = np.ogrid[:h, :w]
    Y = Y.astype(np.float32) / h
    X = X.astype(np.float32) / w - 0.5
    blank = np.zeros((h, w, 3), dtype=np.uint8)
    try:
        for k in range(n):
            if k not in marks:
                need(cap.grab(), "Missing source frame")
                f = blank
            else:
                f = isolate(frame(cap), marks[k], X, Y)
                if review and k in picks:
                    write_image(review / f"{k:05d}_{marks[k]}.jpg", f)
            proc.stdin.write(f.data)
    finally:
        cap.release()
        proc.stdin.close()
        status = proc.wait()
    need(status == 0, "FX export failed")
    print(n, "frames;", len(marks), "active frames;", len(picks), "windows:", target)


if __name__ == "__main__":
    main()
