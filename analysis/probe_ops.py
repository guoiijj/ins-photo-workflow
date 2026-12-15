"""Stage-by-stage attribution: which op is over-cooking saturation/contrast?"""
import os, sys, copy
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from insgrade import core

def show(tag, rgb):
    st = core.analyze(rgb)
    print(f"  {tag:22s} lum {st['mean_lum']:5.1f} con {st['contrast_sd']:4.1f} sat {st['sat_mean']:4.1f}/{st['sat_p90']:4.1f} "
          f"B(h{st['blue_hue'] and round(st['blue_hue'],1)} s{st['blue_sat'] and round(st['blue_sat'],1)} v{st['blue_val'] and round(st['blue_val'],1)}) "
          f"G(h{st['green_hue'] and round(st['green_hue'],1)} s{st['green_sat'] and round(st['green_sat'],1)} v{st['green_val'] and round(st['green_val'],1)}) "
          f"p1 {st['black_p1']:.1f} p99 {st['white_p99']:.1f}")

for name, pname in [("09_amsterdam", "day_azure"), ("04_tree_sun", "golden_autumn")]:
    p = os.path.join(os.path.dirname(__file__), "..", "samples", name + ".jpg")
    rgb, _, _ = core.prepare_photo(p, 0.8, "energy", 1350)
    preset = core.load_preset(pname)
    meta = preset["meta"]
    print(f"\n== {name} / {pname}")
    show("input", rgb)
    sel = core.selective_color(rgb, meta["selective"])
    show("selective only", sel)
    # postfx only, no auto exposure
    th = copy.deepcopy(preset["theme"]); th["exposure"]["stops"] = 0.0
    st_ops = ["white_balance", "highlight_rolloff", "lift_gamma_gain", "split_toning", "tone_curve",
              "vibrance", "halation", "vignette", "black_point", "clarity", "grain", "sharpen"]
    for keep in st_ops:
        t2 = copy.deepcopy(core.load_preset(pname)["theme"]); t2["exposure"]["stops"] = 0.0
        for k in st_ops:
            if k != keep:
                for kk in t2[k]:
                    if kk in ("strength", "amount", "luma", "chroma", "halo", "stops"):
                        t2[k][kk] = 0.0
                    elif kk == "light":
                        pass
                if k == "lift_gamma_gain":
                    t2[k] = {"lift": [0, 0, 0], "gamma": [1, 1, 1], "gain": [1, 1, 1]}
                if k == "vibrance":
                    t2[k] = {"vibrance": 0.0, "saturation": 1.0, "skin_protect": 0.5}
                if k == "split_toning":
                    t2[k]["shadow"] = [0, 0, 0]; t2[k]["highlight"] = [0, 0, 0]
        from postfx.pipeline import process as px
        o = px(rgb, t2, None, 1.0, 0)
        show(f"only {keep}", o)
