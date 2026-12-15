#!/usr/bin/env python
"""Evaluate trial presets on the training photos (fast iteration harness).

    python analysis/try_preset.py analysis/trials.json

trials.json: [{"label": "...", "base": "day_azure", "set": {"vibrance.vibrance": 0.2, ...}}]
Prints per-trial: mean ratios out/in for sat / contrast / blue / green, mean stats,
clip & black-crush, and the count of photos in the preset's training bucket.
"""
from __future__ import annotations

import copy
import glob
import json
import os
import sys

import numpy as np
from PIL import ImageFile

ImageFile.LOAD_TRUNCATED_IMAGES = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from insgrade import core  # noqa: E402

IMG_W = 300


def load_dataset():
    items = {}
    for p in sorted(glob.glob(os.path.join(ROOT, "dataset", "raw", "*.jpg"))):
        rgb, _, _ = core.prepare_photo(p, 0.8, "energy", IMG_W * 5 // 4)
        st = core.analyze(rgb)
        pn = core.detect_preset(st)
        items.setdefault(pn, []).append((os.path.basename(p), rgb.astype(np.float32), st))
    return items


def setp(preset, path, val):
    a, b = path.split(".")
    if a in ("sky", "green"):
        preset["meta"]["selective"][a][b] = float(val)
    else:
        preset["theme"][a][b] = float(val)


def run(preset, group):
    rows = []
    for name, rgb, st in group:
        out, _ = core.process_rgb(rgb, preset, 1.0, 11, auto_exposure=False, auto_strength=False)
        so = core.analyze(out)
        so["clip"] = float((out.max(-1) >= 0.985).mean() * 100)
        st2 = dict(st)
        st2["clip"] = float((rgb.max(-1) >= 0.985).mean() * 100)
        rows.append((name, st2, so))
    return rows


def summarize(rows):
    def mean_ratio(k):
        vals = []
        for _, a, b in rows:
            if a.get(k) in (None, 0) or b.get(k) is None:
                continue
            if k == "blue_sat" and a.get("blue_px", 0) < 2:
                continue
            if k == "green_sat" and a.get("green_px", 0) < 2:
                continue
            vals.append(b[k] / a[k])
        return float(np.mean(vals)) if vals else float("nan")

    def mean(k):
        v = [b[k] for _, _, b in rows if b.get(k) is not None]
        return float(np.mean(v)) if v else float("nan")

    def mean_in(k):
        v = [a[k] for _, a, _ in rows if a.get(k) is not None]
        return float(np.mean(v)) if v else float("nan")

    return dict(sat=mean_ratio("sat_mean"), con=mean_ratio("contrast_sd"),
                blue_sat=mean_ratio("blue_sat"), blue_val=mean_ratio("blue_val"),
                green_sat=mean_ratio("green_sat"), green_val=mean_ratio("green_val"),
                sat_mean=mean("sat_mean"), sat_in=mean_in("sat_mean"),
                contrast=mean("contrast_sd"), con_in=mean_in("contrast_sd"),
                p1=mean("black_p1"), p99=mean("white_p99"), p90=mean("sat_p90"),
                clip=mean("clip"), clip_in=mean_in("clip"), lum=mean("mean_lum"), lum_in=mean_in("mean_lum"))


def main():
    trials = json.load(open(sys.argv[1], encoding="utf-8"))
    items = load_dataset()
    print("bucket sizes:", {k: len(v) for k, v in items.items()})
    cache: dict[str, dict] = {}
    for t in trials:
        base = t["base"]
        if base not in cache:
            cache[base] = core.load_preset(os.path.join(ROOT, "presets", f"{base}.yaml"))
        preset = copy.deepcopy(cache[base])
        for k, v in (t.get("set") or {}).items():
            setp(preset, k, v)
        group = items.get(base, [])
        if not group:
            print(f"{t.get('label', ''):<28} (no training photos for {base})")
            continue
        rows = run(preset, group)
        s = summarize(rows)
        print(f"{t.get('label', base):<28} sat ×{s['sat']:.2f} ({s['sat_in']:.1f}→{s['sat_mean']:.1f})  con ×{s['con']:.2f} ({s['con_in']:.1f}→{s['contrast']:.1f})  "
              f"B_s ×{s['blue_sat']:.2f} B_v ×{s['blue_val']:.2f}  G_s ×{s['green_sat']:.2f} G_v ×{s['green_val']:.2f}  "
              f"p1 {s['p1']:.1f} p99 {s['p99']:.1f} p90 {s['p90']:.1f} clip {s['clip_in']:.1f}→{s['clip']:.1f} lum {s['lum_in']:.1f}→{s['lum']:.1f}")


if __name__ == "__main__":
    main()
