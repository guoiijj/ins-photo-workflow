"""Baseline 'unedited phone photo' simulation vs reference, to size the grade deltas."""
import os, glob, sys
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "analysis"))
from analyze_refs import stats as raw_stats, rgb_to_lab_approx

S = os.path.join(os.path.dirname(__file__), "..", "samples")
TMP = os.path.join(os.path.dirname(__file__), "..", "out", "_baseline_tmp.jpg")

def neutralize(path):
    """Simulate a flat, slightly hazy, less-saturated phone capture from a graded ref."""
    im = Image.open(path).convert("RGB")
    im.thumbnail((640, 640))
    a = np.asarray(im).astype(np.float32) / 255.0
    lum = a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    # contrast compress around 0.42
    a = np.clip(0.42 + (a - 0.42) * 0.80, 0, 1)
    # global desat 18%
    l2 = (a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32))[..., None]
    a = l2 + 0.80 * (a - l2)
    # haze lift: add 2.5% grey
    a = 0.025 + 0.955 * a
    out = (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)
    Image.fromarray(out).save(TMP, quality=92)
    return raw_stats(TMP)

if __name__ == "__main__":
    for p in sorted(p for ext in ("*.jpg", "*.jpeg", "*.png", "*.webp") for p in glob.glob(os.path.join(S, ext))):
        ref = raw_stats(p)
        base = neutralize(p)
        d = lambda k: round(base[k] - ref[k], 1)
        print(f"{os.path.basename(p):20s} dContrast {d('contrast_sd'):+5.1f} dSat {d('sat_mean'):+5.1f}/{d('sat_p90'):+5.1f} "
              f"dLum {d('mean_lum'):+5.1f}  base_B(h{base['blue_hue']} s{base['blue_sat']} L{base['blue_L']}) vs ref(h{ref['blue_hue']} s{ref['blue_sat']} L{ref['blue_L']})  "
              f"base_G(h{base['green_hue']} s{base['green_sat']} L{base['green_L']}) vs ref(h{ref['green_hue']} s{ref['green_sat']} L{ref['green_L']})  "
              f"b*mid base {base['mid_tint'][1]} ref {ref['mid_tint'][1]} | b*hi base {base['hi_tint'][1]} ref {ref['hi_tint'][1]}")
