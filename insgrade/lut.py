"""insgrade.lut — 把预设里的「纯色彩链路」烘焙成 .cube 3D LUT。

思路参考 GitHub homm/color-filters-reconstruction 的 hald/LUT 重建法：
给每个 RGB 格点跑一遍同样的调色（不含暗角/颗粒/锐化这类空间操作），
得到一张可在 剪映 / DaVinci / Premiere / Photoshop / Final Cut 里直接套用的 LUT。
"""
from __future__ import annotations

import copy
import os

import numpy as np

from postfx import color as pcolor
from postfx import ops as pops

from .core import seed_from_name, selective_color  # noqa: F401


def _apply_color_chain(rgb: np.ndarray, preset: dict) -> np.ndarray:
    """只含逐像素色彩操作的完整链路（与 process_rgb 的顺序一致，跳过空间类 op）。"""
    theme = preset["theme"]
    x = rgb.astype(np.float32)
    sel = preset["meta"].get("selective")
    if sel:
        x = selective_color(x, sel, 1.0)

    lin = pcolor.srgb_to_linear(x)
    wb = theme["white_balance"]
    lin = pcolor.apply_matrix(lin, pcolor.white_balance_matrix(wb["temp"], wb["tint"]))
    lin = pops.exposure(lin, theme["exposure"]["stops"])
    hr = theme["highlight_rolloff"]
    lin = pops.highlight_rolloff(lin, hr["knee"], hr["strength"])
    lgg = theme["lift_gamma_gain"]
    lin = pops.lift_gamma_gain(lin, lgg["lift"], lgg["gamma"], lgg["gain"])
    st = theme["split_toning"]
    lin = pops.split_toning(lin, st["shadow"], st["highlight"], st["strength"])
    tc = theme["tone_curve"]
    lin = pops.tone_curve(lin, tc["strength"], tc["pivot"])
    vs = theme["vibrance"]
    lin = pops.vibrance_saturation(lin, vs["vibrance"], vs["saturation"], vs.get("skin_protect", 0.5))
    out = pcolor.linear_to_srgb(lin)
    out = pops.black_point_lift(out, theme["black_point"]["lift"])
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def bake_lut(preset: dict, path: str, size: int = 33) -> str:
    """把预设烘焙成 .cube（LUT_3D_SIZE=size，RGB 格点，R 变化最快）。"""
    n = int(size)
    ax = np.linspace(0.0, 1.0, n, dtype=np.float32)
    # 标准 .cube 顺序：先 b，再 g，最后 r（r 变化最快）
    bb, gg, rr = np.meshgrid(ax, ax, ax, indexing="ij")
    grid = np.stack([rr, gg, bb], axis=-1).reshape(-1, 1, 3)
    out = _apply_color_chain(grid, preset).reshape(-1, 3)

    title = f"INSStyle {preset['name']}"
    lines = [
        f'TITLE "{title}"',
        f"LUT_3D_SIZE {n}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    lines.extend(f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in out)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def verify_lut(preset: dict, lut_path: str, size: int = 33) -> float:
    """用随机颜色比较 LUT 查表结果与原始色彩链路的误差（0~255 尺度，平均绝对误差）。"""
    rng = np.random.default_rng(7)
    pts = rng.random((4000, 1, 3), dtype=np.float32)
    ref = _apply_color_chain(pts, preset)
    lut = pops.load_cube_lut(lut_path)
    got = pops.apply_lut(pts, lut, 1.0)
    return float(np.abs(ref - got).mean() * 255.0)
