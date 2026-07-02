#!/usr/bin/env python3
"""Render the four post charts as static dark SVGs from results.json.
Pure stdlib; every number is read from results.json (run analyze.py first).

  charts/hero.svg     median cumulative comment curve, annotated at the
                      half-life (1200x630, doubles as the OG image)
  charts/outcomes.svg histogram of launch outcomes by points, log-ish bins
  charts/top12.svg    small multiples: the 12 biggest launches of the year
  charts/tail.svg     share of lifetime comments after hour 48

If rsvg-convert is on PATH, hero.svg is also rendered to charts/og.png.
"""

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "charts"

# palette matches jonno.nz (dark navy + gold accent); single-series charts,
# every headline value direct-labeled, accent clears 3:1 on the surface
SURFACE = "#0c1520"
INK = "#e4e9ee"
SECONDARY = "#bfc8d2"
MUTED = "#8a92a0"
GRID = "rgba(255,255,255,0.08)"
AXIS = "rgba(255,255,255,0.15)"
BLUE = "#d4a853"
GRAY_FILL = "#3a4656"
FONT = 'system-ui, -apple-system, &quot;Segoe UI&quot;, sans-serif'
MONO = 'ui-monospace, SFMono-Regular, Menlo, monospace'


def cap(x, y, s):
    """House-style small-caps mono chart title."""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{MONO}" '
            f'font-size="13" font-weight="600" fill="{MUTED}" '
            f'letter-spacing="2">{s.upper()}</text>')


def text(x, y, s, size=15, fill=SECONDARY, anchor="start", weight="normal"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" '
            f'font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{s}</text>')


def line(x1, y1, x2, y2, stroke=GRID, width=1):
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{stroke}" stroke-width="{width}"/>')


def polyline(pts, stroke=BLUE, width=2):
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    return (f'<polyline points="{d}" fill="none" stroke="{stroke}" '
            f'stroke-width="{width}" stroke-linejoin="round" '
            f'stroke-linecap="round"/>')


def band(upper, lower, fill=BLUE, opacity=0.12):
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in upper + lower[::-1])
    return f'<polygon points="{d}" fill="{fill}" opacity="{opacity}"/>'


def dot(x, y, r=6):
    """Series-colored marker with a 2px surface ring."""
    return (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r + 2}" fill="{SURFACE}"/>'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{BLUE}"/>')


def svg(w, h, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}">'
            f'<rect width="{w}" height="{h}" fill="{SURFACE}"/>' +
            "".join(body) + "</svg>")


def fmt_hours(h, digits=1):
    return (f"{h:.{digits}f}".rstrip("0").rstrip(".") + " hours") if h < 48 \
        else f"{h / 24:.1f}".rstrip("0").rstrip(".") + " days"


def hero(r):
    """Chart 1: the attention curve, annotated at 50% and 90%."""
    W, H = 1200, 630
    L, R_, T, B = 90, 60, 150, 70
    pw, ph = W - L - R_, H - T - B
    xmax = 96.0
    curve = r["curve"]
    idx = [i for i, g in enumerate(curve["grid_hours"]) if g <= xmax]

    def X(hrs):
        return L + hrs / xmax * pw

    def Y(frac):
        return T + (1 - frac) * ph

    t50 = r["half_life"]["median_t50_hours"]
    t90 = r["half_life"]["median_t90_hours"]
    n = r["definitions"]["deep_subset_size"]

    b = []
    for pct in (0.25, 0.5, 0.75, 1.0):
        b.append(line(L, Y(pct), L + pw, Y(pct)))
        b.append(text(L - 12, Y(pct) + 5, f"{int(pct * 100)}%", 16, MUTED, "end"))
    for hrs in (24, 48, 72):
        b.append(line(X(hrs), T, X(hrs), T + ph))
    b.append(line(L, Y(0), L + pw, Y(0), AXIS))
    for hrs, lab in [(0, "launch"), (24, "24h"), (48, "48h"), (72, "72h"),
                     (96, "96h")]:
        b.append(text(X(hrs), T + ph + 30, lab, 16, MUTED,
                      "start" if hrs == 0 else "middle"))

    med = [(X(curve["grid_hours"][i]), Y(curve["median"][i])) for i in idx]
    p25 = [(X(curve["grid_hours"][i]), Y(curve["p25"][i])) for i in idx]
    p75 = [(X(curve["grid_hours"][i]), Y(curve["p75"][i])) for i in idx]
    b.append(band(p75, p25))
    b.append(polyline(med, width=3))

    b.append(line(X(t50), Y(0.5), X(t50), T + ph, AXIS))
    b.append(dot(X(t50), Y(0.5)))
    b.append(text(X(t50) + 16, Y(0.5) - 14, "half of all the comments it will "
                  "ever get", 20, INK, weight="600"))
    b.append(text(X(t50) + 16, Y(0.5) + 10,
                  f"arrive inside {fmt_hours(t50)}", 20, INK, weight="600"))
    b.append(dot(X(min(t90, xmax)), Y(0.9), 5))
    b.append(text(X(min(t90, xmax)) + 14, Y(0.9) + 5,
                  f"90% by {fmt_hours(t90, 0)}", 17, SECONDARY))

    b.append(text(L, 52, "Your Show HN is over in "
                  f"{fmt_hours(round(t50), 0)}", 34, INK, weight="700"))
    b.append(text(L, 86, f"Median cumulative comment curve across {n:,} "
                  "Show HN launches with 10+ comments, Jun 2025 to Jun 2026.",
                  17, SECONDARY))
    b.append(text(L, 110, "Shaded band: middle 50% of launches.", 17, SECONDARY))
    b.append(text(W - R_, H - 20, "jonno.nz  ·  comment timing via Algolia HN API",
                  14, MUTED, "end"))
    return svg(W, H, b)


def outcomes(r):
    """Chart 2: the power law of Show HN outcomes."""
    W, H = 840, 520
    L, R_, T, B = 70, 30, 110, 90
    pw, ph = W - L - R_, H - T - B
    hist = r["histogram"]
    o = r["outcomes"]
    ymax = 0.40
    bandw = pw / len(hist)
    barw = 26

    def Y(share):
        return T + (1 - share / ymax) * ph

    b = []
    for pct in (0.1, 0.2, 0.3, 0.4):
        b.append(line(L, Y(pct), L + pw, Y(pct)))
        b.append(text(L - 10, Y(pct) + 5, f"{int(pct * 100)}%", 14, MUTED, "end"))
    b.append(line(L, Y(0), L + pw, Y(0), AXIS))

    for i, h in enumerate(hist):
        cx = L + (i + 0.5) * bandw
        y = Y(h["share"])
        b.append(f'<path d="M {cx - barw / 2:.1f} {Y(0):.1f} '
                 f'L {cx - barw / 2:.1f} {y + 4:.1f} '
                 f'Q {cx - barw / 2:.1f} {y:.1f} {cx - barw / 2 + 4:.1f} {y:.1f} '
                 f'L {cx + barw / 2 - 4:.1f} {y:.1f} '
                 f'Q {cx + barw / 2:.1f} {y:.1f} {cx + barw / 2:.1f} {y + 4:.1f} '
                 f'L {cx + barw / 2:.1f} {Y(0):.1f} Z" fill="{BLUE}"/>')
        b.append(text(cx, T + ph + 26, h["label"], 14, MUTED, "middle"))
        if i in (0, 1, len(hist) - 1):
            b.append(text(cx, y - 10, f'{h["share"] * 100:.0f}%'
                          if h["share"] >= 0.01 else
                          f'{h["share"] * 100:.1f}%', 15, INK, "middle", "600"))

    b.append(text(L + pw / 2, T + ph + 58, "points at scrape time (log-spaced bins)",
                  15, SECONDARY, "middle"))
    b.append(cap(L, 40, "Show HN outcomes, 12 months"))
    b.append(text(L, 72, f'{o["corpus_size"]:,} launches. Median: '
                  f'{o["median_points"]:g} points. '
                  f'{o["share_le1_comment"] * 100:.0f}% got one comment or none.',
                  17, INK, weight="600"))
    return svg(W, H, b)


def top12(r):
    """Chart 3: the year's biggest launches, same cliff."""
    W, H = 840, 660
    cols, rows = 4, 3
    T = 120
    gx, gy = 24, 56
    pw = (W - 60 - gx * (cols - 1)) / cols
    ph = (H - T - 50 - gy * (rows - 1)) / rows
    xmax = 96.0
    b = [cap(40, 40, "The 12 biggest launches of the year"),
         text(40, 72, "Same cliff. Cumulative share of lifetime comments, "
              "first 96 hours.", 17, INK, weight="600")]
    for k, s in enumerate(r["top12"]):
        col, row = k % cols, k // cols
        x0 = 40 + col * (pw + gx)
        y0 = T + row * (ph + gy)

        def X(hrs):
            return x0 + hrs / xmax * pw

        def Y(frac):
            return y0 + (1 - frac) * ph

        title = s["title"]
        if title.lower().startswith("show hn:"):
            title = title[8:].strip()
        if len(title) > 26:
            title = title[:25].rstrip() + "…"
        b.append(text(x0, y0 - 22, title, 14, SECONDARY))
        b.append(text(x0, y0 - 6, f'{s["points"]:,} points · 50% in '
                      f'{s["t50"]:g}h', 12.5, MUTED))
        b.append(line(x0, Y(0.5), x0 + pw, Y(0.5)))
        b.append(line(x0, Y(1), x0 + pw, Y(1)))
        b.append(line(x0, Y(0), x0 + pw, Y(0), AXIS))
        pts = [(X(g), Y(c)) for g, c in zip(s["grid_hours"], s["cumulative"])]
        b.append(polyline(pts, width=2))
        if s["t50"] <= xmax:
            b.append(dot(X(s["t50"]), Y(0.5), 4))
        if row == rows - 1:
            for hrs, lab in [(0, "0"), (48, "48h"), (96, "96h")]:
                b.append(text(X(hrs), y0 + ph + 22, lab, 12.5, MUTED,
                              "start" if hrs == 0 else "middle"))
        if col == 0:
            b.append(text(x0 - 8, Y(0.5) + 4, "50%", 12.5, MUTED, "end"))
    return svg(W, H, b)


def tail(r):
    """Chart 4: how little arrives after hour 48."""
    W, H = 840, 320
    L = 40
    late = r["tail"]["median_story_share_after_48h"]
    b = [cap(L, 36, "What's left after hour 48"),
         text(L, 96, f"{late * 100:.1f}%", 56, BLUE, weight="700"),
         text(L + 170, 78, "of a launch's lifetime comments arrive", 20,
              SECONDARY),
         text(L + 170, 104, "after hour 48 (median launch)", 20, SECONDARY)]
    bar_y, bar_h, bar_w = 150, 40, W - 2 * L
    split = L + bar_w * (1 - late)
    b.append(f'<rect x="{L}" y="{bar_y}" width="{split - L - 1:.1f}" '
             f'height="{bar_h}" rx="4" fill="{GRAY_FILL}"/>')
    b.append(f'<rect x="{split + 1:.1f}" y="{bar_y}" '
             f'width="{L + bar_w - split - 1:.1f}" height="{bar_h}" rx="4" '
             f'fill="{BLUE}"/>')
    b.append(text(L + 14, bar_y + 26, f"the first 48 hours: "
                  f"{(1 - late) * 100:.1f}%", 16, INK, weight="600"))
    b.append(text(L + bar_w, bar_y + bar_h + 28, "after hour 48", 15, SECONDARY,
                  "end"))
    b.append(line(split + 1, bar_y + bar_h + 6, L + bar_w, bar_y + bar_h + 6,
                  BLUE, 2))
    b.append(text(L, bar_y + bar_h + 70,
                  f'{r["tail"]["share_stories_over_90pct_done_by_48h"] * 100:.0f}% '
                  "of launches are more than 90% finished by hour 48.",
                  16, SECONDARY))
    return svg(W, H, b)


def main():
    OUT.mkdir(exist_ok=True)
    r = json.loads((ROOT / "results.json").read_text())
    for name, fn in [("hero", hero), ("outcomes", outcomes),
                     ("top12", top12), ("tail", tail)]:
        path = OUT / f"{name}.svg"
        path.write_text(fn(r), encoding="utf-8")
        print(f"wrote {path}")
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-w", "1200", "-h", "630",
                        str(OUT / "hero.svg"), "-o", str(OUT / "og.png")],
                       check=True)
        print(f"wrote {OUT / 'og.png'}")


if __name__ == "__main__":
    main()
