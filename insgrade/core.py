"""insgrade.core — 修图管线核心。

颜色/影调算法来自 GitHub 开源项目 0xBeycan/postfx (MIT)：
白平衡、曝光、高光滚降、Lift/Gamma/Gain、分离色调、S 曲线、鲜艳度、
光晕、暗角、黑位、清晰度、胶片颗粒、锐化、JPEG 循环。
本模块在其前面加了：构图裁切、自动曝光、按色相的选择性调色（蓝天/绿植），
以及按场景自动选择预设。
"""
from __future__ import annotations

import copy
import hashlib
import math
import os

import numpy as np
from PIL import Image, ImageFile, ImageOps

ImageFile.LOAD_TRUNCATED_IMAGES = True  # 网络/传输截断的 JPEG 也能尽量读出来

try:  # iPhone HEIC 支持（可选）
    import pillow_heif

    pillow_heif.register_heif_opener()
    _HEIF = True
except Exception:  # pragma: no cover
    _HEIF = False

from postfx import color as pcolor
from postfx.pipeline import process as postfx_process
from postfx.pipeline import resolve_theme

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRESETS_DIR = os.path.join(HERE, "presets")

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif")
LUMA = pcolor.LUMA
RATIOS = {"4:5": 0.8, "1:1": 1.0, "3:4": 0.75, "9:16": 0.5625, "16:9": 16 / 9, "4:3": 4 / 3, "5:4": 1.25}


# ────────────────────────────── I/O ──────────────────────────────

def load_image(path: str):
    """→ (PIL RGB image, icc_profile or None). Handles EXIF rotation + HEIC."""
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    icc = im.info.get("icc_profile")
    if im.mode != "RGB":
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            im2 = im.convert("RGBA")
            bg.paste(im2, mask=im2.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
    return im, icc


def save_jpeg(rgb: np.ndarray, path: str, quality: int = 93, icc: str | None = None):
    """float [0,1] HxWx3 → JPEG（PIL 写出，支持中文路径）。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    u8 = np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    im = Image.fromarray(u8, "RGB")
    kw = dict(quality=int(quality), subsampling=1, optimize=True, progressive=True)
    if icc:
        kw["icc_profile"] = icc
    im.save(path, "JPEG", **kw)


def seed_from_name(name: str) -> int:
    return int(hashlib.sha256(os.path.basename(name).encode("utf-8")).hexdigest()[:8], 16)


def list_images(folder: str):
    return sorted(
        os.path.join(folder, f) for f in os.listdir(folder)
        if f.lower().endswith(IMAGE_EXTS) and not f.startswith(".")
    )


# ─────────────────────────── 构图 / 尺寸 ───────────────────────────

def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0 + 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _energy_map(rgb_small: np.ndarray) -> np.ndarray:
    """Sobel 边缘能量 + 中心/上半部先验，用来决定裁切窗口。"""
    import cv2

    g = rgb_small @ LUMA
    g = cv2.GaussianBlur(g.astype(np.float32), (0, 0), 1.2)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    e = np.sqrt(gx * gx + gy * gy)
    h, w = e.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    e *= 0.55 + 0.45 * np.exp(-(((xx - (w - 1) / 2) / (0.45 * w)) ** 2
                                 + ((yy - (h - 1) / 2) / (0.45 * h)) ** 2))
    return e


def _best_window(energy: np.ndarray, win_h: int, win_w: int, axis: str) -> int:
    """在能量图上滑动窗口，返回最佳起点。axis='x' 只横向移动，'y' 只纵向。"""
    import cv2

    h, w = energy.shape
    ii = cv2.integral(energy.astype(np.float32))  # (h+1, w+1)
    if axis == "x":
        max_off = w - win_w
        if max_off <= 0:
            return 0
        cands = np.unique(np.linspace(0, max_off, 41).round().astype(int))
        sums = ii[win_h, cands + win_w] - ii[0, cands + win_w] - ii[win_h, cands] + ii[0, cands]
    else:
        max_off = h - win_h
        if max_off <= 0:
            return 0
        cands = np.unique(np.linspace(0, max_off, 41).round().astype(int))
        sums = ii[cands + win_h, win_w] - ii[cands, win_w]
        # 轻微偏向上半部（主体通常在上方）
        sums = sums * (1.0 - 0.10 * (cands + win_h / 2) / h)
    return int(cands[int(np.argmax(sums))])


def crop_to_ratio(rgb: np.ndarray, ratio: float | None, mode: str = "energy") -> np.ndarray:
    """按目标宽高比裁切。mode: energy | center | top | bottom | left | right。"""
    if ratio is None:
        return rgb
    H, W = rgb.shape[:2]
    cur = W / H
    if abs(cur - ratio) < 0.002:
        return rgb
    small_long = 420
    s = min(1.0, small_long / max(H, W))
    small = rgb[:: int(max(1, round(1 / s))), :: int(max(1, round(1 / s)))]
    sh, sw = small.shape[:2]
    kx, ky = W / sw, H / sh

    if cur > ratio:  # 太宽 → 裁宽
        nw = int(round(H * ratio))
        if mode == "center":
            x0 = (W - nw) // 2
        elif mode == "left":
            x0 = 0
        elif mode == "right":
            x0 = W - nw
        else:
            win_w = max(2, int(round(nw / kx)))
            e = _energy_map(small)
            x0 = int(round(_best_window(e, sh, win_w, "x") * kx))
            x0 = int(np.clip(x0, 0, W - nw))
        return rgb[:, x0:x0 + nw]

    nh = int(round(W / ratio))
    if mode == "center":
        y0 = (H - nh) // 2
    elif mode == "top":
        y0 = 0
    elif mode == "bottom":
        y0 = H - nh
    else:
        win_h = max(2, int(round(nh / ky)))
        e = _energy_map(small)
        y0 = int(round(_best_window(e, win_h, sw, "y") * ky))
        y0 = int(np.clip(y0, 0, H - nh))
    return rgb[y0:y0 + nh, :]


def fit_size(im: Image.Image, long_edge: int, allow_upscale: bool = False) -> Image.Image:
    W, H = im.size
    scale = long_edge / max(W, H)
    if not allow_upscale:
        scale = min(scale, 1.15)
    if abs(scale - 1.0) < 0.01:
        return im
    return im.resize((max(1, round(W * scale)), max(1, round(H * scale))), Image.LANCZOS)


# ─────────────────────────── 颜色工具 ───────────────────────────

def rgb_to_hsv(rgb: np.ndarray):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    d = mx - mn
    h = np.zeros_like(mx)
    m = d > 1e-7
    rm = m & (mx == r)
    gm = m & ~rm & (mx == g)
    bm = m & ~rm & ~gm
    h[rm] = (60.0 * ((g[rm] - b[rm]) / d[rm])) % 360.0
    h[gm] = 60.0 * ((b[gm] - r[gm]) / d[gm]) + 120.0
    h[bm] = 60.0 * ((r[bm] - g[bm]) / d[bm]) + 240.0
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0.0)
    return h.astype(np.float32), s.astype(np.float32), mx.astype(np.float32)


def hsv_to_rgb(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    hh = (h % 360.0) / 60.0
    i = np.floor(hh).astype(np.int32) % 6
    f = hh - np.floor(hh)
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    r = np.choose(i, [v, q, p, p, t, v])
    g = np.choose(i, [t, v, v, q, p, p])
    b = np.choose(i, [p, p, t, v, v, q])
    return np.stack([r, g, b], axis=-1).astype(np.float32)


def selective_color(rgb: np.ndarray, cfg: dict, strength: float = 1.0) -> np.ndarray:
    """按色相选择性调色：蓝天更深更蓝、绿植更浓更暖绿、其余不动。

    strength 为 0 时不变；>1 时效果按比例加强（与 postfx 的 strength 语义一致）。
    """
    if not cfg or strength <= 0:
        return rgb
    h, s, v = rgb_to_hsv(rgb)
    for key in ("sky", "green", "warm"):
        band = cfg.get(key)
        if not band:
            continue
        lo, hi = float(band.get("lo", 185)), float(band.get("hi", 252))
        feather = float(band.get("feather", 18))
        w = _smoothstep(lo - feather, lo, h) * (1.0 - _smoothstep(hi, hi + feather, h))
        smin = float(band.get("sat_min", 0.10))
        w = w * _smoothstep(smin, smin + 0.10, s)
        vmin = float(band.get("val_min", 0.06))
        w = w * _smoothstep(vmin, vmin + 0.08, v)
        w = w.astype(np.float32)
        dh = ((float(band.get("hue", 0)) - h + 180.0) % 360.0) - 180.0
        h = h + w * (float(band.get("shift", 0.0)) * strength) * dh
        s = np.clip(s * (1.0 + w * ((float(band.get("sat", 1.0)) - 1.0) * strength)), 0.0, 1.0)
        v = np.clip(v * (1.0 + w * ((float(band.get("val", 1.0)) - 1.0) * strength)), 0.0, 1.0)
        # 回到 RGB 再算下一个色带，避免相邻色带叠加误差
        rgb = np.clip(hsv_to_rgb(h, s, v), 0.0, 1.0)
        h, s, v = rgb_to_hsv(rgb)
    return rgb.astype(np.float32)


# ─────────────────────────── 场景分析 ───────────────────────────

def analyze(rgb: np.ndarray) -> dict:
    """统计一张图（float RGB）的影调/色彩特征，用于自动选预设与验收。"""
    a = rgb
    H, W = a.shape[:2]
    step = max(1, int(round(max(H, W) / 480)))
    a = a[::step, ::step]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    lum = a @ LUMA
    mx = a.max(-1)
    mn = a.min(-1)
    d = mx - mn
    sat = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0.0)
    p = np.percentile(lum, [1, 5, 50, 95, 99])
    h, s, v = rgb_to_hsv(a)
    colored = sat > 0.12
    blue = colored & (h >= 185) & (h <= 255)
    green = colored & (h >= 60) & (h < 170)
    warm = colored & ((h < 55) | (h > 330))
    out = dict(
        width=int(W), height=int(H),
        mean_lum=float(lum.mean() * 100),
        contrast_sd=float(lum.std() * 100),
        black_p1=float(p[0] * 100), black_p5=float(p[1] * 100),
        mid_p50=float(p[2] * 100), white_p95=float(p[3] * 100), white_p99=float(p[4] * 100),
        sat_mean=float(sat.mean() * 100), sat_p90=float(np.percentile(sat, 90) * 100),
        blue_px=float(blue.mean() * 100), green_px=float(green.mean() * 100), warm_px=float(warm.mean() * 100),
        blue_hue=float(np.median(h[blue])) if blue.sum() > 80 else None,
        blue_sat=float(s[blue].mean() * 100) if blue.sum() > 80 else None,
        blue_val=float(v[blue].mean() * 100) if blue.sum() > 80 else None,
        green_hue=float(np.median(h[green])) if green.sum() > 80 else None,
        green_sat=float(s[green].mean() * 100) if green.sum() > 80 else None,
        green_val=float(v[green].mean() * 100) if green.sum() > 80 else None,
    )
    return out


def detect_preset(st: dict) -> str:
    """按统计特征选预设。规则来自对 9 张参考图的测量与归类。"""
    lum, warm, sky, green = st["mean_lum"], st["warm_px"], st["blue_px"], st["green_px"]
    if lum < 13:
        return "night_warm"
    if lum < 26:  # 低光
        if green > 28 and warm < 25:            # 绿色为主的球场/舞台
            return "moody_rich"
        if green >= 18 and warm >= 35:          # 暗背景 + 暖光 + 大片绿植 = 逆光秋景
            return "golden_autumn"
        return "night_warm"
    if lum < 33 and warm > 50 and sky >= 15:   # 蓝调时刻：暗 + 暖灯 + 有天空
        return "night_warm"
    if warm > 36 and sky < 32 and green < 48:  # 黄金时刻 / 暖色室内 / 秋景
        return "golden_autumn"
    return "day_azure"


# ─────────────────────────── 预设加载 ───────────────────────────

_PRESET_CACHE: dict[str, dict] = {}


def list_presets() -> list[dict]:
    out = []
    for fn in sorted(os.listdir(PRESETS_DIR)):
        if fn.endswith((".yaml", ".yml")):
            p = load_preset(os.path.join(PRESETS_DIR, fn))
            out.append(dict(name=p["name"], label=p["meta"].get("label", p["name"]),
                            tagline=p["meta"].get("tagline", ""), when=p["meta"].get("when", ""),
                            path=os.path.join(PRESETS_DIR, fn)))
    return out


def load_preset(name_or_path: str) -> dict:
    """加载 presets/*.yaml。name 可以是 name、文件名（不含扩展名）或路径。"""
    import yaml

    path = name_or_path
    if not os.path.isfile(path):
        cand = os.path.join(PRESETS_DIR, name_or_path + ".yaml")
        if not os.path.isfile(cand):
            cands = [f for f in os.listdir(PRESETS_DIR) if f.endswith((".yaml", ".yml"))]
            hits = [f for f in cands if load_preview_name(os.path.join(PRESETS_DIR, f)) == name_or_path]
            if not hits:
                raise FileNotFoundError(f"未知预设 {name_or_path!r}，可用: {[p['name'] for p in list_presets()]}")
            cand = os.path.join(PRESETS_DIR, hits[0])
        path = cand
    if path in _PRESET_CACHE:
        return _PRESET_CACHE[path]
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    ops = copy.deepcopy(raw.get("postfx", {}))
    theme = resolve_theme(ops)  # 深合并 DEFAULTS、校验未知键
    theme["name"] = raw.get("name", os.path.splitext(os.path.basename(path))[0])
    theme["description"] = raw.get("description", raw.get("tagline", ""))
    preset = dict(name=theme["name"], meta=raw, theme=theme, path=path)
    _PRESET_CACHE[path] = preset
    return preset


def load_preview_name(path: str) -> str:
    import yaml

    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    return raw.get("name", os.path.splitext(os.path.basename(path))[0])


# ─────────────────────────── 主处理 ───────────────────────────

def auto_exposure_stops(rgb: np.ndarray, cfg: dict) -> float:
    """只救明显欠曝/过曝的照片，不动曝光正常的图（避免把刻意的暗调拉亮）。

    cfg: {lift_below, lift_to, max_lift, pull_above, pull_to, max_pull}，数值为 sRGB 的 p95 亮度。
    """
    if not cfg:
        return 0.0
    lin = pcolor.srgb_to_linear(rgb)
    lum = lin @ LUMA
    p95 = float(np.percentile(lum, 95))
    p95_srgb = float(pcolor.linear_to_srgb(np.array([p95], dtype=np.float32))[0])
    stops = 0.0
    lb = cfg.get("lift_below")
    if lb is not None and p95_srgb < float(lb):
        to_srgb = float(cfg.get("lift_to", float(lb) + 0.10))
        to_lin = float(pcolor.srgb_to_linear(np.array([to_srgb], dtype=np.float32))[0])
        stops = min(math.log2(max(to_lin, 1e-4) / max(p95, 1e-4)), float(cfg.get("max_lift", 0.4)))
    pa = cfg.get("pull_above")
    if pa is not None and p95_srgb > float(pa):
        to_srgb = float(cfg.get("pull_to", float(pa) - 0.03))
        to_lin = float(pcolor.srgb_to_linear(np.array([to_srgb], dtype=np.float32))[0])
        stops = -min(math.log2(max(p95, 1e-4) / max(to_lin, 1e-4)), float(cfg.get("max_pull", 0.25)))
    return float(np.clip(stops, -1.0, 1.0))


def auto_strength_scale(st: dict, preset: dict) -> float:
    """照片本身已经够「浓」时自动收一点力，避免把已经调过的图推过头。

    punch = 0.65*(饱和度/目标) + 0.35*(对比度/目标)。punch≤0.80 → 满力 1.0；
    punch≥0.85 → 0.50 力；中间线性过渡。（参考图本身 punch≈0.7–1.0，会收到 0.5–1.0）
    """
    tg = preset["meta"].get("targets")
    if not tg:
        return 1.0
    r_con = st["contrast_sd"] / float(tg.get("contrast", 20.0))
    r_sat = st["sat_mean"] / float(tg.get("sat", 40.0))
    punch = 0.65 * r_sat + 0.35 * r_con  # 饱和为主、对比为辅（高对比低饱和的图不该被收力）
    if punch <= 0.80:
        scale = 1.0
    elif punch >= 0.85:
        scale = 0.50
    else:
        scale = 1.0 - 0.50 * (punch - 0.80) / 0.05
    return float(round(scale, 3))


def process_rgb(rgb: np.ndarray, preset: dict, strength: float = 1.0, seed: int = 0,
                auto_exposure: bool = True, selective: bool = True,
                auto_strength: bool = True) -> tuple[np.ndarray, dict]:
    """核心：自动曝光 → 自动力度 → 选择性调色 → postfx 影调/胶片处理。返回 (float RGB, info)。"""
    theme = copy.deepcopy(preset["theme"])
    meta = preset["meta"]
    info = {}
    if auto_exposure and meta.get("auto_exposure"):
        stops = auto_exposure_stops(rgb, meta["auto_exposure"])
        theme["exposure"]["stops"] = float(np.clip(theme["exposure"]["stops"] + stops, -4.0, 4.0))
        info["auto_stops"] = round(stops, 2)
    scale = auto_strength_scale(analyze(rgb), preset) if auto_strength else 1.0
    eff = float(strength) * scale
    info["auto_scale"] = scale
    info["strength"] = round(eff, 3)
    if eff <= 0:
        return rgb.astype(np.float32), info
    x = rgb
    if selective and meta.get("selective"):
        x = selective_color(x, meta["selective"], eff)
    out = postfx_process(x.astype(np.float32), theme, condition=None, strength=eff, seed=int(seed))
    return np.clip(out, 0.0, 1.0).astype(np.float32), info


def prepare_photo(path: str, ratio: float | None, crop_mode: str = "energy",
                  long_edge: int = 1350, allow_upscale: bool = False):
    """读图 → 裁切到目标比例 → 缩放到长边（先裁后缩，保证 --long 就是成片长边）。返回 (float RGB, icc, PIL 原图)"""
    im, icc = load_image(path)
    rgb = np.asarray(im, dtype=np.float32) / 255.0
    rgb = np.ascontiguousarray(crop_to_ratio(rgb, ratio, crop_mode))
    h, w = rgb.shape[:2]
    scale = long_edge / max(h, w)
    if not allow_upscale:
        scale = min(scale, 1.15)
    if abs(scale - 1.0) >= 0.002:
        u8 = np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
        im2 = Image.fromarray(u8, "RGB").resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        rgb = np.asarray(im2, dtype=np.float32) / 255.0
    return np.ascontiguousarray(rgb), icc, im
