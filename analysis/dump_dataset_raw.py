#!/usr/bin/env python
"""Dump the training dataset as raw RGB uint8 for the Node autoFit evaluator.

    python analysis/dump_dataset_raw.py <fix_dir>
"""
from __future__ import annotations

import glob
import json
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    fix = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "out", "_fix")
    os.makedirs(os.path.join(fix, "ds"), exist_ok=True)
    sel = dict(json.load(open(os.path.join(ROOT, "dataset", "selected.json"))))
    meta = []
    for p in sorted(glob.glob(os.path.join(ROOT, "dataset", "raw", "*.jpg"))):
        pid = os.path.splitext(os.path.basename(p))[0]
        im = Image.open(p).convert("RGB")
        if im.size != (1200, 1500):
            im = im.resize((1200, 1500), Image.LANCZOS)
        a = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))
        a.tofile(os.path.join(fix, "ds", f"{pid}.raw"))
        meta.append({"id": pid, "cat": sel.get(pid, "?"), "w": 1200, "h": 1500})
    json.dump(meta, open(os.path.join(fix, "ds_meta.json"), "w"), indent=1)
    print("dumped", len(meta), "photos ->", os.path.join(fix, "ds"))


if __name__ == "__main__":
    main()
