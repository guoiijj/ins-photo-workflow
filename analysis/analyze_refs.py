"""Measure the visual signature of the 9 reference images."""
import glob, os, sys
import numpy as np
from PIL import Image

def rgb_to_lab_approx(rgb):
    # sRGB (0..1) -> linear -> XYZ D65 -> Lab
    a = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = a @ M.T
    xyz = xyz / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    L = 116 * f[..., 1] - 16
    A = 500 * (f[..., 0] - f[..., 1])
    B = 200 * (f[..., 1] - f[..., 2])
    return L, A, B

def stats(path):
    im = Image.open(path).convert("RGB")
    W, H = im.size
    small = im.copy()
    small.thumbnail((480, 480))
    arr = np.asarray(small).astype(np.float32) / 255.0
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    p = np.percentile(lum, [0.5, 2, 5, 10, 25, 50, 75, 90, 95, 98, 99.5])
    mx = arr.max(-1); mn = arr.min(-1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    L, A, B = rgb_to_lab_approx(arr)
    # region masks by lightness
    sh = lum < 0.18
    mid = (lum >= 0.35) & (lum < 0.7)
    hi = lum >= 0.8
    def m(mask, x):
        return float(x[mask].mean()) if mask.sum() > 50 else float("nan")
    # hue families
    hsv_max = mx; hsv_min = mn; d = hsv_max - hsv_min
    hue = np.zeros_like(lum)
    nz = d > 1e-4
    rmax = nz & (mx == r); gmax = nz & (mx == g) & ~rmax; bmax = nz & ~rmax & ~gmax
    hue[rmax] = (60 * ((g[rmax] - b[rmax]) / d[rmax])) % 360
    hue[gmax] = 60 * ((b[gmax] - r[gmax]) / d[gmax]) + 120
    hue[bmax] = 60 * ((r[bmax] - g[bmax]) / d[bmax]) + 240
    sat_ok = sat > 0.12
    blue = sat_ok & (hue >= 190) & (hue <= 250)
    green = sat_ok & (hue >= 70) & (hue < 160)
    warm = sat_ok & ((hue < 55) | (hue > 330))
    return dict(
        name=os.path.basename(path), size=f"{W}x{H}", aspect=round(W / H, 3),
        lum_p=[round(float(x) * 100, 1) for x in p],
        black_lift=round(float(np.percentile(lum, 1)) * 100, 1),
        white_pt=round(float(np.percentile(lum, 99)) * 100, 1),
        mean_lum=round(float(lum.mean()) * 100, 1),
        contrast_sd=round(float(lum.std()) * 100, 1),
        sat_mean=round(float(sat.mean()) * 100, 1),
        sat_p90=round(float(np.percentile(sat, 90)) * 100, 1),
        shadow_tint=(round(m(sh, A), 1), round(m(sh, B), 1)),
        mid_tint=(round(m(mid, A), 1), round(m(mid, B), 1)),
        hi_tint=(round(m(hi, A), 1), round(m(hi, B), 1)),
        blue_px=round(float(blue.mean()) * 100, 1),
        blue_hue=round(float(np.median(hue[blue])), 1) if blue.sum() > 100 else None,
        blue_sat=round(float(m(blue, sat)) * 100, 1) if blue.sum() > 100 else None,
        blue_L=round(float(m(blue, L)), 1) if blue.sum() > 100 else None,
        green_px=round(float(green.mean()) * 100, 1),
        green_hue=round(float(np.median(hue[green])), 1) if green.sum() > 100 else None,
        green_sat=round(float(m(green, sat)) * 100, 1) if green.sum() > 100 else None,
        green_L=round(float(m(green, L)), 1) if green.sum() > 100 else None,
        warm_px=round(float(warm.mean()) * 100, 1),
    )

if __name__ == "__main__":
    paths = sorted(p for ext in ("*.jpg", "*.jpeg", "*.png", "*.webp")
                     for p in glob.glob(os.path.join(os.path.dirname(__file__), "..", "samples", ext)))
    rows = [stats(p) for p in paths]
    for r in rows:
        print(r)
    # aggregate medians
    keys = ["black_lift", "white_pt", "mean_lum", "contrast_sd", "sat_mean", "sat_p90"]
    print("\nMEDIANS:", {k: round(float(np.nanmedian([r[k] for r in rows])), 1) for k in keys})
    for k in ["shadow_tint", "mid_tint", "hi_tint"]:
        vals = np.array([[r[k][0], r[k][1]] for r in rows if not (np.isnan(r[k][0]) or np.isnan(r[k][1]))])
        print(k, "median", np.round(np.nanmedian(vals, axis=0), 1).tolist())
    for k in ["blue_hue", "blue_sat", "blue_L", "green_hue", "green_sat", "green_L"]:
        v = [r[k] for r in rows if r[k] is not None]
        print(k, "median", round(float(np.median(v)), 1) if v else None, "vals", v)
