#!/usr/bin/env python3
"""Compute every number quoted in the post from data/stories.csv and
data/comments.csv. Pure stdlib. Writes results.json and prints a summary.

Each headline stat lives in its own function and is sanity-checked a second,
independent way (see results.json keys ending in _check).

Definitions:
  corpus         every Show HN story in the 12-month window
  deep subset    stories fetched for comment timing (num_comments >= 10 at
                 scrape time) that have >= 10 live comments inside the
                 lifetime window
  lifetime       comments posted 0..336 hours (14 days) after the story
"""

import csv
import json
import math
import statistics
from bisect import bisect_right
from pathlib import Path

ROOT = Path(__file__).parent
LIFETIME_HOURS = 336.0
TAIL_HOURS = 48.0
MIN_LIVE_COMMENTS = 10

# grid the cumulative curves are sampled on: half-hour steps out to 72h,
# then 4-hour steps to the 14-day lifetime cap
GRID = [i * 0.5 for i in range(145)] + [72 + 4 * i for i in range(1, 67)]


def load():
    """Read the two CSVs; returns (stories list, comment hours by story id)."""
    with open(ROOT / "data" / "stories.csv", encoding="utf-8") as f:
        stories = [{**r, "points": int(r["points"]),
                    "num_comments": int(r["num_comments"]),
                    "created_at": int(r["created_at"])}
                   for r in csv.DictReader(f)]
    hours = {}
    nonauthor_hours = {}
    negative = 0
    with open(ROOT / "data" / "comments.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            h = float(r["hours_since_post"])
            if h < 0:
                negative += 1
                continue
            if h > LIFETIME_HOURS:
                continue
            hours.setdefault(r["story_id"], []).append(h)
            if r["by_story_author"] == "0":
                nonauthor_hours.setdefault(r["story_id"], []).append(h)
    for d in (hours, nonauthor_hours):
        for v in d.values():
            v.sort()
    return stories, hours, nonauthor_hours, negative


def curve_of(sorted_hours):
    """Cumulative fraction of a story's lifetime comments at each GRID hour."""
    n = len(sorted_hours)
    return [bisect_right(sorted_hours, g) / n for g in GRID]


def crossing(sorted_hours, frac):
    """Hour at which a story reaches `frac` of its lifetime comments."""
    return sorted_hours[math.ceil(frac * len(sorted_hours)) - 1]


def all_posts_outcomes(stories):
    """Finding #1: the median Show HN outcome, across the whole corpus."""
    points = sorted(s["points"] for s in stories)
    comments = sorted(s["num_comments"] for s in stories)
    n = len(stories)
    return {
        "corpus_size": n,
        "median_points": statistics.median(points),
        "median_comments": statistics.median(comments),
        "mean_points": round(statistics.mean(points), 1),
        "share_zero_comments": round(sum(c == 0 for c in comments) / n, 4),
        "share_le1_comment": round(sum(c <= 1 for c in comments) / n, 4),
        "share_le2_points": round(sum(p <= 2 for p in points) / n, 4),
        "share_ge100_points": round(sum(p >= 100 for p in points) / n, 4),
        "p90_points": points[int(0.9 * n)],
        "p99_points": points[int(0.99 * n)],
        "max_points": points[-1],
    }


def points_histogram(stories):
    """Distribution of launch outcomes by points, log-ish bins (chart 2)."""
    bins = [(1, 1), (2, 2), (3, 5), (6, 10), (11, 20), (21, 50), (51, 100),
            (101, 250), (251, 500), (501, None)]
    n = len(stories)
    out = []
    for lo, hi in bins:
        count = sum(1 for s in stories
                    if s["points"] >= lo and (hi is None or s["points"] <= hi))
        label = f"{lo}" if lo == hi else (f"{lo}+" if hi is None else f"{lo}-{hi}")
        out.append({"label": label, "count": count,
                    "share": round(count / n, 4)})
    return out


def decay_curve(deep_hours):
    """Median cumulative comment curve with quartile band across deep stories."""
    curves = [curve_of(h) for h in deep_hours.values()]
    med, p25, p75 = [], [], []
    for i in range(len(GRID)):
        col = sorted(c[i] for c in curves)
        n = len(col)
        p25.append(round(col[n // 4], 4))
        med.append(round(statistics.median(col), 4))
        p75.append(round(col[(3 * n) // 4], 4))
    return {"grid_hours": GRID, "median": med, "p25": p25, "p75": p75}


def half_life(deep_hours, curve):
    """Hours to 50% and 90% of lifetime comments, two independent ways:
    (a) median of per-story crossing times, (b) crossing of the median curve."""
    t50 = sorted(crossing(h, 0.5) for h in deep_hours.values())
    t90 = sorted(crossing(h, 0.9) for h in deep_hours.values())

    def curve_cross(frac):
        for g, m in zip(curve["grid_hours"], curve["median"]):
            if m >= frac:
                return g
        return None

    return {
        "median_t50_hours": round(statistics.median(t50), 2),
        "median_t90_hours": round(statistics.median(t90), 2),
        "p75_t50_hours": round(t50[(3 * len(t50)) // 4], 2),
        "p90_t50_hours": round(t50[(9 * len(t50)) // 10], 2),
        "median_curve_t50_hours_check": curve_cross(0.5),
        "median_curve_t90_hours_check": curve_cross(0.9),
    }


def cohort_split(stories, deep_hours):
    """Does success buy time? Split the launches that have measurable curves
    (the deep subset) into their own top decile by points vs the rest.
    A corpus-wide decile is useless here: its threshold is ~8 points, which
    nearly every 10-comment story clears."""
    deep_points = sorted(s["points"] for s in stories if s["id"] in deep_hours)
    threshold = deep_points[int(0.9 * len(deep_points))]
    top_ids = {s["id"] for s in stories
               if s["id"] in deep_hours and s["points"] >= threshold}

    def stats_for(ids):
        hs = [deep_hours[i] for i in ids]
        return {
            "stories": len(hs),
            "median_t50_hours": round(statistics.median(
                [crossing(h, 0.5) for h in hs]), 2),
            "median_t90_hours": round(statistics.median(
                [crossing(h, 0.9) for h in hs]), 2),
            "median_tail_share": round(statistics.median(
                [1 - bisect_right(h, TAIL_HOURS) / len(h) for h in hs]), 4),
        }

    return {
        "deep_top_decile_points_threshold": threshold,
        "top_decile": stats_for(top_ids),
        "rest": stats_for(set(deep_hours) - top_ids),
    }


def tail_share(deep_hours):
    """Share of lifetime comments arriving after hour 48, two ways:
    (a) median of per-story shares, (b) pooled across every comment."""
    per_story = [1 - bisect_right(h, TAIL_HOURS) / len(h)
                 for h in deep_hours.values()]
    total = sum(len(h) for h in deep_hours.values())
    late = sum(len(h) - bisect_right(h, TAIL_HOURS)
               for h in deep_hours.values())
    return {
        "median_story_share_after_48h": round(statistics.median(per_story), 4),
        "share_stories_over_90pct_done_by_48h": round(
            sum(s <= 0.10 for s in per_story) / len(per_story), 4),
        "pooled_share_after_48h_check": round(late / total, 4),
        "pooled_comments": total,
    }


def top12_curves(stories, deep_hours):
    """Cumulative curves for the 12 highest-point launches (chart 3)."""
    ranked = sorted((s for s in stories if s["id"] in deep_hours),
                    key=lambda s: -s["points"])[:12]
    out = []
    for s in ranked:
        h = deep_hours[s["id"]]
        out.append({
            "id": s["id"], "title": s["title"], "points": s["points"],
            "comments": len(h),
            "t50": round(crossing(h, 0.5), 2),
            "grid_hours": [g for g in GRID if g <= 96],
            "cumulative": [round(bisect_right(h, g) / len(h), 4)
                           for g in GRID if g <= 96],
        })
    return out


def sanity_checks(stories, hours, nonauthor_hours, deep_hours, negative):
    """Cross-checks that the corpus and the fetched trees agree."""
    by_id = {s["id"]: s for s in stories}
    diffs = [abs(len(hours[i]) - by_id[i]["num_comments"])
             for i in hours if i in by_id]
    no_author = {sid: h for sid, h in nonauthor_hours.items()
                 if sid in deep_hours and len(h) >= MIN_LIVE_COMMENTS}
    total = sum(len(v) for v in hours.values())
    author_comment_share = 1 - sum(len(v) for v in nonauthor_hours.values()) \
        / max(1, total)
    return {
        "negative_hour_comments_dropped": negative,
        "median_abs_diff_tree_vs_num_comments": statistics.median(diffs),
        "share_titles_starting_show_hn": round(
            sum(s["title"].lower().startswith("show hn") for s in stories)
            / len(stories), 4),
        "author_comment_share": round(author_comment_share, 4),
        "median_t50_excluding_author_comments_check": round(
            statistics.median([crossing(h, 0.5) for h in no_author.values()]), 2),
    }


def main():
    stories, hours, nonauthor_hours, negative = load()
    deep_hours = {sid: h for sid, h in hours.items()
                  if len(h) >= MIN_LIVE_COMMENTS}
    curve = decay_curve(deep_hours)
    results = {
        "definitions": {
            "lifetime_hours": LIFETIME_HOURS,
            "tail_hours": TAIL_HOURS,
            "min_live_comments": MIN_LIVE_COMMENTS,
            "deep_subset_size": len(deep_hours),
            "fetched_trees": len(hours),
        },
        "outcomes": all_posts_outcomes(stories),
        "histogram": points_histogram(stories),
        "half_life": half_life(deep_hours, curve),
        "cohorts": cohort_split(stories, deep_hours),
        "tail": tail_share(deep_hours),
        "sanity": sanity_checks(stories, hours, nonauthor_hours, deep_hours,
                                negative),
        "curve": curve,
        "top12": top12_curves(stories, deep_hours),
    }
    with open(ROOT / "results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    for section in ["definitions", "outcomes", "half_life", "cohorts", "tail",
                    "sanity"]:
        print(f"\n== {section} ==")
        print(json.dumps(results[section], indent=2))


if __name__ == "__main__":
    main()
