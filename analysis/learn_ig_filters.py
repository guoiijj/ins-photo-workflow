#!/usr/bin/env python
"""Learn how classic Instagram-style filters actually transform photos.

Takes a batch of natural photos, runs them through the open-source pilgram
re-implementations of Instagram filters, and measures the aggregate transform
per filter: saturation / contrast gain, black & white point shifts, shadow and
highlight tinting, sky & foliage shifts. The numbers tell us how bold a
"real" social-media look is, and give us target signatures to calibrate the
INS presets against.

    python analysis/learn_ig_filters.py [--limit N]
"""
from __future__ import annotations

import glob
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFile

import pilgram

ImageFile.LOAD_TRUNCATED_IMAGES = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from insgrade import core  # noqa: E402

FILTERS = ["clarendon", "valencia", "lofi", "hudson", "mayfair", "reyes", "aden", "lark",
           "gingham", "earlybird", "nashville", "xpro2", "kelvin", "brooklyn", "moon",
           "perpetua", "rise", "slumber", "willow", "stinson", "toaster", "walden", "maven", "inkwell", "brannan"]
WEIGHTS = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def feats(a: np.ndarray) -> dict:
    """a: float RGB 0..1."""
    luma = a @ WEIGHTS
    mx, mn = a.max(-1), a.min(-1)
    sat = np.where(mx > 1e-4, (mx - mn) / np.maximum(mx, 1e-4), 0.0)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    d = mx - mn + 1e-8
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    blue = (h > 185) & (h < 250) & (sat > 0.15) & (mx > 0.15)
    green = (h >= 65) & (h <= 165) & (sat > 0.15) & (mx > 0.10)
    lo = luma <= np.percentile(luma, 20)
    hi = luma >= np.percentile(luma, 85)
    # Hasler-Suesstrunk colorfulness
    rg = r - g
    yb = 0.5 * (r + g) - b
    colorful = float(np.sqrt(rg.std() ** 2 + yb.std() ** 2) * 100 + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2) * 100)
    out = {
        "lum": float(luma.mean() * 100), "con": float(luma.std() * 100),
        "sat": float(sat.mean() * 100), "sat90": float(np.percentile(sat, 90) * 100),
        "p1": float(np.percentile(luma, 1) * 100), "p99": float(np.percentile(luma, 99) * 100),
        "colorful": colorful,
        "sh_r": float(r[lo].mean() * 100), "sh_g": float(g[lo].mean() * 100), "sh_b": float(b[lo].mean() * 100),
        "hi_r": float(r[hi].mean() * 100), "hi_g": float(g[hi].mean() * 100), "hi_b": float(b[hi].mean() * 100),
        "mid_r": float(np.median(r) * 100), "mid_g": float(np.median(g) * 100), "mid_b": float(np.median(b) * 100),
    }
    if blue.sum() > 50:
        out["b_frac"] = float(blue.mean() * 100)
        out["b_hue"] = float(np.average(h[blue], weights=sat[blue]))
        out["b_sat"] = float(sat[blue].mean() * 100)
        out["b_val"] = float(mx[blue].mean() * 100)
    if green.sum() > 50:
        out["g_frac"] = float(green.mean() * 100)
        out["g_hue"] = float(np.average(h[green], weights=sat[green]))
        out["g_sat"] = float(sat[green].mean() * 100)
        out["g_val"] = float(mx[green].mean() * 100)
    return out


def load_inputs(limit: int) -> list[str]:
    cand = []
    for pattern in ("web_samples/*.jpg", "dataset/raw/*.jpg", "samples/*.jpg"):
        cand += sorted(glob.glob(os.path.join(ROOT, pattern)))
    return cand[:limit]


def main() -> None:
    limit = 14
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    paths = load_inputs(limit)
    print(f"inputs: {len(paths)} photos")
    imgs = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        w = 480
        h = round(im.height * w / im.width)
        im = im.resize((w, h), Image.LANCZOS)
        imgs.append((os.path.basename(p), im))

    base = [feats(np.asarray(im, dtype=np.float32) / 255.0) for _, im in imgs]
    sig: dict[str, dict] = {}
    for fname in FILTERS:
        fn = getattr(pilgram, fname)
        deltas = []
        for (_, im), b in zip(imgs, base):
            out = fn(im.copy())
            o = feats(np.asarray(out.convert("RGB"), dtype=np.float32) / 255.0)
            deltas.append((b, o))

        def avg(key, which=1):
            return float(np.mean([d[which].get(key, np.nan) for d in deltas if key in d[which]]))

        def rel(key):
            vals = [(d[1][key] - d[0][key]) / max(d[0][key], 1e-6) for d in deltas if key in d[0] and key in d[1]]
            return float(np.mean(vals)) if vals else float("nan")

        sig[fname] = {
            "d_con": avg("con") - avg("con", 0), "r_con": rel("con"),
            "d_sat": avg("sat") - avg("sat", 0), "r_sat": rel("sat"),
            "d_sat90": avg("sat90") - avg("sat90", 0),
            "d_lum": avg("lum") - avg("lum", 0),
            "d_colorful": avg("colorful") - avg("colorful", 0),
            "d_p1": avg("p1") - avg("p1", 0), "d_p99": avg("p99") - avg("p99", 0),
            "d_sh_warm": (avg("sh_r") - avg("sh_b")) - (avg("sh_r", 0) - avg("sh_b", 0)),
            "d_hi_warm": (avg("hi_r") - avg("hi_b")) - (avg("hi_r", 0) - avg("hi_b", 0)),
            "d_mid_warm": (avg("mid_r") - avg("mid_b")) - (avg("mid_r", 0) - avg("mid_b", 0)),
            "d_mid_green": (avg("mid_g") - 0.5 * (avg("mid_r") + avg("mid_b"))) - (avg("mid_g", 0) - 0.5 * (avg("mid_r", 0) + avg("mid_b", 0))),
            "d_g_sat": avg("g_sat") - avg("g_sat", 0), "d_g_val": avg("g_val") - avg("g_val", 0), "d_g_hue": avg("g_hue") - avg("g_hue", 0),
            "d_b_sat": avg("b_sat") - avg("b_sat", 0), "d_b_val": avg("b_val") - avg("b_val", 0), "d_b_hue": avg("b_hue") - avg("b_hue", 0),
        }
    out_path = os.path.join(ROOT, "dataset", "ig_filter_signature.json")
    json.dump({"n_inputs": len(paths), "filters": sig}, open(out_path, "w"), indent=1)

    hdr = f"{'filter':<10}{'Δcon':>6}{'r_con':>7}{'Δsat':>6}{'r_sat':>7}{'Δsat90':>7}{'Δlum':>6}{'Δp1':>6}{'Δp99':>6}{'sh_w':>6}{'hi_w':>6}{'Δcolor':>7}{'g_sat':>6}{'g_val':>6}{'b_sat':>6}{'b_val':>6}"
    print(hdr)
    for k, v in sig.items():
        print(f"{k:<10}{v['d_con']:>6.1f}{v['r_con']*100:>6.1f}%{v['d_sat']:>6.1f}{v['r_sat']*100:>6.1f}%{v['d_sat90']:>7.1f}{v['d_lum']:>6.1f}{v['d_p1']:>6.1f}{v['d_p99']:>6.1f}{v['d_sh_warm']:>6.1f}{v['d_hi_warm']:>6.1f}{v['d_colorful']:>7.1f}{v['d_g_sat']:>6.1f}{v['d_g_val']:>6.1f}{v['d_b_sat']:>6.1f}{v['d_b_val']:>6.1f}")
    print("saved", out_path)


if __name__ == "__main__":
    main()
