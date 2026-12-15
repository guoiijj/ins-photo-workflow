#!/usr/bin/env python
"""Build docs/ — the static GitHub Pages site (comparison galleries + preset sheets).

    python tools/build_docs.py

Creates:
    docs/index.html           9 reference photos, before/after slider gallery
    docs/gallery/*.jpg
    docs/web/index.html       6 Lorem Picsum (Unsplash) sample photos, same pipeline
    docs/web/gallery/*.jpg
    docs/sheets/*.jpg         4-preset comparison sheets
    docs/studio/              browser workbench (copied from studio/: AI auto-tune, local processing)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOCS = os.path.join(ROOT, "docs")
PY = sys.executable

WEB_TITLE = "素材样张实测 · Lorem Picsum（Unsplash）"
WEB_SUB = ("从网上找的 6 张非参考图样张，跑同一套自动流程：自动选预设 + 自动力度 + 选择性调色。"
           "照片来自 Lorem Picsum，原作者见 README 的素材来源。")
SHEETS = ["09_amsterdam", "07_wine_table", "04_tree_sun"]


def run(*args: str) -> None:
    print("$", " ".join(os.path.basename(a) if os.path.isabs(a) else a for a in args))
    subprocess.run([PY, *args], cwd=ROOT, check=True)


def main() -> int:
    tmp = os.path.join(ROOT, "out", "_docs")
    shutil.rmtree(tmp, ignore_errors=True)
    demo, web = os.path.join(tmp, "demo"), os.path.join(tmp, "web")

    run("ins.py", "demo", "-o", demo, "--no-links",
        "--link", "▶ 打开 AI 修图工作台（上传照片自动调参）=studio/index.html",
        "--link", "→ 另一组：网上找的 6 张素材样张实测=web/index.html")
    run("ins.py", "demo", "--input", "web_samples", "-o", web, "--no-links",
        "--title", WEB_TITLE, "--subtitle", WEB_SUB,
        "--link", "▶ 打开 AI 修图工作台=../studio/index.html",
        "--link", "← 返回：9 张参考图实测=../index.html")

    shutil.rmtree(DOCS, ignore_errors=True)
    os.makedirs(os.path.join(DOCS, "web"))
    shutil.copyfile(os.path.join(demo, "gallery.html"), os.path.join(DOCS, "index.html"))
    shutil.copytree(os.path.join(demo, "gallery"), os.path.join(DOCS, "gallery"))
    shutil.copyfile(os.path.join(web, "gallery.html"), os.path.join(DOCS, "web", "index.html"))
    shutil.copytree(os.path.join(web, "gallery"), os.path.join(DOCS, "web", "gallery"))

    sheets = os.path.join(DOCS, "sheets")
    os.makedirs(sheets, exist_ok=True)
    for name in SHEETS:
        run("ins.py", "sheet", f"samples/{name}.jpg", "-o", os.path.join(sheets, f"sheet_{name}.jpg"), "--tile-h", "520")

    # the browser workbench (static files, copied as-is)
    shutil.copytree(os.path.join(ROOT, "studio"), os.path.join(DOCS, "studio"))

    shutil.rmtree(tmp, ignore_errors=True)
    print("docs/ built ->", DOCS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
