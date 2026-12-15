"""Evaluate stock postfx themes against the reference stats (objective check)."""
import os, sys, itertools
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "analysis"))
from analyze_refs import stats as raw_stats  # noqa
from postfx import imgio, theme as ptheme
from postfx.condition import get_condition
from postfx.pipeline import process
from postfx.theme import list_themes

S = os.path.join(os.path.dirname(__file__), "..", "samples")
TMP = os.path.join(os.path.dirname(__file__), "..", "out", "_eval_tmp.png")

def stat_arr(arr):
    Image.fromarray(arr).save(TMP)
    return raw_stats(TMP)

def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0

samples = {"09_amsterdam": "09_amsterdam.jpg", "02_tower": "02_tower_bridge.jpg", "03_dim": "03_dim_room.jpg"}
themes = sys.argv[1:] or ["06_superia_xtra", "04_ektar_100", "07_punchy_social", "14_golden_warm", "12_dark_moody", "05_golden_hour", "07_kodachrome_64", "05_cinestill_800t", "11_bright_airy"]
for sname, f in samples.items():
    ref = raw_stats(os.path.join(S, f))
    print(f"\n== {sname} REF: contrast {ref['contrast_sd']} sat {ref['sat_mean']}/{ref['sat_p90']} "
          f"blue(h{ref['blue_hue']} s{ref['blue_sat']} L{ref['blue_L']}) "
          f"green(h{ref['green_hue']} s{ref['green_sat']} L{ref['green_L']}) lum {ref['mean_lum']} "
          f"b* mid {ref['mid_tint'][1]} hi {ref['hi_tint'][1]} p1/p99 {ref['black_lift']}/{ref['white_pt']}")
    rgb = load_rgb(os.path.join(S, f))
    for tname in themes:
        t = ptheme.load_theme(tname)
        out = process(rgb, t, get_condition("neutral"), 1.0, 0)
        st = stat_arr((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8))
        print(f"  {tname:24s} c{st['contrast_sd']:5.1f} sat {st['sat_mean']:4.1f}/{st['sat_p90']:4.1f} "
              f"B(h{st['blue_hue']} s{st['blue_sat']} L{st['blue_L']}) "
              f"G(h{st['green_hue']} s{st['green_sat']} L{st['green_L']}) lum {st['mean_lum']:4.1f} "
              f"b* {st['mid_tint'][1]}/{st['hi_tint'][1]} p {st['black_lift']}/{st['white_pt']}")
