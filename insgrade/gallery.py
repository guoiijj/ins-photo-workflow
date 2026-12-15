"""insgrade.gallery — 对比图 / 选预设拼图 / 可拖动的 HTML 对比画廊。"""
from __future__ import annotations

import html
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
]


def _font(size: int):
    for p in _FONT_CANDIDATES:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _to_pil(rgb: np.ndarray) -> Image.Image:
    u8 = np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(u8, "RGB")


def make_compare(before: np.ndarray, after: np.ndarray, path: str,
                 left_label: str = "原图 BEFORE", right_label: str = "修后 AFTER",
                 title: str = "", h: int = 900) -> str:
    """左右对比图：上边两张图，下边一条说明栏。"""
    b = _to_pil(before)
    a = _to_pil(after)
    w = max(1, round(b.width * h / b.height))
    b = b.resize((w, h), Image.LANCZOS)
    a = a.resize((w, h), Image.LANCZOS)
    gap, footer = 10, 86
    canvas = Image.new("RGB", (w * 2 + gap, h + footer), (16, 17, 20))
    canvas.paste(b, (0, 0))
    canvas.paste(a, (w + gap, 0))
    d = ImageDraw.Draw(canvas)
    f_title = _font(30)
    f_sub = _font(20)
    y = h + 10
    if title:
        d.text((22, y), title, fill=(240, 240, 242), font=f_title)
        d.text((22, y + 42), right_label, fill=(160, 165, 175), font=f_sub)
    else:
        d.text((22, y + 16), left_label + "    →    " + right_label, fill=(235, 235, 240), font=f_title)
    lf = _font(22)
    d.text((18, h - 40), left_label, fill=(255, 255, 255), font=lf, stroke_width=3, stroke_fill=(0, 0, 0))
    tw = d.textlength(right_label, font=lf)
    d.text((w + gap + w - tw - 18, h - 40), right_label, fill=(255, 255, 255), font=lf, stroke_width=3, stroke_fill=(0, 0, 0))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    canvas.save(path, "JPEG", quality=92, subsampling=1, optimize=True)
    return path


def make_sheet(tiles: list[tuple[str, np.ndarray]], path: str, cols: int = 3,
               tile_h: int = 560, title: str = "", sub: str = "") -> str:
    """把多张 (标签, 图) 拼成一张联系表（联系表/选预设用）。"""
    ims = [_to_pil(rgb) for _, rgb in tiles]
    w0 = max(1, round(ims[0].width * tile_h / ims[0].height))
    ims = [im.resize((w0, tile_h), Image.LANCZOS) for im in ims]
    cols = max(1, min(cols, len(ims)))
    rows = (len(ims) + cols - 1) // cols
    gap, top, lab = 10, (64 if title else 0), 44
    W = cols * w0 + (cols - 1) * gap
    H = top + rows * (tile_h + lab) + (rows - 1) * gap
    canvas = Image.new("RGB", (W, H), (16, 17, 20))
    d = ImageDraw.Draw(canvas)
    if title:
        d.text((16, 12), title, fill=(240, 240, 242), font=_font(28))
        if sub:
            d.text((16, 42), sub, fill=(150, 155, 165), font=_font(16))
    f = _font(20)
    for i, ((label, _), im) in enumerate(zip(tiles, ims)):
        r, c = divmod(i, cols)
        x = c * (w0 + gap)
        y = top + r * (tile_h + lab + gap)
        canvas.paste(im, (x, y))
        d.text((x + 10, y + tile_h + 10), label, fill=(235, 235, 240), font=f)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    canvas.save(path, "JPEG", quality=92, subsampling=1, optimize=True)
    return path


def write_gallery(items: list[dict], out_dir: str, html_path: str, title: str, subtitle: str,
                  links: list[tuple[str, str]] | None = None) -> str:
    """生成自包含 HTML 对比画廊（图片相对路径，可拖动分割线）。"""
    os.makedirs(out_dir, exist_ok=True)
    links_html = ""
    if links:
        a = "".join(f'<a href="{html.escape(href, quote=True)}">{html.escape(text)}</a>' for text, href in links)
        links_html = f'<div class="links">{a}</div>'
    cards = []
    for it in items:
        e = lambda s: html.escape(str(s), quote=True)
        stat_line = ""
        if it.get("summary"):
            stat_line = f'<div class="stats">{e(it["summary"])}</div>'
        cards.append(f"""
    <article class="card" data-preset="{e(it.get('preset',''))}">
      <div class="ba" style="--p:50%">
        <img class="after" src="{e(it['after_rel'])}" alt="修后" loading="lazy">
        <img class="before" src="{e(it['before_rel'])}" alt="原图" loading="lazy">
        <span class="tag left">原图</span>
        <span class="tag right">修后</span>
        <div class="divider"></div>
        <input type="range" min="0" max="100" value="50" aria-label="拖动对比" oninput="setSplit(this)">
      </div>
      <div class="meta">
        <div class="row1"><span class="name">{e(it['name'])}</span><span class="badge">{e(it.get('preset_label', it.get('preset','')))}</span></div>
        <div class="desc">{e(it.get('tagline',''))}</div>
        {stat_line}
      </div>
    </article>""")
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 22px 20px 44px;
    background: var(--background, #0e0f12);
    color: var(--foreground, #e9eaee);
    font-family: -apple-system, "PingFang SC", "Microsoft YaHei", "Segoe UI", system-ui, sans-serif;
    line-height: 1.5;
  }}
  header {{ margin-bottom: 18px; }}
  h1 {{ font-size: 22px; margin: 0 0 4px; letter-spacing: .3px; font-weight: 650; }}
  .sub {{ color: var(--muted-foreground, #9aa0ab); font-size: 13px; margin: 0; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
  .legend button {{
    border: 1px solid var(--border, #2a2d35); background: var(--card, #16181d); color: inherit;
    padding: 5px 12px; border-radius: 999px; font-size: 12.5px; cursor: pointer;
  }}
  .legend button.active {{ border-color: var(--accent, #6ea8fe); color: var(--accent, #6ea8fe); }}
  .links {{ margin-top: 10px; display: flex; gap: 14px; flex-wrap: wrap; }}
  .links a {{ color: var(--accent, #6ea8fe); font-size: 12.5px; text-decoration: none; border-bottom: 1px dashed currentColor; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 16px; }}
  .card {{ background: var(--card, #15171c); border: 1px solid var(--border, #262932); border-radius: 14px; overflow: hidden; }}
  .ba {{ position: relative; width: 100%; aspect-ratio: 4 / 5; overflow: hidden; background: #0a0a0b; user-select: none; cursor: ew-resize; }}
  .ba img {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; pointer-events: none; }}
  .ba .before {{ clip-path: inset(0 calc(100% - var(--p)) 0 0); }}
  .ba .divider {{ position: absolute; top: 0; bottom: 0; left: var(--p); width: 2px; margin-left: -1px; background: rgba(255,255,255,.9); box-shadow: 0 0 0 1px rgba(0,0,0,.35); pointer-events: none; }}
  .ba .divider::after {{
    content: "↔"; position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
    width: 30px; height: 30px; border-radius: 50%; background: rgba(255,255,255,.95); color: #111;
    display: flex; align-items: center; justify-content: center; font-size: 15px;
  }}
  .ba .tag {{ position: absolute; top: 10px; font-size: 11px; padding: 2px 8px; border-radius: 999px; background: rgba(0,0,0,.55); color: #fff; backdrop-filter: blur(6px); }}
  .ba .tag.left {{ left: 10px; }}
  .ba .tag.right {{ right: 10px; }}
  .ba input[type=range] {{ position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: ew-resize; }}
  .meta {{ padding: 11px 13px 13px; }}
  .row1 {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
  .name {{ font-size: 13.5px; font-weight: 600; letter-spacing: .2px; }}
  .badge {{ font-size: 11.5px; color: var(--accent, #7fb0ff); border: 1px solid currentColor; padding: 1px 8px; border-radius: 999px; white-space: nowrap; }}
  .desc {{ color: var(--muted-foreground, #9aa0ab); font-size: 12px; margin-top: 4px; }}
  .stats {{ color: var(--muted-foreground, #9aa0ab); font-size: 11px; margin-top: 5px; font-variant-numeric: tabular-nums; opacity: .85; }}
  footer {{ margin-top: 22px; color: var(--muted-foreground, #8b919c); font-size: 12px; }}
  code {{ background: rgba(127,127,127,.16); padding: 1px 5px; border-radius: 5px; }}
</style>
</head>
<body>
  <header>
    <h1>{html.escape(title)}</h1>
    <p class="sub">{html.escape(subtitle)}</p>
    {links_html}
    <div class="legend" id="legend"></div>
  </header>
  <main class="grid" id="grid">{''.join(cards)}</main>
  <footer>拖动图上的滑块对比原图 / 修后。命令行重跑：<code>python ins.py run 你的照片文件夹</code></footer>
<script>
  function setSplit(el) {{
    el.closest('.ba').style.setProperty('--p', el.value + '%');
  }}
  (function() {{
    const cards = [...document.querySelectorAll('.card')];
    const legend = document.getElementById('legend');
    const seen = new Map();
    cards.forEach(c => {{ const k = c.dataset.preset; if (!seen.has(k)) seen.set(k, c.querySelector('.badge').textContent); }});
    const mk = (label, key) => {{
      const b = document.createElement('button');
      b.textContent = label; b.dataset.k = key; if (key === 'all') b.classList.add('active');
      b.onclick = () => {{
        legend.querySelectorAll('button').forEach(x => x.classList.remove('active'));
        b.classList.add('active');
        cards.forEach(c => {{ c.style.display = (key === 'all' || c.dataset.preset === key) ? '' : 'none'; }});
      }};
      legend.appendChild(b);
    }};
    mk('全部', 'all');
    seen.forEach((label, key) => mk(label, key));
  }})();
</script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(html_path)), exist_ok=True)
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return html_path
