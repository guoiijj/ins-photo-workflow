#!/usr/bin/env python
"""Train the INS presets on the high-quality photo dataset (calibration by coordinate descent).

Data
----
dataset/raw/*.jpg   38 high-quality 4:5 photos from Lorem Picsum (Unsplash), picked by
                    thumbnail stats across 5 scenes (sky / green / golden / night / street).
analysis/learn_ig_filters.py   measured what classic Instagram-style filters do to normal
                    photos: saturation +27~64% relative, contrast +14~32%, deeper blacks.
                    That "boldness norm" sets the delta we train for.

Objective (per training photo, relative = obvious effect that adapts to the photo)
    sat_mean      x1.26~1.30
    contrast_sd   x1.16~1.20
    blue_sat      x1.15~1.22   blue_val x0.92~0.95  (sky deeper/bluer)
    green_sat     x1.15~1.24   green_val x0.82~0.90 (foliage richer/darker)
    + guardrails: highlight clipping, crushed blacks, whites near 99, sat_p90 <= 98.5

    python analysis/train_look.py            # dry run: print learned params + ratios
    python analysis/train_look.py --write    # write presets/*.yaml
"""
from __future__ import annotations

import copy
import glob
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFile

ImageFile.LOAD_TRUNCATED_IMAGES = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from insgrade import core  # noqa: E402

# 每类预设的「明显度」目标（输出/输入的相对变化）
TARGETS = {
    "day_azure":     dict(sat=1.30, con=1.20, blue_sat=1.22, blue_val=0.93, green_sat=1.24, green_val=0.87),
    "golden_autumn": dict(sat=1.28, con=1.18, blue_sat=1.15, blue_val=0.92, green_sat=1.24, green_val=0.82),
    "night_warm":    dict(sat=1.26, con=1.16, blue_sat=1.22, blue_val=0.95, green_sat=1.15, green_val=0.90),
    "moody_rich":    dict(sat=1.30, con=1.18, blue_sat=1.22, blue_val=0.93, green_sat=1.24, green_val=0.88),
}
W_ERR = dict(sat=2.2, con=1.8, blue_sat=1.2, blue_val=0.8, green_sat=1.2, green_val=0.8)
TOL = dict(sat=0.08, con=0.07, blue_sat=0.08, blue_val=0.05, green_sat=0.08, green_val=0.05)

IMG_W = 300     # training resolution (4:5 -> 300x375)
MAX_IMGS = 8    # per preset


# ─────────────────────────── features ───────────────────────────
def feats(rgb: np.ndarray) -> dict:
    st = core.analyze(rgb)
    clip = float(((rgb.max(-1) >= 0.985)).mean() * 100)
    st["clip"] = clip
    return st


# ─────────────────────────── eval workers ───────────────────────────
def _init_pool(items):
    global _POOL_ITEMS, _POOL_IN
    _POOL_ITEMS = items
    _POOL_IN = {pn: [feats(rgb) for _, rgb in lst] for pn, lst in items.items()}


def _eval_task(task):
    pn, preset, idxs = task
    lst = _POOL_ITEMS[pn]
    res_list = []
    for i in idxs:
        res, _ = core.process_rgb(lst[i][1], preset, 1.0, 11 + i, auto_exposure=False, auto_strength=False)
        res_list.append((i, feats(res)))
    return res_list


_POOL_ITEMS = None
_POOL_IN = None


def score(pn: str, preset: dict, t: dict, pool=None) -> tuple[float, list[dict]]:
    n = len(_POOL_ITEMS[pn])
    k = min(4, n)
    parts = [list(range(j, n, k)) for j in range(k)]
    results = []
    for r in pool.map(_eval_task, [(pn, preset, part) for part in parts if part]):
        results += r
    total, cnt = 0.0, 0
    fouts = [None] * n
    for i, fo in results:
        fi = _POOL_IN[pn][i]
        fouts[i] = fo
        err, wsum = 0.0, 0.0
        err += W_ERR["sat"] * ((fo["sat_mean"] / max(fi["sat_mean"], 1.0) - t["sat"]) / TOL["sat"]) ** 2
        err += W_ERR["con"] * ((fo["contrast_sd"] / max(fi["contrast_sd"], 1.0) - t["con"]) / TOL["con"]) ** 2
        wsum += W_ERR["sat"] + W_ERR["con"]
        if fo.get("blue_px", 0) >= 2.0 and fo.get("blue_sat") and fi.get("blue_sat"):
            err += W_ERR["blue_sat"] * ((fo["blue_sat"] / fi["blue_sat"] - t["blue_sat"]) / TOL["blue_sat"]) ** 2
            err += W_ERR["blue_val"] * ((fo["blue_val"] / max(fi["blue_val"], 1.0) - t["blue_val"]) / TOL["blue_val"]) ** 2
            wsum += W_ERR["blue_sat"] + W_ERR["blue_val"]
        if fo.get("green_px", 0) >= 2.0 and fo.get("green_sat") and fi.get("green_sat"):
            err += W_ERR["green_sat"] * ((fo["green_sat"] / fi["green_sat"] - t["green_sat"]) / TOL["green_sat"]) ** 2
            err += W_ERR["green_val"] * ((fo["green_val"] / max(fi["green_val"], 1.0) - t["green_val"]) / TOL["green_val"]) ** 2
            wsum += W_ERR["green_sat"] + W_ERR["green_val"]
        ok = err / wsum
        # guardrails
        ok += 1.5 * (max(0.0, fo["clip"] - fi["clip"] - 1.2) / 0.6) ** 2
        ok += 0.6 * (max(0.0, fo["sat_p90"] - 98.5) / 1.0) ** 2
        ok += 0.6 * (max(0.0, fo["white_p99"] - 99.0) / 1.0) ** 2
        if fo["black_p1"] < fi["black_p1"] * 0.40 - 0.6:
            ok += 0.4
        if fo["mean_lum"] < fi["mean_lum"] * 0.72:
            ok += 0.3
        total += ok
        cnt += 1
    return (total / max(cnt, 1)), fouts


# ─────────────────────────── knobs ───────────────────────────
def knob_grid(name: str, preset: dict) -> list[tuple[str, list]]:
    if name == "day_azure":
        temp = [0.008, 0.014, 0.020, 0.026]
        stops = [-0.14, -0.10, -0.06, -0.02, 0.02]
    elif name == "golden_autumn":
        temp = [0.010, 0.016, 0.022, 0.028]
        stops = [-0.14, -0.10, -0.06, -0.02, 0.02]
    elif name == "night_warm":
        temp = [0.016, 0.022, 0.028, 0.034]
        stops = [-0.08, -0.04, 0.0, 0.04]
    else:  # moody_rich
        temp = [-0.006, 0.0, 0.006, 0.012]
        stops = [-0.12, -0.08, -0.04, 0.0]
    return [
        ("sky.sat", [1.05, 1.20, 1.35, 1.50, 1.65, 1.80]),
        ("sky.val", [0.84, 0.88, 0.92, 0.96, 1.0]),
        ("green.sat", [1.05, 1.20, 1.35, 1.50, 1.65]),
        ("green.val", [0.82, 0.86, 0.90, 0.95, 1.0]),
        ("vibrance.vibrance", [0.06, 0.12, 0.18, 0.24, 0.30, 0.36]),
        ("vibrance.saturation", [1.0, 1.05, 1.10, 1.15, 1.20]),
        ("tone_curve.strength", [0.28, 0.36, 0.44, 0.52, 0.60]),
        ("white_balance.temp", temp),
        ("exposure.stops", stops),
        ("split_toning.strength", [0.26, 0.32, 0.38]),
        ("clarity.amount", [0.14, 0.18, 0.22]),
        ("vignette.strength", [0.08, 0.10, 0.12]),
        ("highlight_rolloff.strength", [0.34, 0.42, 0.50]),
        ("halation.strength", [0.24, 0.32, 0.40]),
        ("grain.luma", [0.014, 0.018, 0.022]),
    ]


def get_param(preset: dict, path: str) -> float:
    a, b = path.split(".")
    if a in ("sky", "green"):
        return float(preset["meta"]["selective"][a][b])
    th = preset["theme"]
    if a == "vibrance":
        return float(th["vibrance"][b])
    if a == "white_balance":
        return float(th["white_balance"][b])
    if a in ("exposure", "tone_curve", "clarity", "vignette", "highlight_rolloff", "halation", "grain", "split_toning"):
        return float(th[a][b])
    raise KeyError(path)


def set_param(preset: dict, path: str, val: float) -> None:
    a, b = path.split(".")
    if a in ("sky", "green"):
        preset["meta"]["selective"][a][b] = float(val)
    elif a in ("exposure", "tone_curve", "clarity", "vignette", "highlight_rolloff", "halation", "grain",
               "split_toning", "vibrance", "white_balance"):
        preset["theme"][a][b] = float(val)
    else:
        raise KeyError(path)


def optimize(name: str, preset: dict, target: dict, pool) -> tuple[dict, float, float]:
    best = copy.deepcopy(preset)
    best_score, _ = score(name, best, target, pool)
    start = best_score
    for sweep in range(2):
        improved = False
        for path, grid in knob_grid(name, preset):
            cur = get_param(best, path)
            cand_best, cand_best_s = cur, best_score
            for v in grid:
                if abs(v - cur) < 1e-9:
                    continue
                trial = copy.deepcopy(best)
                set_param(trial, path, v)
                s, _ = score(name, trial, target, pool)
                if s < cand_best_s - 1e-4:
                    cand_best, cand_best_s = v, s
            if cand_best != cur:
                set_param(best, path, cand_best)
                best_score = cand_best_s
                improved = True
        print(f"    sweep {sweep + 1}: score {best_score:.3f} (improved={improved})", flush=True)
        if not improved:
            break
    return best, start, best_score


META_TARGETS = {  # 写进 yaml 的 targets（给 auto_strength 判定「已经够浓」用）
    "day_azure": {"contrast": 25.0, "sat": 50.0},
    "golden_autumn": {"contrast": 28.0, "sat": 46.0},
    "night_warm": {"contrast": 21.0, "sat": 46.0},
    "moody_rich": {"contrast": 17.5, "sat": 56.0},
}


def ratios(fins: list[dict], fouts: list[dict]) -> dict:
    """mean(out/in) for the style features (only images where the band exists)."""
    out = {}
    for k_in, k_out, name in (("sat_mean", "sat_mean", "sat"), ("contrast_sd", "contrast_sd", "con"),
                              ("blue_sat", "blue_sat", "blue_sat"), ("blue_val", "blue_val", "blue_val"),
                              ("green_sat", "green_sat", "green_sat"), ("green_val", "green_val", "green_val")):
        vals = []
        for fi, fo in zip(fins, fouts):
            if fo is None:
                continue
            if fi.get(k_in) in (None, 0) or fo.get(k_out) in (None, 0):
                continue
            if name.startswith("blue") and fi.get("blue_px", 0) < 2.0:
                continue
            if name.startswith("green") and fi.get("green_px", 0) < 2.0:
                continue
            vals.append(fo[k_out] / fi[k_in])
        out[name] = float(np.mean(vals)) if vals else float("nan")
    return out


def main() -> None:
    write = "--write" in sys.argv
    items = {}
    for p in sorted(glob.glob(os.path.join(ROOT, "dataset", "raw", "*.jpg"))):
        rgb, _, _ = core.prepare_photo(p, 0.8, "energy", IMG_W * 5 // 4)
        st = core.analyze(rgb)
        pn = core.detect_preset(st)
        items.setdefault(pn, []).append((os.path.basename(p), rgb.astype(np.float32)))
    for pn, lst in items.items():
        if len(lst) > MAX_IMGS:
            idx = np.linspace(0, len(lst) - 1, MAX_IMGS).round().astype(int)
            items[pn] = [lst[i] for i in idx]
    print("training photos per preset:", {k: len(v) for k, v in items.items()})
    _init_pool(items)  # main-process copy of inputs for scoring

    import multiprocessing as mp
    ctx = mp.get_context("spawn")
    summary = {}
    with ctx.Pool(4, initializer=_init_pool, initargs=(items,)) as pool:
        for pn in ("day_azure", "golden_autumn", "night_warm", "moody_rich"):
            if pn not in items or pn not in TARGETS:
                print(f"\nskip {pn}: no training photos")
                continue
            t = TARGETS[pn]
            path = os.path.join(ROOT, "presets", f"{pn}.yaml")
            preset = core.load_preset(path)
            print(f"\n== {pn}: {len(items[pn])} photos -> {[n for n, _ in items[pn]]}")
            print("   target ratios:", t)
            tuned, s0, s1 = optimize(pn, preset, t, pool)
            _, f_before = score(pn, preset, t, pool)
            _, f_after = score(pn, tuned, t, pool)
            fins = _POOL_IN[pn]
            rb, ra = ratios(fins, f_before), ratios(fins, f_after)
            print("   ratios  before -> after  (target)")
            for k in ("sat", "con", "blue_sat", "blue_val", "green_sat", "green_val"):
                print(f"     {k:<10} {rb[k]:5.2f} -> {ra[k]:5.2f}   ({t.get(k)}")
            for k in ("sat_mean", "contrast_sd", "black_p1", "white_p99", "sat_p90", "clip"):
                b = [f[k] for f in f_before if f.get(k) is not None]
                a = [f[k] for f in f_after if f.get(k) is not None]
                print(f"     {k:<11} mean {np.mean(b):6.2f} -> {np.mean(a):6.2f}")
            print("   score", round(s0, 3), "->", round(s1, 3))
            diff = {pp: (get_param(preset, pp), get_param(tuned, pp)) for pp, _ in knob_grid(pn, preset)
                    if abs(get_param(preset, pp) - get_param(tuned, pp)) > 1e-9}
            print("   knob changes:", {k: f"{a}→{b}" for k, (a, b) in diff.items()})
            summary[pn] = {"score_before": round(s0, 3), "score_after": round(s1, 3),
                           "ratios_before": {k: round(v, 3) for k, v in rb.items()},
                           "ratios_after": {k: round(v, 3) for k, v in ra.items()},
                           "changes": {k: [a, b] for k, (a, b) in diff.items()}}
            if write:
                tuned["meta"]["targets"] = dict(META_TARGETS[pn])
                _write_yaml(path, tuned)
                print("   wrote", os.path.relpath(path, ROOT))
    os.makedirs(os.path.join(ROOT, "dataset"), exist_ok=True)
    json.dump(summary, open(os.path.join(ROOT, "dataset", "train_summary.json"), "w"), indent=1, ensure_ascii=False)


def _fmt(v) -> str:
    if isinstance(v, float):
        return repr(round(v, 5))
    return str(v)


def _write_yaml(path: str, preset: dict) -> None:
    """Rewrite presets/<name>.yaml keeping the header comment."""
    lines = open(path, encoding="utf-8").read().splitlines()
    head = []
    for l in lines:
        if l.startswith("#"):
            head.append(l)
        else:
            break
    meta = preset["meta"]
    th = preset["theme"]
    sel = meta["selective"]
    out = head + [
        f"name: {preset['name']}",
        f"label: {meta.get('label', '')}",
        f"tagline: {meta.get('tagline', '')}",
        f"when: {meta.get('when', '')}",
        "targets: { contrast: %s, sat: %s }" % (round(meta["targets"]["contrast"], 1), round(meta["targets"]["sat"], 1)),
    ]
    if meta.get("fit"):
        out.append("fit: " + _flow(meta["fit"]))
    out += [
        "auto_exposure: " + _flow(meta.get("auto_exposure") or {}),
        "selective:",
    ]
    for band in ("sky", "green"):
        if sel.get(band):
            out.append(f"  {band}: " + _flow(sel[band]))
    out.append("postfx:")
    for k in ("white_balance", "exposure", "highlight_rolloff", "lift_gamma_gain", "split_toning", "tone_curve",
              "vibrance", "halation", "distortion", "chromatic_aberration", "vignette", "black_point", "clarity",
              "grain", "sharpen", "jpeg"):
        v = th.get(k)
        if v is None:
            continue
        if isinstance(v, dict) and len(v) > 2 and any(isinstance(x, (list, tuple)) for x in v.values()):
            out.append(f"  {k}:")
            for kk, vv in v.items():
                out.append(f"    {kk}: " + _flow_val(vv))
        else:
            out.append(f"  {k}: " + _flow(v))
    open(path, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")


def _flow_val(v) -> str:
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_num(x) for x in v) + "]"
    return _num(v)


def _num(x) -> str:
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if isinstance(x, float):
        s = f"{x:.4f}".rstrip("0").rstrip(".")
        return s if s not in ("-0", "") else "0"
    return str(x)


def _flow(d: dict) -> str:
    return "{" + ", ".join(f"{k}: {_flow_val(v)}" for k, v in d.items()) + "}"


if __name__ == "__main__":
    main()
