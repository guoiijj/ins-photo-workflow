#!/usr/bin/env python
"""ins.py — ins 风修图工作流命令行。

    python ins.py run 照片或文件夹 [-o out] [-p auto] [--ratio 4:5] [--strength 1.0] [--compare]
    python ins.py sheet 一张图 [--presets all] [-o out/sheet.jpg]
    python ins.py lut [-o luts]
    python ins.py presets
    python ins.py demo

引擎：0xBeycan/postfx (MIT) + 自研的选择性调色 / 自动预设 / 自动力度 / 构图裁切。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from insgrade import core  # noqa: E402
from insgrade.gallery import make_compare, make_sheet, write_gallery  # noqa: E402

PRESET_ORDER = ["day_azure", "golden_autumn", "night_warm", "moody_rich"]


def _parse_ratio(s: str):
    if s in ("keep", "none", "原图"):
        return None
    if s in core.RATIOS:
        return core.RATIOS[s]
    try:
        return float(s)
    except ValueError:
        raise SystemExit(f"无法识别的比例 {s!r}，可用: keep, {', '.join(core.RATIOS)}")


def _resolve_inputs(inputs: list[str]) -> list[str]:
    files = []
    for p in inputs:
        if os.path.isdir(p):
            files.extend(core.list_images(p))
        elif os.path.isfile(p):
            files.append(p)
        else:
            print(f"[跳过] 找不到: {p}", file=sys.stderr)
    seen, out = set(), []
    for f in files:
        ap = os.path.abspath(f)
        if ap not in seen and os.path.splitext(f)[1].lower() in core.IMAGE_EXTS:
            seen.add(ap)
            out.append(f)
    return out


def _summary(b: dict, a: dict) -> str:
    """一句话描述修前→修后的关键变化（用于画廊卡片）。"""
    def ch(k, fmt="{:+.1f}"):
        return fmt.format(a[k] - b[k])
    parts = [f"对比 {b['contrast_sd']:.1f}→{a['contrast_sd']:.1f}", f"饱和 {b['sat_mean']:.1f}→{a['sat_mean']:.1f}"]
    if b.get("blue_sat") and a.get("blue_sat"):
        parts.append(f"蓝天 {b['blue_sat']:.0f}→{a['blue_sat']:.0f}")
    if b.get("green_sat") and a.get("green_sat"):
        parts.append(f"绿植 {b['green_sat']:.0f}→{a['green_sat']:.0f}")
    parts.append(f"明度 {b['mean_lum']:.0f}→{a['mean_lum']:.0f}")
    return " · ".join(parts)


def _pick_preset(name: str, st: dict):
    if name in (None, "", "auto"):
        pn = core.detect_preset(st)
        return core.load_preset(pn), pn, True
    p = core.load_preset(name)
    return p, p["name"], False


def cmd_run(args):
    inputs = _resolve_inputs(args.inputs)
    if not inputs:
        raise SystemExit("没有找到可处理的图片。")
    ratio = _parse_ratio(args.ratio)
    out_root = os.path.abspath(args.out)
    final_dir = os.path.join(out_root, "final")
    compare_dir = os.path.join(out_root, "compare")
    os.makedirs(final_dir, exist_ok=True)
    report = []
    used_names = set()
    t_all = time.perf_counter()
    print(f"共 {len(inputs)} 张 | 预设 {args.preset} | 比例 {args.ratio} | 长边 {args.long} | 力度 {args.strength}")
    for i, path in enumerate(inputs, 1):
        try:
            t0 = time.perf_counter()
            rgb, icc, _ = core.prepare_photo(path, ratio, args.crop, args.long, args.allow_upscale)
            st_in = core.analyze(rgb)
            preset, pname, auto_picked = _pick_preset(args.preset, st_in)
            seed = core.seed_from_name(os.path.basename(path))
            out, info = core.process_rgb(rgb, preset, args.strength, seed,
                                         auto_exposure=not args.no_auto_exposure,
                                         selective=not args.no_selective,
                                         auto_strength=not args.no_auto_strength)
            st_out = core.analyze(out)
            stem = os.path.splitext(os.path.basename(path))[0]
            base = stem
            k = 2
            while base in used_names:
                base = f"{stem}_{k}"
                k += 1
            used_names.add(base)
            ext = ".png" if args.format.lower() == "png" else ".jpg"
            q = int(preset["theme"].get("jpeg", {}).get("quality", 93))
            final_path = os.path.join(final_dir, base + ext)
            if ext == ".png":
                from PIL import Image
                Image.fromarray(np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)).save(final_path)
            else:
                core.save_jpeg(out, final_path, q, icc)
            cmp_path = None
            if args.compare:
                label = f"{preset['meta'].get('label', pname)} · {preset['meta'].get('tagline', '')}"
                cmp_path = make_compare(rgb, out, os.path.join(compare_dir, base + "_compare.jpg"),
                                        "原图 BEFORE", label, title=os.path.basename(path), h=900)
            dt = time.perf_counter() - t0
            report.append(dict(
                input=os.path.abspath(path), output=final_path, compare=cmp_path,
                preset=pname, preset_label=preset["meta"].get("label", pname), auto=auto_picked,
                auto_stops=info.get("auto_stops", 0.0), auto_scale=info.get("auto_scale", 1.0),
                strength=info.get("strength", args.strength), seconds=round(dt, 2),
                before=st_in, after=st_out, size=[out.shape[1], out.shape[0]],
            ))
            print(f"  [{i}/{len(inputs)}] {os.path.basename(path)} → {pname} (力度 {info.get('strength', 1):.2f}, 曝光 {info.get('auto_stops', 0):+.2f}) {dt:.1f}s")
        except Exception as e:  # noqa: BLE001
            print(f"  [失败] {os.path.basename(path)}: {type(e).__name__}: {e}", file=sys.stderr)
    if report:
        rp = os.path.join(out_root, "report.json")
        with open(rp, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
        print(f"完成 {len(report)}/{len(inputs)} 张，用时 {time.perf_counter() - t_all:.1f}s")
        print(f"成片: {final_dir}")
        if args.compare:
            print(f"对比图: {compare_dir}")
        print(f"报告: {rp}")
    return 0


def cmd_presets(_args):
    print("可用预设（-p 名字；也可以直接填 YAML 路径）：\n")
    for p in core.list_presets():
        print(f"  {p['name']:<14} {p['label']}  —  {p['tagline']}")
        print(f"  {'':<14} 适用: {p['when']}")
    print("\n  auto            按画面亮度/色彩分布自动选上面四个之一")
    return 0


def cmd_sheet(args):
    rgb, icc, _ = core.prepare_photo(args.input, _parse_ratio(args.ratio), args.crop, args.long, args.allow_upscale)
    st = core.analyze(rgb)
    tiles = [("原图 ORIGINAL", rgb)]
    if args.presets == "all":
        names = PRESET_ORDER
    else:
        names = [n.strip() for n in args.presets.split(",") if n.strip()]
    bar = None
    for n in names:
        if n == "auto":
            continue
        p = core.load_preset(n)
        out, info = core.process_rgb(rgb, p, args.strength, core.seed_from_name(args.input),
                                     auto_strength=not args.no_auto_strength)
        tiles.append((f"{p['meta'].get('label', n)}  [力度 {info.get('strength', 1):.2f}]", out))
    if args.presets == "all" or "auto" in names:
        pn = core.detect_preset(st)
        p = core.load_preset(pn)
        out, info = core.process_rgb(rgb, p, args.strength, core.seed_from_name(args.input),
                                     auto_strength=not args.no_auto_strength)
        tiles.insert(1, (f"自动 AUTO → {p['meta'].get('label', pn)}", out))
    cols = 3 if len(tiles) != 2 else 2
    out_path = args.out or os.path.join("out", f"sheet_{os.path.splitext(os.path.basename(args.input))[0]}.jpg")
    make_sheet(tiles, out_path, cols=cols, tile_h=args.tile_h,
               title="选预设对比  " + os.path.basename(args.input),
               sub=f"自动识别: {core.detect_preset(st)} · 原图 对比度 {st['contrast_sd']:.1f} 饱和 {st['sat_mean']:.1f} 明度 {st['mean_lum']:.1f}")
    print(f"拼图已生成: {os.path.abspath(out_path)}")
    return 0


def cmd_lut(args):
    from insgrade import lut as lutmod
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    for p in core.list_presets():
        preset = core.load_preset(p["path"])
        lp = os.path.join(out_dir, f"ins_{p['name']}.cube")
        lutmod.bake_lut(preset, lp, size=args.size)
        err = lutmod.verify_lut(preset, lp, size=args.size)
        print(f"  {lp}  (33³ 校验误差 {err:.2f}/255)")
    print("LUT 可用于：剪映专业版（调节→LUT→导入）、DaVinci Resolve、Premiere、Photoshop、Final Cut、OBS。")
    return 0


def cmd_demo(args):
    """用 samples/ 里的 9 张参考风格图跑完整流程 + 生成画廊。"""
    src = os.path.abspath(args.input or os.path.join(HERE, "samples"))
    out_root = os.path.abspath(args.out or os.path.join(HERE, "out", "demo"))
    final_dir = os.path.join(out_root, "final")
    compare_dir = os.path.join(out_root, "compare")
    web_dir = os.path.join(out_root, "gallery")
    for d in (final_dir, compare_dir, web_dir):
        os.makedirs(d, exist_ok=True)
    files = core.list_images(src)
    if not files:
        raise SystemExit(f"{src} 里没有图片")
    items, report = [], []
    ratio = _parse_ratio(args.ratio)
    for i, path in enumerate(files, 1):
        t0 = time.perf_counter()
        rgb, icc, _ = core.prepare_photo(path, ratio, "energy", args.long, False)
        st_in = core.analyze(rgb)
        pname = core.detect_preset(st_in)
        preset = core.load_preset(pname)
        out, info = core.process_rgb(rgb, preset, args.strength, core.seed_from_name(path),
                                     auto_strength=not args.no_auto_strength)
        st_out = core.analyze(out)
        stem = os.path.splitext(os.path.basename(path))[0]
        fp = os.path.join(final_dir, stem + ".jpg")
        core.save_jpeg(out, fp, 93, icc)
        make_compare(rgb, out, os.path.join(compare_dir, stem + "_compare.jpg"),
                     "原图 BEFORE", f"{preset['meta'].get('label', pname)} · {preset['meta'].get('tagline', '')}",
                     title=stem, h=900)
        # 网页用图（长边 900）
        def _web(arr, name):
            from PIL import Image
            im = Image.fromarray(np.clip(arr * 255 + 0.5, 0, 255).astype(np.uint8))
            im.thumbnail((900, 1125), Image.LANCZOS)
            p = os.path.join(web_dir, name)
            im.save(p, "JPEG", quality=88, optimize=True)
            return p
        _web(rgb, stem + "_before.jpg")
        _web(out, stem + "_after.jpg")
        items.append(dict(
            name=os.path.basename(path), stem=stem, preset=pname,
            preset_label=preset["meta"].get("label", pname),
            tagline=preset["meta"].get("tagline", ""),
            before_rel=f"gallery/{stem}_before.jpg", after_rel=f"gallery/{stem}_after.jpg",
            summary=_summary(st_in, st_out),
        ))
        report.append(dict(name=os.path.basename(path), preset=pname, info=info,
                           seconds=round(time.perf_counter() - t0, 2), before=st_in, after=st_out))
        print(f"  [{i}/{len(files)}] {stem} → {pname} (力度 {info.get('strength', 1):.2f}) {time.perf_counter() - t0:.1f}s")
    title = args.title or "INS 风修图工作流 · 9 张参考风格图实测"
    subtitle = args.subtitle or ("每张图由 ins.py 从原图重新裁成 4:5 → 自动选预设 → 自动曝光/力度 → 选择性调色 → 胶片影调。"
                                 "拖动白色分割线看对比，点上方标签按预设筛选。")
    links = []
    if not args.no_links and args.title is None and os.path.isfile(os.path.join(HERE, "out", "web_demo", "gallery.html")):
        links.append(("→ 另一组：网上找的 6 张素材样张实测", "../web_demo/gallery.html"))
    for spec in (args.link or []):
        if "=" in spec:
            text, href = spec.split("=", 1)
            links.append((text.strip(), href.strip()))
    html_path = write_gallery(items, web_dir, os.path.join(out_root, "gallery.html"), title, subtitle, links=links)
    with open(os.path.join(out_root, "report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    print(f"画廊: {html_path}\n成片: {final_dir}\n对比图: {compare_dir}")
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="ins", description="ins 风修图工作流（postfx 引擎）")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp):
        sp.add_argument("--ratio", default="4:5", help="裁切比例: 4:5(默认) / 1:1 / 3:4 / 9:16 / 16:9 / keep")
        sp.add_argument("--long", type=int, default=1350, help="输出长边像素（默认 1350，4:5 即 1080×1350）")
        sp.add_argument("--crop", default="energy", choices=["energy", "center", "top", "bottom", "left", "right"],
                        help="裁切取景方式（默认 energy：优先保留主体/边缘信息多的一侧）")
        sp.add_argument("--allow-upscale", action="store_true", help="小图也放大到目标长边（默认最多放 1.15 倍）")
        sp.add_argument("--strength", type=float, default=1.0, help="总力度（1=标准，0.6 更轻，1.3 更浓）")
        sp.add_argument("--no-auto-strength", action="store_true", help="关闭“照片已够浓时自动收力”")
        sp.add_argument("--no-auto-exposure", action="store_true", help="关闭欠曝/过曝自动补偿")

    r = sub.add_parser("run", help="批量/单张处理")
    r.add_argument("inputs", nargs="+", help="图片文件或文件夹（可以给多个）")
    r.add_argument("-o", "--out", default="out", help="输出目录（默认 ./out）")
    r.add_argument("-p", "--preset", default="auto", help="预设名: auto / day_azure / golden_autumn / night_warm / moody_rich")
    r.add_argument("--format", default="jpg", choices=["jpg", "png"], help="成片格式（默认 jpg）")
    r.add_argument("--compare", action="store_true", help="同时生成左右对比图")
    r.add_argument("--no-selective", action="store_true", help="关闭蓝天/绿植选择性调色")
    add_common(r)
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("sheet", help="一张图对比多个预设")
    s.add_argument("input")
    s.add_argument("-o", "--out", default=None)
    s.add_argument("--presets", default="all", help="all 或逗号分隔的预设名")
    s.add_argument("--tile-h", type=int, default=620)
    add_common(s)
    s.set_defaults(func=cmd_sheet)

    l = sub.add_parser("lut", help="导出 .cube LUT（剪映/达芬奇/PR 用）")
    l.add_argument("-o", "--out", default=os.path.join("luts"))
    l.add_argument("--size", type=int, default=33)
    l.set_defaults(func=cmd_lut)

    d = sub.add_parser("demo", help="跑 samples/ 并生成 HTML 画廊")
    d.add_argument("--input", default=None)
    d.add_argument("-o", "--out", default=None)
    d.add_argument("--title", default=None)
    d.add_argument("--subtitle", default=None)
    d.add_argument("--no-links", action="store_true", help="不自动添加画廊互链（给静态站点构建用）")
    d.add_argument("--link", action="append", default=None, metavar="TEXT=HREF", help="给画廊加一条链接，可重复")
    add_common(d)
    d.set_defaults(func=cmd_demo)

    ps = sub.add_parser("presets", help="列出预设")
    ps.set_defaults(func=cmd_presets)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
