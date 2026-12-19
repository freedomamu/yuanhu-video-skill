"""Fit the physical rim, render camera-locked footage, inspect exported cuts and package stills."""

import math
import re
import zipfile
from argparse import ArgumentParser
from pathlib import Path

from common import (
    digest,
    encoder,
    ff,
    frame,
    fresh,
    match_audio,
    need,
    plan,
    read,
    save,
    table,
    video,
    write_image,
)

# Load optional per-project libraries via common.py before importing the media stack.
# isort: split
import cv2 as cv
import numpy as np

cv.setNumThreads(4)


def inventory(folder, c):
    files = {}
    seen = set()
    for path in sorted(Path(folder).iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".jpg", ".jpeg", ".webp", ".png"):
            continue
        m = re.match(r"^(\d+)(?:[ _.-]|$)", path.name)
        need(m, f"Unnumbered image: {path.name}")
        i = int(m.group(1))
        need(i not in files, f"Duplicate shot {i}")
        key = digest(path)
        need(key not in seen, f"Repeated source: {path.name}")
        seen.add(key)
        files[i] = path
    want = set(range(1, len(c["shots"]) + 1))
    need(
        set(files) == want,
        f"Check numbered images. Missing {sorted(want - set(files))}, extra {sorted(set(files) - want)}",
    )
    return files


def picture(path, size):
    im = cv.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv.IMREAD_COLOR)
    need(im is not None, f"Unreadable image: {path}")
    h, w = im.shape[:2]
    need(abs((w / h) / (size[0] / size[1]) - 1) < 0.01, f"Check aspect ratio: {path.name}")
    return im


def measure(im, target):
    # Work in virtual 1080-line coordinates regardless of input resolution.
    g = cv.cvtColor(
        cv.resize(im, (960, 1080), interpolation=cv.INTER_LINEAR), cv.COLOR_BGR2GRAY
    ).astype(np.float32)
    g = cv.GaussianBlur(g, (7, 3), 0.78)
    grad = abs(np.roll(g, -2, axis=0) - np.roll(g, 2, axis=0))
    ridge = np.maximum(0, g - 0.5 * (np.roll(g, 6, axis=0) + np.roll(g, -6, axis=0)))
    mag = (
        np.minimum(ridge, 75) * 0.80
        + np.minimum(grad, 85) * 0.35
        + 0.09 * np.minimum(np.maximum(0, g - 115), 105)
    )
    mag = cv.resize(cv.GaussianBlur(mag, (15, 7), 1.4), (80, 1080), interpolation=cv.INTER_AREA)
    mag = np.minimum(mag, 84) ** 0.73
    x = np.linspace(-0.9875, 0.9875, 80)
    n = np.arange(80)
    heights = np.arange(round(target[2]) - 108, round(target[2]) + 106)
    rises = np.arange(max(2, round(target[0]) - 23), round(target[0]) + 47, 2)
    # Search for tilt as well as curvature: a pencil near one end can bias a horizontal-only fit.
    prior = (
        0.0016 * (heights[None, :] - target[2]) ** 2 / 12
        + 0.001 * (rises[:, None] - target[0]) ** 2 / 5
    )
    best = -float("inf")
    for tilt in (0.0, -8.0, 8.0, -16.0, 16.0):
        yy = heights[None, :, None] + np.rint(
            rises[:, None, None] * x[None, None, :] ** 2 + tilt * x
        ).astype(int)
        scores = mag[yy, n].mean(axis=2)
        a, h = np.unravel_index(np.argmax(scores - prior), scores.shape)
        quality = scores[a, h] - prior[a, h] - 0.001 * (tilt - target[1]) ** 2
        if quality > best:
            best, score = quality, float(scores[a, h])
            p = np.array([rises[a], tilt, heights[h]], float)
    # Robust local fit rejects specular hotspots, lamp edges and crossing objects.
    for radius in [12, 8, 6, 5, 5, 5]:
        y = np.polyval(p, x)
        idx = np.clip(
            np.arange(-radius, radius + 1)[None, :] + np.rint(y).astype(int)[:, None], 0, 1079
        )
        data = mag[idx, n[:, None]] * np.exp(-0.55 * ((idx - y[:, None]) / radius) ** 2)
        z = idx[n, data.argmax(axis=1)]
        weights = np.sqrt(data.max(axis=1) + 0.001) / (1 + ((z - y) / 6) ** 2)
        p = np.polyfit(x, z, 2, w=weights)
    return [round(float(v), 3) for v in p], round(score, 2)


def anchor(args, c):
    im = picture(Path(args.image), c["size"])
    p, score = measure(im, c["target"])
    positions = np.polyval(p, [-1, -0.5, 0, 0.5, 1])
    print(
        "target:",
        p,
        "; score:",
        score,
        "; heights from top (%):",
        np.round(positions / 10.8, 2).tolist(),
    )
    need(
        score >= 8 and p[0] > 0 and abs(p[1]) < 24,
        "Weak or implausible edge. Identify the physical boundary manually.",
    )


def fit(args, c):
    files = inventory(args.images, c)
    rows = []
    path = fresh(args.output)
    xs = np.linspace(-1, 1, 33)
    ideal = np.polyval(c["target"], xs)
    for s in c["shots"]:
        i = s["id"]
        file = files[i]
        im = picture(file, c["size"])
        p, score = measure(im, c["target"])
        if "manual_arc" in s:
            need(len(s["manual_arc"]) == 3, "manual_arc = [a,b,c] in 1080-line units")
            p = s["manual_arc"]
        shift = float(np.max(abs(np.polyval(p, xs) - ideal)))
        flags = []
        if (score < 8 or p[0] < 1 or abs(p[1]) > 24) and "manual_arc" not in s:
            flags.append("inspect-edge")
        if shift > 90:
            flags.append("large-reframe")
        rows.append(
            {
                "id": i,
                "file": file.name,
                "sha256": digest(file),
                "curve": p,
                "score": score,
                "max_shift": round(shift, 2),
                "flags": flags,
            }
        )
    save(path, {"plan_sha256": digest(args.plan), "rows": rows})
    print(
        len(rows),
        "measured. First curve:",
        rows[0]["curve"],
        "Inspect:",
        [s["id"] for s in rows if s["flags"]],
    )


def ease(t):
    return 0.5 - 0.5 * math.cos(math.pi * min(1.0, max(0.0, t)))


def light(pic, s, k):
    if not s.get("reveal"):
        return pic
    h, w = pic.shape[:2]
    v = pic.copy()
    for x1, y1, x2, y2, onset, duration in s["reveal"]:
        amount = ease((k - onset) / duration)
        if amount >= 1:
            continue
        l, r = round(w * x1), round(w * x2)
        a, b = round(h * y1), round(h * y2)
        roi = pic[a:b, l:r]
        g = cv.cvtColor(roi, cv.COLOR_BGR2GRAY).astype(np.float32)
        alpha = np.clip((g - 10) / 14.0, 0, 1)[:, :, None] * (1 - amount)
        v[a:b, l:r] = np.clip(
            0.5 + roi + alpha * (np.array([6, 6, 7], np.float32) - roi), 0, 255
        ).astype(np.uint8)
    return v


def camera(c):
    w, h = c["size"]
    x = np.linspace(-1, 1, w, dtype=np.float32)
    y = np.linspace(0, 1079, h, dtype=np.float32)[:, None]
    aim = np.polyval(c["target"], x).astype(np.float32)

    def move(im, s, curve, t):
        ih, iw = im.shape[:2]
        z0, z1 = s.get("zoom", [1.002, 1.028])
        z = z0 + (z1 - z0) * ease(t / s.get("ease_until", 1))
        u = x / z
        edge = np.polyval(curve, u).astype(np.float32)
        dd = edge - aim
        # Reposition just the video camera; the boundary itself comes from the model still.
        top = min(510.0 if s.get("tv") else 335.0, float(aim.min()) - 1)
        bottom = min(400.0 if s.get("tv") else 350.0, 1078 - float(aim.max()))
        blend = np.minimum(1.0, np.minimum(y / top, (1079 - y) / bottom))
        if not s.get("tv"):
            blend = blend * blend * (3 - 2 * blend)
        yy = ((y - aim) / z + aim + blend * dd) * ((ih - 1) / 1079)
        xx = np.broadcast_to((u + 1) * ((iw - 1) / 2), (h, w))
        return cv.remap(im, xx, yy, cv.INTER_CUBIC, borderMode=cv.BORDER_REPLICATE)

    return move


def screen(im, fx, cue, t):
    h, w = im.shape[:2]
    alpha, sx, sy, x, y = cue
    m = np.array([[sx, 0, (x - sx * 0.5) * w], [0, sy, (y - sy * 0.5) * h]], np.float32)
    b = cv.warpAffine(fx, m, (w, h), flags=cv.INTER_LINEAR, borderMode=cv.BORDER_CONSTANT)
    alpha *= 0.72 + 0.28 * math.sin(math.pi * t)
    return cv.add(im, cv.multiply(cv.bitwise_not(im), b, scale=alpha / 255.0))


def checked_video(path, c):
    cap, (w, h, n, fps) = video(path)
    need(
        [w, h] == c["size"] and n == c["frames"] and abs(fps - c["fps"]) < 0.001,
        f"Expected {c['size']}, {c['frames']} frames @ {c['fps']}, got {w},{h},{n},{fps}",
    )
    return cap


def render(args, c):
    files = inventory(args.images, c)
    fitdata = read(args.fit)
    rows = fitdata["rows"]
    need(
        fitdata["plan_sha256"] == digest(args.plan) and len(rows) == len(files),
        "Changed plan: measure again",
    )
    for i, r in enumerate(rows, 1):
        need(r["id"] == i and r["sha256"] == digest(files[i]), f"Changed still {i}: measure again")
        need(
            not r["flags"] or args.reviewed,
            f"Inspect shot {i}: {r['flags']}. Use a manual fit or --reviewed after visual confirmation.",
        )
        need(r["max_shift"] <= 130, "Extreme warp; replace source or revise target")
    w, h = c["size"]
    fps = c["fps"]
    n = c["frames"]
    out = fresh(args.output)
    if args.music:
        match_audio(args.music, n / fps, 0.5 / fps)
    cap = checked_video(args.fx, c) if args.fx else None
    move = camera(c)
    proc = encoder(w, h, fps, out, args.music, n)
    try:
        for s, r in zip(c["shots"], rows):
            im = picture(files[s["id"]], c["size"])
            count = s["end"] - s["start"]
            for k in range(count):
                t = k / max(count - 1, 1)
                vid = move(light(im, s, k), s, r["curve"], t)
                if cap is not None:
                    if "fx" in s:
                        vid = screen(vid, frame(cap), s["fx"], t)
                    else:
                        need(cap.grab(), "Short FX track")
                proc.stdin.write(vid.data)
    finally:
        if cap is not None:
            cap.release()
        proc.stdin.close()
        code = proc.wait()
    need(code == 0, "Encoder failed. Discard the incomplete file.")
    checked_video(out, c).release()
    print(out, n, "frames;", "music" if args.music else "silent preview", "with FX" if cap else "no FX")


def check(args, c):
    cap = checked_video(args.movie, c)
    dest = fresh(args.folder, True)
    stills = fresh(dest / "frames", True)
    _w, h = c["size"]
    xs = np.array([-0.96, -0.5, 0, 0.5, 0.96])
    aim = np.polyval(c["target"], xs)
    rows = []
    markers = []
    errors = []
    for s in c["shots"]:
        a, b = s["start"], s["end"]
        i = s["id"]
        mid = (a + b) // 2
        pick = b - 1 if s.get("tv") else mid
        for k in range(a, b):
            im = frame(cap)
            if k == pick:
                write_image(stills / f"{i:02d}.png", im)
            if k in (a, mid, b - 1) or args.every:
                p, score = measure(im, c["target"])
                diff = (np.polyval(p, xs) - aim) * h / 1080
                maximum = float(np.max(abs(diff)))
                errors.extend(np.abs(diff).tolist())
                if score < 8 or maximum > args.limit:
                    markers.append([i, k])
                rows.append(
                    {
                        "id": i,
                        "frame": k,
                        "sec": round(k / c["fps"], 5),
                        "score": score,
                        "center_error": round(float(diff[2]), 3),
                        "max_error": round(maximum, 3),
                        "fit_abc": str(p),
                    }
                )
    need(not cap.read()[0], "Extra frame")
    cap.release()
    aud = ["-map", "0:a:0"] if args.audio else []
    ff(["-i", args.movie, "-map", "0:v:0", *aud, "-f", "null", "-"])
    report = {
        "frames": c["frames"],
        "sampled_frames": len(rows),
        "points_per_frame": len(xs),
        "median_px": round(float(np.median(errors)), 3),
        "p95_px": round(float(np.percentile(errors, 95)), 3),
        "max_px": round(max(errors), 3),
        "max_center_px": max(abs(r["center_error"]) for r in rows),
        "inspect": markers,
    }
    save(dest / "qa.json", report)
    table(dest / "qa.csv", rows)
    print(report)
    if args.pack:
        need(args.images, "--pack requires --images with original model files")
        files = inventory(args.images, c)
        target = fresh(args.pack)
        with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_STORED) as z:
            for i, p in sorted(files.items()):
                z.write(p, "IMAGE/" + p.name)
                z.write(stills / f"{i:02d}.png", f"frames/{i:02d}.png")
        with zipfile.ZipFile(target) as z:
            need(z.testzip() is None and len(z.namelist()) == 2 * len(files), "Bad zip")
    need(not markers, "Review flagged frames before release. Report and frames remain available.")


def main():
    parser = ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    m = modes.add_parser("anchor")
    m.add_argument("plan")
    m.add_argument("image")
    for name in ["fit", "render", "check"]:
        p = modes.add_parser(name)
        p.add_argument("plan")
        if name == "check":
            p.add_argument("movie")
            p.add_argument("folder")
            p.add_argument("--audio", action="store_true")
            p.add_argument("--every", action="store_true")
            p.add_argument("--limit", type=float, default=4.0)
            p.add_argument("--pack")
            p.add_argument("--images")
        else:
            p.add_argument("images")
            if name == "render":
                p.add_argument("fit")
                p.add_argument("--music")
                p.add_argument("--fx")
                p.add_argument("--reviewed", action="store_true")
            p.add_argument("output")
    args = parser.parse_args()
    {"anchor": anchor, "fit": fit, "render": render, "check": check}[args.mode](args, plan(args.plan))


if __name__ == "__main__":
    main()
