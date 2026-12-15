#!/usr/bin/env python
"""Screen Lorem Picsum (Unsplash) photos by thumbnail stats, to pick a diverse
high-quality training set for calibrating the INS look.

    python analysis/fetch_picsum.py thumbs     # metadata + 240px thumbs + stats
    python analysis/fetch_picsum.py pull       # download the picked photos (1200x1500)
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageFile

ImageFile.LOAD_TRUNCATED_IMAGES = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DS = os.path.join(ROOT, "dataset")
TH = os.path.join(DS, "thumbs")
RAW = os.path.join(DS, "raw")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ins-photo-workflow/1.0"}


def fetch(url: str, tries: int = 4, timeout: int = 30) -> bytes:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def get_list() -> list[dict]:
    items, page = [], 1
    while True:
        try:
            data = json.loads(fetch(f"https://picsum.photos/v2/list?page={page}&limit=100"))
        except Exception as e:  # noqa: BLE001
            print("list page", page, "failed:", e)
            break
        if not data:
            break
        items += data
        page += 1
    return items


def thumb_stats(path: str) -> dict:
    im = Image.open(path).convert("RGB")
    a = np.asarray(im, dtype=np.float32) / 255.0
    luma = a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mx, mn = a.max(-1), a.min(-1)
    sat = np.where(mx > 1e-4, (mx - mn) / np.maximum(mx, 1e-4), 0.0)
    # hue in degrees
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    d = mx - mn + 1e-8
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    blue = ((h > 185) & (h < 250) & (sat > 0.15) & (mx > 0.15)).mean()
    green = ((h >= 65) & (h <= 165) & (sat > 0.15) & (mx > 0.10)).mean()
    warm = (((h < 55) | (h > 330)) & (sat > 0.22) & (mx > 0.30)).mean()
    gray = luma * 255
    lap = (4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1] - gray[1:-1, :-2] - gray[1:-1, 2:])
    return {
        "w": im.width, "h": im.height,
        "lum": round(float(luma.mean() * 100), 2),
        "con": round(float(luma.std() * 100), 2),
        "sat": round(float(sat.mean() * 100), 2),
        "p95": round(float(np.percentile(luma, 95) * 100), 1),
        "p05": round(float(np.percentile(luma, 5) * 100), 1),
        "blue": round(float(blue * 100), 1),
        "green": round(float(green * 100), 1),
        "warm": round(float(warm * 100), 1),
        "sharp": round(float(lap.var()), 1),
    }


def cmd_thumbs() -> None:
    os.makedirs(TH, exist_ok=True)
    items = get_list()
    print("picsum items:", len(items))
    with open(os.path.join(DS, "list.json"), "w", encoding="utf-8") as f:
        json.dump(items, f)

    # skip extremes in aspect (we need 4:5 crops) and tiny originals
    ids = []
    for it in items:
        w, h = it["width"], it["height"]
        if min(w, h) < 800:
            continue
        if max(w, h) / min(w, h) > 2.0:
            continue
        ids.append(it["id"])

    def work(pid: str):
        p = os.path.join(TH, f"{pid}.jpg")
        if not os.path.exists(p) or os.path.getsize(p) < 500:
            data = fetch(f"https://picsum.photos/id/{pid}/240")
            open(p, "wb").write(data)
        return pid

    t0 = time.time()
    with ThreadPoolExecutor(8) as ex:
        ok = 0
        for i, pid in enumerate(ex.map(lambda x: _safe(work, x), ids)):
            ok += pid is not None
            if (i + 1) % 40 == 0:
                print(f"  thumbs {i + 1}/{len(ids)}  ok={ok}  {time.time() - t0:.0f}s", flush=True)
    stats = {}
    for pid in ids:
        p = os.path.join(TH, f"{pid}.jpg")
        if os.path.exists(p) and os.path.getsize(p) > 500:
            try:
                stats[pid] = thumb_stats(p)
            except Exception as e:  # noqa: BLE001
                print("stat fail", pid, e)
    with open(os.path.join(DS, "thumb_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f)
    print("stats for", len(stats), "thumbs in", round(time.time() - t0), "s")


def _safe(fn, x):
    try:
        return fn(x)
    except Exception as e:  # noqa: BLE001
        print("  fail", x, e)
        return None


def cmd_pull() -> None:
    os.makedirs(RAW, exist_ok=True)
    sel = json.load(open(os.path.join(DS, "selected.json"), encoding="utf-8"))
    t0 = time.time()
    for i, (pid, cat) in enumerate(sel):
        p = os.path.join(RAW, f"{pid}.jpg")
        if not os.path.exists(p) or os.path.getsize(p) < 50_000:
            for attempt in range(3):
                try:
                    data = fetch(f"https://picsum.photos/id/{pid}/1200/1500", timeout=60)
                    if len(data) > 40_000:
                        open(p, "wb").write(data)
                        break
                except Exception as e:  # noqa: BLE001
                    print("  retry", pid, e)
                    time.sleep(2)
        print(f"  [{i + 1}/{len(sel)}] {pid} {cat} {os.path.getsize(p) // 1024 if os.path.exists(p) else 0}KB {time.time() - t0:.0f}s", flush=True)
    print("pulled into", RAW)


if __name__ == "__main__":
    {"thumbs": cmd_thumbs, "pull": cmd_pull}[sys.argv[1] if len(sys.argv) > 1 else "thumbs"]()
