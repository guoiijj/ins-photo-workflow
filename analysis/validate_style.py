"""Style-transfer check: take a flattened 'unedited' version of each ref → pipeline → compare to ref stats."""
import os, sys, glob
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from insgrade import core

S = os.path.join(os.path.dirname(__file__), "..", "samples")
OUT = os.path.join(os.path.dirname(__file__), "..", "out", "_validate")
os.makedirs(OUT, exist_ok=True)

def flatten(rgb):
    """Simulate a flatter, hazier, slightly desaturated phone capture (sRGB float in → out)."""
    lum = rgb @ core.LUMA
    # pull toward a mid-grey-ish scene-linear average, keep some of the original
    a = np.clip(0.42 + (rgb - 0.42) * 0.80, 0, 1)
    l2 = (a @ core.LUMA)[..., None]
    a = l2 + 0.80 * (a - l2)
    a = 0.025 + 0.955 * a
    return a.astype(np.float32)

rows = []
for p in sorted(glob.glob(os.path.join(S, "*.jpg"))):
    name = os.path.splitext(os.path.basename(p))[0]
    rgb_ref, icc, _ = core.prepare_photo(p, 0.8, "energy", 1350)
    st_ref = core.analyze(rgb_ref)
    pname_ref = core.detect_preset(st_ref)
    flat = flatten(rgb_ref)
    st_flat = core.analyze(flat)
    pname = core.detect_preset(st_flat)
    preset = core.load_preset(pname_ref)  # use the ref's own preset so we measure grade strength
    out, info = core.process_rgb(flat, preset, 1.0, core.seed_from_name(name))
    st_out = core.analyze(out)
    core.save_jpeg(flat, os.path.join(OUT, f"{name}_flat.jpg"), 92)
    core.save_jpeg(out, os.path.join(OUT, f"{name}_graded.jpg"), 93)
    f = lambda k: (st_flat[k] if st_flat[k] is not None else float("nan"))
    o = lambda k: (st_out[k] if st_out[k] is not None else float("nan"))
    r = lambda k: (st_ref[k] if st_ref[k] is not None else float("nan"))
    def fmt(k, nd=1):
        return f"{f(k):5.1f}→{o(k):5.1f} (ref {r(k):5.1f})"
    print(f"\n{name}  ref-preset {pname_ref} / flat-detected {pname}  stops {info.get('auto_stops',0):+.2f}")
    print(f"  contrast {fmt('contrast_sd')}   sat {fmt('sat_mean')}   p90 {fmt('sat_p90')}   lum {fmt('mean_lum')}")
    print(f"  blue  s {fmt('blue_sat')}  v {fmt('blue_val')}  h {fmt('blue_hue',0)}   green s {fmt('green_sat')} v {fmt('green_val')} h {fmt('green_hue',0)}")
    print(f"  p1 {st_flat['black_p1']:.1f}→{st_out['black_p1']:.1f} (ref {st_ref['black_p1']:.1f})  p99 {st_flat['white_p99']:.1f}→{st_out['white_p99']:.1f} (ref {st_ref['white_p99']:.1f})")
    rows.append((name, pname_ref, pname))
