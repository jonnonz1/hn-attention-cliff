#!/usr/bin/env python3
"""Scrape 12 months of Show HN stories and their comment trees from the
Algolia HN API (https://hn.algolia.com/api/v1). No auth required.

Resumable: every API response is cached to data/cache/ and reruns skip
anything already on disk. Rate limited to stay under 3 requests/second.

Outputs:
  data/stories.csv   one row per Show HN story
  data/comments.csv  one row per live comment on stories with >= MIN_COMMENTS
"""

import csv
import gzip
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

API = "https://hn.algolia.com/api/v1"

# Corpus window: 12 months, ending two weeks before the scrape date so every
# story has at least 14 days of comment history (see LIFETIME_HOURS in
# analyze.py).
WINDOW_START = "2025-06-18"
WINDOW_END = "2026-06-18"

MIN_COMMENTS = 10          # fetch full comment trees for stories at/above this
MIN_INTERVAL = 0.35        # seconds between request starts (<3 req/s aggregate)
WORKERS = 4                # concurrent fetches; rate limit is global
HITS_PER_PAGE = 1000

ROOT = Path(__file__).parent
CACHE_STORIES = ROOT / "data" / "cache" / "stories"
CACHE_ITEMS = ROOT / "data" / "cache" / "items"
STORIES_CSV = ROOT / "data" / "stories.csv"
COMMENTS_CSV = ROOT / "data" / "comments.csv"

_rate_lock = threading.Lock()
_next_slot = [0.0]


def rate_limit():
    """Block until this thread may start a request (global <3 req/s)."""
    with _rate_lock:
        now = time.monotonic()
        wait = _next_slot[0] - now
        _next_slot[0] = max(now, _next_slot[0]) + MIN_INTERVAL
    if wait > 0:
        time.sleep(wait)


def utc_ts(day: str) -> int:
    """Convert a YYYY-MM-DD date string to a midnight-UTC unix timestamp."""
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def get_json(url: str, cache_file: Path) -> dict:
    """Fetch a URL as JSON, reading from / writing to a gzip disk cache."""
    if cache_file.exists():
        with gzip.open(cache_file, "rt", encoding="utf-8") as f:
            return json.load(f)
    for attempt in range(5):
        try:
            rate_limit()
            with urllib.request.urlopen(url, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as e:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
            print(f"  retry {attempt + 1} for {url}: {e}", file=sys.stderr)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(data, f)
    tmp.rename(cache_file)
    return data


def fetch_stories(start_ts: int, end_ts: int) -> list:
    """Walk the corpus window newest-first in <=1000-hit cursor windows and
    return every show_hn story as a dict."""
    stories = {}
    cursor = end_ts
    while True:
        params = urllib.parse.urlencode({
            "tags": "show_hn",
            "numericFilters": f"created_at_i>={start_ts},created_at_i<{cursor}",
            "hitsPerPage": HITS_PER_PAGE,
        })
        url = f"{API}/search_by_date?{params}"
        page = get_json(url, CACHE_STORIES / f"{start_ts}_{cursor}.json.gz")
        hits = [h for h in page["hits"] if h.get("created_at_i")]
        if not hits:
            break
        for h in hits:
            stories[h["objectID"]] = {
                "id": h["objectID"],
                "title": h.get("title") or "",
                "created_at": h["created_at_i"],
                "points": h.get("points") or 0,
                "num_comments": h.get("num_comments") or 0,
                "url": h.get("url") or "",
                "author": h.get("author") or "",
            }
        oldest = min(h["created_at_i"] for h in hits)
        print(f"  stories: {len(stories)} (back to "
              f"{datetime.fromtimestamp(oldest, tz=timezone.utc):%Y-%m-%d})")
        if len(hits) < HITS_PER_PAGE or oldest + 1 >= cursor:
            break
        # +1 keeps same-second boundary stories; the id dict dedupes overlap
        cursor = oldest + 1
    return sorted(stories.values(), key=lambda s: s["created_at"])


def flatten_comments(node: dict, story_author: str, out: list, story_ts: int):
    """Depth-first walk of an item tree, appending one row per live comment."""
    for child in node.get("children", []):
        if child.get("type") == "comment" and child.get("author") \
                and child.get("created_at_i"):
            hours = (child["created_at_i"] - story_ts) / 3600.0
            out.append({
                "comment_id": child["id"],
                "hours_since_post": round(hours, 4),
                "by_story_author": int(child["author"] == story_author),
            })
        flatten_comments(child, story_author, out, story_ts)


def fetch_comments(stories: list) -> list:
    """Fetch full comment trees for stories with >= MIN_COMMENTS comments."""
    targets = [s for s in stories if s["num_comments"] >= MIN_COMMENTS]
    print(f"fetching comment trees for {len(targets)} stories "
          f"(>= {MIN_COMMENTS} comments)")
    done = [0]
    progress_lock = threading.Lock()

    def fetch_one(story):
        item = get_json(f"{API}/items/{story['id']}",
                        CACHE_ITEMS / f"{story['id']}.json.gz")
        story_rows = []
        flatten_comments(item, story["author"], story_rows, story["created_at"])
        for r in story_rows:
            r["story_id"] = story["id"]
        with progress_lock:
            done[0] += 1
            if done[0] % 200 == 0 or done[0] == len(targets):
                print(f"  trees: {done[0]}/{len(targets)}", flush=True)
        return story_rows

    rows = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for story_rows in pool.map(fetch_one, targets):
            rows.extend(story_rows)
    return rows


def write_csv(path: Path, rows: list, fields: list):
    """Write dict rows to CSV with the given column order."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)")


def main():
    start_ts, end_ts = utc_ts(WINDOW_START), utc_ts(WINDOW_END)
    print(f"corpus window: {WINDOW_START} .. {WINDOW_END} (UTC)")
    stories = fetch_stories(start_ts, end_ts)
    write_csv(STORIES_CSV, stories,
              ["id", "title", "created_at", "points", "num_comments", "url", "author"])
    comments = fetch_comments(stories)
    write_csv(COMMENTS_CSV, comments,
              ["story_id", "comment_id", "hours_since_post", "by_story_author"])


if __name__ == "__main__":
    main()
