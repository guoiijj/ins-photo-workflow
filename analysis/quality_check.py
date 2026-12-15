"""Quality guard: clipping / crushed blacks before vs after, on refs and web samples."""
import os, sys, glob
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from insgrade import core

def clipstats(rgb):
    mx = rgb.max(-1); mn = rgb.min(-1)
    return dict(hi=float((mx >= 0.995).mean() * 100), lo=float((mx <= 0.01).mean() * 100),
                dark=float((rgb @ core.LUMA < 0.02).mean() * 100))

for folder in ["samples", "web_samples"]:
    print(f"\n== {folder}")
    for p in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "..", folder, "*"))):
        rgb, icc, _ = core.prepare_photo(p, 0.8, "energy", 1350)
        st = core.analyze(rgb)
        pn = core.detect_preset(st)
        preset = core.load_preset(pn)
        out, info = core.process_rgb(rgb, preset, 1.0, 0)
        c0, c1 = clipstats(rgb), clipstats(out)
        print(f"  {os.path.basename(p):20s} {pn:14s} x{info['strength']:.2f}  hi-clip {c0['hi']:.2f}%→{c1['hi']:.2f}%  "
              f"crushed {c0['dark']:.2f}%→{c1['dark']:.2f}%  p1 {st['black_p1']:.1f}→{core.analyze(out)['black_p1']:.1f} p99 {st['white_p99']:.1f}→{core.analyze(out)['white_p99']:.1f}")
