"""End-to-end validation with the adaptive-strength pipeline."""
import os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from insgrade import core

S = os.path.join(os.path.dirname(__file__), "..", "samples")

def flatten(rgb, k_contrast, k_sat, haze):
    a = np.clip(0.42 + (rgb - 0.42) * k_contrast, 0, 1)
    l2 = (a @ core.LUMA)[..., None]
    a = l2 + k_sat * (a - l2)
    a = haze + (1 - 2 * haze) * a
    return np.clip(a, 0, 1).astype(np.float32)

def line(tag, st, ref=None):
    s = f"  {tag:16s} con {st['contrast_sd']:4.1f} sat {st['sat_mean']:4.1f}/{st['sat_p90']:4.1f} lum {st['mean_lum']:4.1f} " \
        f"B(s{st['blue_sat'] and round(st['blue_sat'],1)} v{st['blue_val'] and round(st['blue_val'],1)} h{st['blue_hue'] and round(st['blue_hue'])}) " \
        f"G(s{st['green_sat'] and round(st['green_sat'],1)} v{st['green_val'] and round(st['green_val'],1)} h{st['green_hue'] and round(st['green_hue'])}) p1 {st['black_p1']:.1f} p99 {st['white_p99']:.1f}"
    print(s)

cases = [("02_tower_bridge", "day_azure"), ("09_amsterdam", "day_azure"), ("04_tree_sun", "golden_autumn"),
         ("05_park_bench", "golden_autumn"), ("08_eiffel", "night_warm"), ("03_dim_room", "night_warm"),
         ("01_stadium", "moody_rich"), ("07_wine_table", "night_warm"), ("06_color_room", "golden_autumn")]
for name, pname in cases:
    p = os.path.join(S, name + ".jpg")
    rgb_ref, _, _ = core.prepare_photo(p, 0.8, "energy", 1350)
    st_ref = core.analyze(rgb_ref)
    preset = core.load_preset(pname)
    print(f"\n{name} ({pname})  → 目标参考:")
    line("REF", st_ref)
    out_ref, info = core.process_rgb(rgb_ref, preset, 1.0, 0)
    line(f"ref→grade x{info['strength']}", core.analyze(out_ref))
    flat = flatten(rgb_ref, 0.92, 0.90, 0.008)
    st_f = core.analyze(flat)
    line("flat(0.92/0.90)", st_f)
    out_f, info = core.process_rgb(flat, preset, 1.0, 0)
    line(f"flat→grade x{info['strength']}", core.analyze(out_f))
