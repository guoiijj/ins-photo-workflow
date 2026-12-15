"""How much grade strength is needed to bring a mildly-flattened photo back to the reference look?"""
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

for name, pname in [("02_tower_bridge", "day_azure"), ("09_amsterdam", "day_azure"), ("04_tree_sun", "golden_autumn"),
                    ("08_eiffel", "night_warm"), ("01_stadium", "moody_rich")]:
    p = os.path.join(S, name + ".jpg")
    rgb_ref, _, _ = core.prepare_photo(p, 0.8, "energy", 1350)
    st_ref = core.analyze(rgb_ref)
    preset = core.load_preset(pname)
    print(f"\n{name} ({pname})  REF con {st_ref['contrast_sd']:.1f} sat {st_ref['sat_mean']:.1f} p90 {st_ref['sat_p90']:.1f} "
          f"lum {st_ref['mean_lum']:.1f} B_s {st_ref['blue_sat']:.1f} B_v {st_ref['blue_val']:.1f} G_s {st_ref['green_sat']:.1f} G_v {st_ref['green_val']:.1f} p1 {st_ref['black_p1']:.1f}")
    for kc, ks, hz in [(0.92, 0.90, 0.008), (0.84, 0.82, 0.02)]:
        flat = flatten(rgb_ref, kc, ks, hz)
        st_f = core.analyze(flat)
        line = f"  flat({kc}/{ks}) con {st_f['contrast_sd']:.1f} sat {st_f['sat_mean']:.1f} p90 {st_f['sat_p90']:.1f} lum {st_f['mean_lum']:.1f} B_s {st_f['blue_sat']:.1f} B_v {st_f['blue_val']:.1f} G_s {st_f['green_sat']:.1f} G_v {st_f['green_val']:.1f} p1 {st_f['black_p1']:.1f}"
        print(line)
        for strength in (1.0, 1.5, 2.0):
            out, _ = core.process_rgb(flat, preset, strength, 0)
            st = core.analyze(out)
            print(f"    x{strength:.1f}: con {st['contrast_sd']:4.1f} sat {st['sat_mean']:4.1f} p90 {st['sat_p90']:4.1f} lum {st['mean_lum']:4.1f} "
                  f"B_s {st['blue_sat'] and round(st['blue_sat'],1)} B_v {st['blue_val'] and round(st['blue_val'],1)} "
                  f"G_s {st['green_sat'] and round(st['green_sat'],1)} G_v {st['green_val'] and round(st['green_val'],1)} p1 {st['black_p1']:.1f}")
