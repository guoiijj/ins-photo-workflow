#!/usr/bin/env python
"""Build the style-target corpus: apply a classic Instagram-style 'teacher' filter
(pilgram, MIT) to our high-quality training photos, per scene class, and measure
the graded signature (mean/median of ~18 style features) we want our pipeline
to reproduce.

    python analysis/teacher_style.py

Writes dataset/teacher_targets.json  ->  {class: {feature: value, ...}}
Also writes dataset/teacher_sheets/<class>.jpg (raw | teacher) for eyeballing.
"""
from __future__ import annotations

import glob
import json
import os
import sys

import numpy as np
import pilgram
from PIL import Image, ImageFile

ImageFile.LOAD_TRUNCATED_IMAGES = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from insgrade import core  # noqa: E402

DS = os.path.join(ROOT, "dataset")
# 每个场景类用哪支「老师滤镜」：clarendon = 高对比高饱和晴天感；kelvin = 暖金；
# nashville = 冷影暖高光；lofi = 浓郁高对比；mayfair = 柔和提亮
TEACHER = {"sky": "clarendon", "green": "lofi", "golden": "kelvin", "night": "nashville", "street": "mayfair"}
FEATURES = ["contrast_sd", "sat_mean", "sat_p90", "black_p1", "mid_p50", "white_p99", "mean_lum",
            "blue_sat", "blue_val", "blue_hue", "green_sat", "green_val", "green_hue", "warm_px"]
WEIGHTS = {"contrast_sd": 2.0, "sat_mean": 1.6, "sat_p90": 0.6, "black_p1": 0.8, "mid_p50": 0.5,
           "white_p99": 0.5, "mean_lum": 0.4, "blue_sat": 1.0, "blue_val": 1.0, "blue_hue": 0.5,
           "green_sat": 1.0, "green_val": 1.0, "green_hue": 0.4, "warm_px": 0.3}
# 每个特征「差多少算 1 个误差单位」
SCALE = {"contrast_sd": 4.0, "sat_mean": 6.0, "sat_p90": 8.0, "black_p1": 2.5, "mid_p50": 5.0,
         "white_p99": 2.5, "mean_lum": 5.0, "blue_sat": 10.0, "blue_val": 8.0, "blue_hue": 6.0,
         "green_sat": 10.0, "green_val": 8.0, "green_hue": 6.0, "warm_px": 8.0}


def vec(st: dict) -> dict:
    return {k: st.get(k) for k in FEATURES if st.get(k) is not None}


def agg(rows: list[dict]) -> dict:
    out = {}
    for k in FEATURES:
        vals = [r[k] for r in rows if r.get(k) is not None]
        if vals:
            out[k] = float(np.median(vals))
    return out


def main() -> None:
    sel = dict(json.load(open(os.path.join(DS, "selected.json"))))
    out_dir = os.path.join(DS, "teacher_sheets")
    os.makedirs(out_dir, exist_ok=True)
    per_class: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(DS, "raw", "*.jpg"))):
        pid = os.path.splitext(os.path.basename(path))[0]
        cat = sel.get(pid)
        if cat is None:
            continue
        rgb, _, _ = core.prepare_photo(path, 0.8, "energy", 900)
        st_in = core.analyze(rgb)
        pil = Image.fromarray(np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8), "RGB")
        filt = getattr(pilgram, TEACHER[cat])(pil.copy()).convert("RGB")
        rgb_t = np.asarray(filt, dtype=np.float32) / 255.0
        st_t = core.analyze(rgb_t)
        d = per_class.setdefault(cat, {"raw": [], "teacher": [], "teacher_out": [], "filters": TEACHER[cat]})
        d["raw"].append(vec(st_in))
        d["teacher"].append(vec(st_t))
        im_small = filt.resize((filt.width // 2, filt.height // 2), Image.LANCZOS)
        d["teacher_out"].append((pid, im_small))

    targets = {}
    for cat, d in per_class.items():
        t = agg(d["teacher"])
        r = agg(d["raw"])
        targets[cat] = {"teacher_filter": d["filters"], "n": len(d["teacher"]), "target": t, "raw_median": r}
        print(f"\n== {cat}  ({d['filters']}, n={len(d['teacher'])})")
        print("   feature        raw → teacher")
        for k in FEATURES:
            if k in t and k in r:
                print(f"   {k:<12} {r[k]:6.1f} → {t[k]:6.1f}   (Δ {t[k] - r[k]:+.1f})")
        # contact sheet raw | teacher, first 6 photos
        tiles = []
        for pid, im_t in d["teacher_out"][:6]:
            raw = Image.open(os.path.join(DS, "raw", f"{pid}.jpg")).convert("RGB")
            # crop 4:5 like prepare_photo then resize small
            rgb, _, _ = core.prepare_photo(os.path.join(DS, "raw", f"{pid}.jpg"), 0.8, "energy", 600)
            raw_s = Image.fromarray(np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8), "RGB").resize(im_t.size, Image.LANCZOS)
            tiles.append((raw_s, im_t))
        if tiles:
            w, h = tiles[0][0].size
            sheet = Image.new("RGB", (w * len(tiles), h * 2), (10, 10, 10))
            for i, (a, b) in enumerate(tiles):
                sheet.paste(a, (i * w, 0))
                sheet.paste(b, (i * w, h))
            sheet.save(os.path.join(out_dir, f"{cat}.jpg"), quality=88)
    json.dump(targets, open(os.path.join(DS, "teacher_targets.json"), "w"), indent=1)
    print("\nsaved dataset/teacher_targets.json + sheets in dataset/teacher_sheets/")


if __name__ == "__main__":
    main()
