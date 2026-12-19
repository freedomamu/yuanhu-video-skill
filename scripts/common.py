"""Local I/O and signal checks for yuanhu-video. No network access or configuration writes."""

import csv
import hashlib
import json
import math
import os
import shutil
import subprocess as sp
import sys
from pathlib import Path

if os.environ.get("YUANHU_LIBS"):
    sys.path.insert(0, str(Path(os.environ["YUANHU_LIBS"]).resolve(strict=True)))


def ffmpeg():
    exe = os.environ.get("YUANHU_FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        try:
            from imageio_ffmpeg import get_ffmpeg_exe

            exe = get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            raise SystemExit("Set YUANHU_FFMPEG to a local FFmpeg with libx264 and AAC.")
    return str(Path(exe).resolve(strict=True))


def need(ok, why):
    if not ok:
        raise SystemExit(str(why))


def fresh(path, directory=False):
    path = Path(path).resolve()
    need(not path.exists(), f"Not overwriting {path}; choose a new version.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if directory:
        path.mkdir()
    return path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )


def table(path, rows):
    if rows:
        with Path(path).open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)


def cmd(args):
    return [ffmpeg(), "-nostdin", "-v", "error", "-xerror", "-n", *map(str, args)]


def ff(args, capture=False):
    return sp.run(cmd(args), check=True, stdout=sp.PIPE if capture else None).stdout


def hashes(file, stream="v", decode=False):
    args = ["-i", file, "-map", f"0:{stream}:0"]
    if not decode:
        args += ["-c", "copy"]
    lines = ff(args + ["-f", "framehash", "-"], True).decode().splitlines()
    info = [s for s in lines if s.startswith(("#extradata", "#tb", "#dimensions", "#sar"))]
    data = [s for s in lines if s and not s.startswith("#")]
    need(data, f"No {stream} data in {file}")
    return info, data


def read_audio(file, rate=22050):
    return ff(["-i", file, "-map", "0:a:0", "-ac", 1, "-ar", rate, "-f", "f32le", "-"], True)


def match_audio(path, duration, tolerance):
    n = len(read_audio(path, 48000)) / 192000
    need(
        abs(n - duration) <= tolerance + 0.00001,
        f"Music {n:.4f}s vs video {duration:.4f}s. Confirm a trim, loop or new edit first.",
    )
    return n


def plan(path):
    c = read(path)
    w, h = c["size"]
    need(isinstance(c["fps"], (float, int)) and 0 < c["fps"] <= 240, "Invalid fps")
    need(all(type(n) is int and n > 0 and n % 2 == 0 for n in (w, h)), "Even dimensions required")
    need(c["shots"] and len(c["target"]) == 3, "Expected shots and target [a,b,c]")
    a, b, m = c["target"]
    need(
        5 <= a <= 105 and abs(b) < 35 and 280 <= m <= 780,
        "Only shallow midframe convex rims are supported",
    )
    prev = 0
    for i, s in enumerate(c["shots"], 1):
        need(s["id"] == i and type(s["end"]) is int and s["end"] > prev, f"Bad cut or ID: {i}")
        need(0 <= s.get("reference", 0) < i, f"Bad reference: {i}")
        s["start"] = prev
        prev = s["end"]
        zoom = s.get("zoom", [1.002, 1.028])
        need(
            len(zoom) == 2 and min(zoom) >= 1 and max(zoom) <= 1.25 and 0 < s.get("ease_until", 1) <= 1,
            f"Bad zoom at {i}",
        )
        for x1, y1, x2, y2, k, n in s.get("reveal", []):
            need(
                0 <= x1 < x2 <= 1
                and 0 <= y1 < y2 <= 1
                and 0 <= k
                and n > 0
                and k + n < prev - s["start"],
                f"Bad reveal at {i}",
            )
        if "fx" in s:
            alpha, sx, sy, x, y = s["fx"]
            need(
                0 <= alpha <= 1 and sx > 0 and sy > 0 and 0 <= x <= 1 and 0 <= y <= 1,
                f"Bad FX cue at {i}",
            )
    c["frames"] = prev
    return c


def video(file):
    import cv2 as cv

    cap = cv.VideoCapture(str(Path(file).resolve(strict=True)))
    need(cap.isOpened(), f"Cannot read {file}")
    w, h, n = [
        int(cap.get(k))
        for k in (cv.CAP_PROP_FRAME_WIDTH, cv.CAP_PROP_FRAME_HEIGHT, cv.CAP_PROP_FRAME_COUNT)
    ]
    fps = float(cap.get(cv.CAP_PROP_FPS))
    need(
        w > 0 and h > 0 and n > 0 and math.isfinite(fps) and fps > 0,
        "Expected local constant frame rate video",
    )
    return cap, (w, h, n, fps)


def frame(cap):
    ok, im = cap.read()
    need(ok, "Missing or truncated video frame")
    return im


def write_image(path, frame):
    import cv2 as cv

    ok, data = cv.imencode(Path(path).suffix, frame)
    need(ok, "Frame export failed")
    Path(path).write_bytes(data.tobytes())


def digest(file):
    with Path(file).open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def encoder(w, h, fps, path, music=None, frames=None):
    args = ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-framerate", fps, "-i", "pipe:0"]
    if music:
        args += [
            "-i",
            music,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:a",
            "aac",
            "-ar",
            48000,
            "-ac",
            2,
            "-b:a",
            "320k",
            "-t",
            f"{frames / fps:.9f}",
        ]
    else:
        args += ["-an"]
    args += [
        "-vf",
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "14",
        "-threads",
        "8",
        "-color_primaries",
        "bt709",
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        "-movflags",
        "+faststart",
        path,
    ]
    return sp.Popen(cmd(args), stdin=sp.PIPE)


def doctor():
    from importlib import util

    for m in ("numpy", "cv2", "imageio_ffmpeg", "scipy"):
        print(m, "available" if util.find_spec(m) else "absent")
    print("python", sys.executable, sys.version.split()[0])
    print("ffmpeg", ffmpeg())
    enc = ff(["-encoders"], True).decode(errors="ignore")
    need("libx264 " in enc and " aac " in enc, "Check FFmpeg encoders")
    image = Path.home() / ".agents/skills/codeproxy-image/scripts/image.ps1"
    print("codeproxy-image helper present:", image.is_file(), "(no credentials or service checked)")


if __name__ == "__main__":
    doctor()
