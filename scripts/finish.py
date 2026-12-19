"""Replace all BGM, or change a front-facing black TV end card with an original PNG video layer."""

import argparse
import shutil
import tempfile
from pathlib import Path

from common import ff, frame, fresh, hashes, match_audio, need, read, video, write_image


def music(args):
    cap, (_, _, n, fps) = video(args.movie)
    cap.release()
    duration = n / fps
    seconds = match_audio(args.audio, duration, 0.5 / fps)
    target = fresh(args.out)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        tmp = Path(folder) / "remux.mp4"
        ff(
            [
                "-i",
                args.movie,
                "-i",
                args.audio,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-ar",
                48000,
                "-ac",
                2,
                "-b:a",
                "320k",
                "-disposition:a:0",
                "default",
                "-movflags",
                "+faststart",
                tmp,
            ]
        )
        need(hashes(args.movie) == hashes(tmp), "Video stream changed")
        ff(["-i", tmp, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])
        shutil.copyfile(tmp, target)
    print(
        "Audio replaced; original video packets preserved.", n, "frames;", seconds, "seconds:", target
    )


def box(value, outer):
    x, y, w, h = value
    ox, oy, ow, oh = outer
    need(
        all(isinstance(t, int) and t % 2 == 0 for t in value)
        and min(w, h) > 0
        and x >= ox
        and y >= oy
        and x + w <= ox + ow
        and y + h <= oy + oh,
        f"Invalid or out-of-range box {value} in {outer}",
    )
    return value


def probe_logo(path):
    import cv2 as cv
    import numpy as np

    im = cv.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), cv.IMREAD_UNCHANGED)
    need(
        im is not None and im.ndim == 3 and im.shape[2] == 4 and im.dtype == np.uint8,
        "Supply an 8-bit RGBA PNG",
    )
    alpha = im[:, :, 3]
    need(alpha.max() > 100 and alpha.min() < 40, "Verify logo transparency")
    x, y, w, h = cv.boundingRect(alpha)
    print(f"Logo: {im.shape[1]}x{im.shape[0]}; nonempty bounds {x},{y},{w},{h}")
    need(
        w > im.shape[1] * 0.85 and h > im.shape[0] * 0.8,
        "Check transparent margins, request trimmed original",
    )
    return im.shape[1], im.shape[0]


def tv_graph(c, lw, lh):
    # All coordinates are on the output video. Use the original screen's clean pixels, not a drawn panel.
    w, h = c["size"]
    n = c["frames"] - c["start"]
    bounds = [0, 0, w, h]
    panel = box(c["screen"], bounds)
    x, y, pw, ph = panel
    sx, sy, sw, sh = box(c["clean_strip"], panel)
    tx, ty, tw, th = box(c["tagline"], panel)
    new_y = ty + c["tag_offset_y"]
    box([tx, new_y, tw, th], panel)
    bx, by, bw, bh = box(c["logo_box"], panel)
    z = c["zoom_gain"]
    rise = c["center_rise"]
    fit = c["logo_fit"]
    start = c["logo_start"]
    dur = c["logo_fade"]
    on = c["tag_start"]
    need(
        0 <= start
        and dur > 0
        and start + dur < n
        and 0 <= on < n
        and 0 < c["move_fraction"] <= 1
        and 0 < fit < 1
        and 0 <= z < 0.3,
        "Invalid TV timings or scale",
    )
    need(by + bh <= new_y + 14, "Check logo/tagline overlap")
    # Supersample logo track to prevent whole-pixel steps. Dimensions limited even with very wide PNGs.
    factor = min(6.8, max(2.0, lw / (fit * bw)))
    iz = 1.05 + abs(rise) / bh
    mw, mh = round(bw * factor * iz), round(bh * factor * iz)
    need(mw * mh < 26000000, "Reduce camera oversampling or logo viewport")
    need(bh > abs(rise) + 10 and fit * (1 + z) < 1, "Logo would be clipped")
    # Keep small native logos sharp: enlarge to the oversampled layer just once, preserving aspect ratio.
    scale = min(bw * fit * factor / lw, (bh - abs(rise) - 10) * factor / ((1 + z) * lh))
    aw, ah = round(lw * scale), round(lh * scale)
    need(min(aw, ah) >= 6, "Invalid logo dimensions")
    d = f"(0.5-0.5*cos(PI*min(on/{(n - 1) * c['move_fraction']},1)))"
    ramp = f"(0.5-0.5*cos(PI*clip((N-{start + 1})/{dur},0,1)))"
    return f"""[0:v]setpts=PTS-STARTPTS,split=4[all][tag][strip][matte];
[strip]crop={sw}:{sh}:{sx}:{sy},scale={pw}:{ph}:flags=bilinear,setsar=1[plate];
[tag]crop={tw}:{th}:{tx}:{ty},fade=t=in:s={on}:n=4[tagline];
[all][plate]overlay=x={x}:y={y}:shortest=1[no_old_type];
[no_old_type][tagline]overlay=x={tx}:y={new_y}:shortest=1,split=2[room][under];
[under]crop={bw}:{bh}:{bx}:{by}[backing];
[matte]trim=end_frame=1,crop={sw}:{sh}:{sx}:{sy},scale={mw}:{mh}:flags=bilinear,format=yuv444p,setsar=1[dark];
[1:v]format=rgba,scale={aw}:{ah}:out_color_matrix=bt709:out_range=tv:flags=lanczos+accurate_rnd,format=yuva444p,setsar=1[asset];
[dark][asset]overlay=x=(W-w)/2:y=(H-h)/2:shortest=1:format=yuv444,zoompan=z='{iz}*(1+{z}*{d})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.5+({d}-0.5)*{rise}*iw/zoom/{bw}':d={n}:s={bw}x{bh}:fps={c["fps"]},scale=iw:ih:flags=lanczos+accurate_rnd,format=yuv420p,setsar=1[tracked];
[backing][tracked]blend=all_expr='A+(B-A)*{ramp}':shortest=1[reveal];
[room][reveal]overlay=x={bx}:y={by}:shortest=1,format=yuv420p[video]"""


def check_tv(path, c, folder):
    import numpy as np

    cap, (_w, _h, n, _fps) = video(path)
    need(n == c["frames"] - c["start"], "Unexpected ending duration")
    bx, by, bw, bh = c["logo_box"]
    tx, ty, tw, th = c["tagline"]
    ty += c["tag_offset_y"]
    samples = {0, c["tag_start"], min(c["logo_start"] + c["logo_fade"], n - 1), n - 1}
    readings = {}
    for k in range(n):
        f = frame(cap)
        if k in samples:
            a, b = [
                int(np.percentile(f[y : y + h, x : x + w, :].max(axis=2), 98))
                for x, y, w, h in [(bx, by, bw, bh), (tx, ty, tw, th)]
            ]
            readings[k] = [a, b]
            if folder:
                write_image(folder / f"tv_{k:04}.png", f)
    cap.release()
    print("Logo / slogan light levels:", readings)
    need(
        max(readings[0]) < 30 and min(readings[n - 1]) > 45,
        "Inspect the black screen and the reveal before delivery",
    )


def logo(args):
    import numpy as np

    c = read(args.config)
    fps = c["fps"]
    start = c["start"]
    nt = c["frames"] - start
    need(start > 0 and nt > 2, "Specify the last shot, not the whole movie")
    cap, (w, h, n, rate) = video(args.movie)
    need(
        [w, h] == c["size"] and n == c["frames"] and abs(fps - rate) < 0.001,
        "Update tv.json to match the movie",
    )
    graph = tv_graph(c, *probe_logo(args.logo))
    verify = fresh(args.review, True) if args.review else None
    cap.set(1, start)
    sx, sy, sw, sh = c["clean_strip"]
    for k in range(nt):
        f = frame(cap)
        need(
            float(np.percentile(f[sy : sy + sh, sx : sx + sw], 99)) < 18,
            "Not a clean black TV strip. Measure the screen again.",
        )
    cap.release()
    dest = fresh(args.out)
    preview = fresh(args.clip) if args.clip else None
    need(dest != preview, "Use separate paths for preview and master")
    vin, packets = hashes(args.movie)
    ain = hashes(args.movie, "a")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        d = Path(tmp)
        head = d / "head.mp4"
        tail = d / "tail.mp4"
        playlist = d / "playlist.ffconcat"
        joined = d / "master.mp4"
        ff(["-i", args.movie, "-map", "0:v:0", "-an", "-frames:v", start, "-c:v", "copy", head])
        ff(
            [
                "-ss",
                f"{start / fps:.9f}",
                "-i",
                args.movie,
                "-framerate",
                fps,
                "-i",
                args.logo,
                "-filter_complex_threads",
                "6",
                "-filter_complex",
                graph,
                "-map",
                "[video]",
                "-an",
                "-frames:v",
                nt,
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                c["crf"],
                "-threads",
                8,
                "-color_primaries",
                "bt709",
                "-colorspace",
                "bt709",
                "-color_trc",
                "bt709",
                tail,
            ]
        )
        check_tv(tail, c, verify)
        need(
            hashes(head)[0] == vin == hashes(tail)[0],
            "Incompatible encoding. Match H.264 headers or rerender the base via arc.py; do not force a join.",
        )
        playlist.write_text(
            f"ffconcat version 1.0\nfile 'head.mp4'\nduration {start / fps:.9f}\nfile 'tail.mp4'\nduration {nt / fps:.9f}\n",
            encoding="ascii",
        )
        ff(
            [
                "-f",
                "concat",
                "-auto_convert",
                0,
                "-safe",
                0,
                "-i",
                playlist,
                "-i",
                args.movie,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                joined,
            ]
        )
        need(hashes(joined, "a") == ain, "Audio changed during join")
        all_packets = hashes(joined)[1]
        need(
            all_packets[:start] == packets[:start] and len(all_packets) == n,
            "Cut cannot be copied at this boundary",
        )
        frames = hashes(joined, decode=True)[1]
        tailframes = hashes(tail, decode=True)[1]
        need([int(v.split(",")[2]) for v in frames] == list(range(n)), "Frame timing changed")
        sig = lambda seq: [v.rsplit(",", 1)[1] for v in seq]
        need(sig(frames[start:]) == sig(tailframes), "Join changed last frames")
        if preview:
            ff(
                [
                    "-i",
                    tail,
                    "-ss",
                    f"{start / fps:.9f}",
                    "-i",
                    args.movie,
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "320k",
                    "-af",
                    "afade=t=in:st=0:d=0.012",
                    "-t",
                    f"{nt / fps:.9f}",
                    "-movflags",
                    "+faststart",
                    preview,
                ]
            )
        shutil.copyfile(joined, dest)
    print(
        "Verified:",
        start,
        "original video frames;",
        nt,
        "new tail frames; original sound intact.",
        dest,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    m = p.add_subparsers(dest="mode", required=True)
    s = m.add_parser("music")
    s.add_argument("movie")
    s.add_argument("audio")
    s.add_argument("out")
    s.set_defaults(run=music)
    s = m.add_parser("logo")
    s.add_argument("config")
    s.add_argument("movie")
    s.add_argument("logo")
    s.add_argument("out")
    s.add_argument("--clip")
    s.add_argument("--review")
    s.set_defaults(run=logo)
    args = p.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
