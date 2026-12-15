"""Run the pipeline on the 9 reference images: check auto preset + stats drift + save outputs."""
import os, sys, glob, json
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from insgrade import core

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "samples")
OUT = os.path.join(os.path.dirname(__file__), "..", "out", "_refcheck")
os.makedirs(OUT, exist_ok=True)
ratio = core.RATIOS.get("4:5")
rows = []
for p in sorted(glob.glob(os.path.join(SAMPLES, "*.jpg"))):
    name = os.path.splitext(os.path.basename(p))[0]
    rgb, icc, _ = core.prepare_photo(p, ratio, "energy", 1350)
    st_in = core.analyze(rgb)
    pname = core.detect_preset(st_in)
    preset = core.load_preset(pname)
    out, info = core.process_rgb(rgb, preset, 1.0, core.seed_from_name(name))
    st_out = core.analyze(out)
    core.save_jpeg(out, os.path.join(OUT, f"{name}__{pname}.jpg"), 93, icc)
    core.save_jpeg(rgb, os.path.join(OUT, f"{name}__before.jpg"), 92, icc)
    rows.append(dict(name=name, preset=pname, info=info, before=st_in, after=st_out))
    b, a = st_in, st_out
    print(f"{name:18s} → {pname:14s} stops {info.get('auto_stops', 0):+.2f} | "
          f"lum {b['mean_lum']:5.1f}→{a['mean_lum']:5.1f} con {b['contrast_sd']:4.1f}→{a['contrast_sd']:4.1f} "
          f"sat {b['sat_mean']:4.1f}→{a['sat_mean']:4.1f} p90 {b['sat_p90']:4.1f}→{a['sat_p90']:4.1f} | "
          f"B {b['blue_hue']}→{a['blue_hue']} s{b['blue_sat']}→{a['blue_sat']} v{b['blue_val']}→{a['blue_val']} | "
          f"G {b['green_hue']}→{a['green_hue']} s{b['green_sat']}→{a['green_sat']} v{b['green_val']}→{a['green_val']} | "
          f"p1 {b['black_p1']}→{a['black_p1']} p99 {b['white_p99']}→{a['white_p99']}")
json.dump(rows, open(os.path.join(OUT, "stats.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
