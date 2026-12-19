"""Export a storyboard and per-shot model briefs only. Does not call a provider."""

from argparse import ArgumentParser
from math import gcd

from common import fresh, need, plan, table


def prompt(c, s):
    a, b, m = c["target"]
    pct = lambda x: f"{(a * x * x + b * x + m) / 10.8:.2f}%"
    w, h = c["size"]
    d = gcd(w, h)
    body = [
        f"One full-bleed {w // d}:{h // d} film still. {c.get('style', '')}",
        (
            "The single uninterrupted silhouette of a REAL physical foreground surface is a nearly horizontal, gently convex arc. "
            f"From the TOP the edge passes x=0%,25%,50%,75%,100% at y={', '.join(pct(x) for x in (-1, -0.5, 0, 0.5, 1))}, respectively. "
            "A thin grazing highlight follows that exact edge. The material fills everything beneath. Do not draw a graphic line, halo, full circle or semicircle. No items cut through this edge."
        ),
    ]
    if s.get("reference"):
        body.append(
            "Use the attached composition reference: lock the foreground edge to precisely the same screen coordinates. Replace any prior lettering and only keep the objects explicitly requested."
        )
    body.append(s["scene"])
    if s.get("tv"):
        groups = []
        if not s.get("blank_brand"):
            groups += [f"large ivory Chinese “{s['zh']}”", f"smaller tracked serif “{s['en']}”"]
        else:
            body.append(
                "Reserve the upper half of the television entirely empty pitch black for the actual logo in video postproduction. Do not invent a logo or company name."
            )
        groups += [f"gold Chinese Songti “{s['tag_zh']}”", f"smaller warm gold serif “{s['tag_en']}”"]
        body.append(
            "Inside the TV only: "
            + (
                "lower half only, "
                if s.get("blank_brand")
                else "two groups separated by generous space, "
            )
            + "exact centered lines top to bottom: "
            + ", ".join(groups)
            + ". No other writing. No quotation marks."
        )
    elif s.get("titles", True):
        body.append(
            f"Exactly TWO centered lines, both entirely above the physical arc. First line “{s['zh']}” in ivory Chinese Songti at x50% y{m / 10.8 - 14.3:.1f}%, height 5% of frame; second “{s['en']}” in smaller tracked Roman serif at x50% y{m / 10.8 - 7.3:.1f}%, height 2.2%. Quiet slightly darker backdrop. Preserve 5% breathing room below English, no plaque, no corner labels, no quotation marks, no other text."
        )
    else:
        body.append("No lettering or graphic marks.")
    return "\n\n".join(body) + "\n"


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("plan")
    p.add_argument("folder")
    args = p.parse_args()
    c = plan(args.plan)
    folder = fresh(args.folder, True)
    rows = []
    for s in c["shots"]:
        i = s["id"]
        a = s["start"]
        b = s["end"]
        fps = c["fps"]
        ref = s.get("reference", 0)
        need(s.get("scene") and s.get("zh") and s.get("en"), f"Incomplete brief {i}")
        (folder / f"{i:02}.txt").write_text(prompt(c, s), encoding="utf8")
        rows.append(
            {
                "id": i,
                "first_frame": a,
                "end_exclusive": b,
                "seconds_in": round(a / fps, 5),
                "duration": round((b - a) / fps, 5),
                "zh": s["zh"],
                "en": s["en"],
                "tag_zh": s.get("tag_zh", ""),
                "tag_en": s.get("tag_en", ""),
                "use_reference_id": ref,
                "move": str(s.get("zoom", "")),
                "fx": str(s.get("fx", "")),
                "scene": s["scene"],
            }
        )
    table(folder / "shots.csv", rows)
    print(f"{len(rows)} offline prompts, {c['frames']} frames. No image requests made.")


if __name__ == "__main__":
    main()
