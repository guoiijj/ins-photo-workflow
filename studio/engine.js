// engine.js — INS 修图引擎（浏览器 / Node 通用，零依赖）
// 与 Python 版 insgrade/core.py + postfx 的算子逐一对齐：
//   selective_color(HSV 色带) → sRGB→线性 → 白平衡(Bradford) → 曝光 → 高光滚降 → LGG →
//   分离色调 → S 曲线 → 鲜艳度/饱和 → 光晕(线性) → 线性→sRGB → 镜头畸变/色散 → 暗角 →
//   黑位 → 清晰度 → 颗粒 → 锐化 → 整体力度混合
// 图像格式：{ w, h, data: Float32Array(w*h*3) }，sRGB 0..1。

import { PRESETS, clonePreset } from "./presets.js";

export const LUMA_R = 0.2126729, LUMA_G = 0.7151522, LUMA_B = 0.0721750;

export const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
export const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
const smoothstep = (e0, e1, x) => {
  let t = (x - e0) / (e1 - e0 + 1e-9);
  t = t < 0 ? 0 : t > 1 ? 1 : t;
  return t * t * (3 - 2 * t);
};
const r2 = (v) => Math.round(v * 100) / 100;
const r3 = (v) => Math.round(v * 1000) / 1000;

// ───────────────────────── 颜色空间 ─────────────────────────

export function srgbToLinear(x) {
  return x <= 0.04045 ? x / 12.92 : Math.pow(clamp((x + 0.055) / 1.055, 0, 1e9), 2.4);
}
export function linearToSrgb(x) {
  if (x <= 0) return 0;
  return x <= 0.0031308 ? x * 12.92 : 1.055 * Math.pow(x, 1 / 2.4) - 0.055;
}

// 4096 级查找表 + 线性插值（逐像素循环里替代 Math.pow，误差 < 0.05/255）
const LUT_N = 4096;
const S2L_LUT = new Float32Array(LUT_N + 1);
const L2S_LUT = new Float32Array(LUT_N + 1);
for (let i = 0; i <= LUT_N; i++) {
  const v = i / LUT_N;
  S2L_LUT[i] = srgbToLinear(v);
  L2S_LUT[i] = linearToSrgb(v);
}
function s2lFast(x) {
  if (x <= 0) return 0;
  if (x >= 1) return srgbToLinear(x);
  const f = x * LUT_N, i = f | 0;
  return S2L_LUT[i] + (S2L_LUT[i + 1] - S2L_LUT[i]) * (f - i);
}
function l2sFast(x) {
  if (x <= 0) return 0;
  if (x >= 1) return linearToSrgb(x);
  const f = x * LUT_N, i = f | 0;
  return L2S_LUT[i] + (L2S_LUT[i + 1] - L2S_LUT[i]) * (f - i);
}

// 3x3 矩阵工具（行主序，m[row*3+col]）
function matMul(a, b) {
  const o = new Float64Array(9);
  for (let r = 0; r < 3; r++)
    for (let c = 0; c < 3; c++)
      o[r * 3 + c] = a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c];
  return o;
}
function matInv(m) {
  const [a, b, c, d, e, f, g, h, i] = m;
  const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
  const det = a * A + b * B + c * C;
  return new Float64Array([
    A / det, (c * h - b * i) / det, (b * f - c * e) / det,
    B / det, (a * i - c * g) / det, (c * d - a * f) / det,
    C / det, (b * g - a * h) / det, (a * e - b * d) / det,
  ]);
}

const XYZ_FROM_RGB = new Float64Array([
  0.4124564, 0.3575761, 0.1804375,
  0.2126729, 0.7151522, 0.0721750,
  0.0193339, 0.1191920, 0.9503041,
]);
const RGB_FROM_XYZ = matInv(XYZ_FROM_RGB);
const BRADFORD = new Float64Array([
  0.8951, 0.2664, -0.1614,
  -0.7502, 1.7135, 0.0367,
  0.0389, -0.0685, 1.0296,
]);
const BRADFORD_INV = matInv(BRADFORD);

/** 与 postfx.color.white_balance_matrix 相同的 Bradford 白平衡矩阵 */
export function whiteBalanceMatrix(temp, tint) {
  const gl = 1 + 0.2 * temp, gs = 1 - 0.2 * temp, gm = 1 - 0.15 * tint;
  const D = new Float64Array([gl, 0, 0, 0, gm, 0, 0, 0, gs]);
  const adapt = matMul(matMul(BRADFORD_INV, D), BRADFORD);
  let a = matMul(matMul(RGB_FROM_XYZ, adapt), XYZ_FROM_RGB);
  const w0 = a[0] + a[1] + a[2], w1 = a[3] + a[4] + a[5], w2 = a[6] + a[7] + a[8];
  const lw = LUMA_R * w0 + LUMA_G * w1 + LUMA_B * w2;
  for (let i = 0; i < 9; i++) a[i] /= lw;
  return a;
}

function rgbToHsv(r, g, b) {
  const mx = r > g ? (r > b ? r : b) : g > b ? g : b;
  const mn = r < g ? (r < b ? r : b) : g < b ? g : b;
  const d = mx - mn;
  let h = 0;
  if (d > 1e-7) {
    if (mx === r) h = ((60 * (g - b)) / d) % 360;
    else if (mx === g) h = (60 * (b - r)) / d + 120;
    else h = (60 * (r - g)) / d + 240;
    if (h < 0) h += 360;
  }
  const s = mx > 1e-6 ? d / mx : 0;
  return [h, s, mx];
}

function hsvToRgb(h, s, v) {
  let hh = ((h % 360) + 360) % 360 / 60;
  const i = Math.floor(hh) % 6;
  const f = hh - Math.floor(hh);
  const p = v * (1 - s), q = v * (1 - s * f), t = v * (1 - s * (1 - f));
  switch (i) {
    case 0: return [v, t, p];
    case 1: return [q, v, p];
    case 2: return [p, v, t];
    case 3: return [p, q, v];
    case 4: return [t, p, v];
    default: return [v, p, q];
  }
}

// ───────────────────────── 图像工具 ─────────────────────────

export function makeImage(w, h, data) {
  return { w, h, data: data || new Float32Array(w * h * 3) };
}

export function cloneImage(img) {
  return { w: img.w, h: img.h, data: img.data.slice() };
}

/** 面积平均缩小（仅缩小；用于 AI 调参的小尺寸迭代） */
export function resizeArea(img, tw, th) {
  const { w, h, data } = img;
  const out = new Float32Array(tw * th * 3);
  const sx = w / tw, sy = h / th;
  for (let y = 0; y < th; y++) {
    const y0 = Math.floor(y * sy), y1 = Math.max(y0 + 1, Math.floor((y + 1) * sy));
    for (let x = 0; x < tw; x++) {
      const x0 = Math.floor(x * sx), x1 = Math.max(x0 + 1, Math.floor((x + 1) * sx));
      let r = 0, g = 0, b = 0, n = 0;
      for (let yy = y0; yy < y1 && yy < h; yy++) {
        let idx = (yy * w + x0) * 3;
        for (let xx = x0; xx < x1 && xx < w; xx++, idx += 3) { r += data[idx]; g += data[idx + 1]; b += data[idx + 2]; n++; }
      }
      const o = (y * tw + x) * 3;
      out[o] = r / n; out[o + 1] = g / n; out[o + 2] = b / n;
    }
  }
  return { w: tw, h: th, data: out };
}

// ───────────────────────── 模糊（三次盒式近似高斯） ─────────────────────────

function boxesForGauss(sigma, n) {
  const wIdeal = Math.sqrt((12 * sigma * sigma) / n + 1);
  let wl = Math.floor(wIdeal);
  if (wl % 2 === 0) wl--;
  const wu = wl + 2;
  const mIdeal = (12 * sigma * sigma - n * wl * wl - 4 * n * wl - 3 * n) / (-4 * wl - 4);
  const m = Math.round(mIdeal);
  const sizes = [];
  for (let i = 0; i < n; i++) sizes.push(i < m ? wl : wu);
  return sizes;
}

function boxBlurPass(src, tmp, dst, w, h, ch, r) {
  const inv = 1 / (r + r + 1);
  const stride = w * ch;
  const cl = (i, n) => (i < 0 ? 0 : i >= n ? n - 1 : i);
  // 横向 src → tmp（逐行，缓存友好）
  for (let y = 0; y < h; y++) {
    const row = y * stride;
    for (let c = 0; c < ch; c++) {
      let acc = 0;
      for (let i = -r; i <= r; i++) acc += src[row + cl(i, w) * ch + c];
      for (let x = 0; x < w; x++) {
        tmp[row + x * ch + c] = acc * inv;
        acc += src[row + cl(x + r + 1, w) * ch + c] - src[row + cl(x - r, w) * ch + c];
      }
    }
  }
  // 纵向 tmp → dst（逐行推进列累加器，避免跨步访存）
  const cols = new Float32Array(w * ch);
  for (let y = -r; y <= r; y++) {
    const off = cl(y, h) * stride;
    for (let i = 0; i < cols.length; i++) cols[i] += tmp[off + i];
  }
  for (let y = 0; y < h; y++) {
    const o = y * stride;
    for (let i = 0; i < cols.length; i++) dst[o + i] = cols[i] * inv;
    const add = cl(y + r + 1, h) * stride, sub = cl(y - r, h) * stride;
    for (let i = 0; i < cols.length; i++) cols[i] += tmp[add + i] - tmp[sub + i];
  }
}

// 小半径精确可分离高斯（锐化用；sigma 很小时盒式近似会失效）
function gaussExact(src, w, h, ch, sigma) {
  const rad = Math.max(1, Math.ceil(2.5 * sigma));
  const k = new Float32Array(rad * 2 + 1);
  let sum = 0;
  for (let i = -rad; i <= rad; i++) { const v = Math.exp(-(i * i) / (2 * sigma * sigma)); k[i + rad] = v; sum += v; }
  for (let i = 0; i < k.length; i++) k[i] /= sum;
  const cl = (i, n) => (i < 0 ? 0 : i >= n ? n - 1 : i);
  const tmp = new Float32Array(src.length), out = new Float32Array(src.length);
  for (let y = 0; y < h; y++) {
    const row = y * w * ch;
    for (let x = 0; x < w; x++) {
      const o = row + x * ch;
      for (let c = 0; c < ch; c++) {
        let acc = 0;
        for (let i = -rad; i <= rad; i++) acc += src[row + cl(x + i, w) * ch + c] * k[i + rad];
        tmp[o + c] = acc;
      }
    }
  }
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const o = (y * w + x) * ch;
      for (let c = 0; c < ch; c++) {
        let acc = 0;
        for (let i = -rad; i <= rad; i++) acc += tmp[(cl(y + i, h) * w + x) * ch + c] * k[i + rad];
        out[o + c] = acc;
      }
    }
  }
  return out;
}

/** 高斯模糊：sigma ≤ 2.2 用精确可分离核，更大用 3 次盒式近似（O(n)） */
export function gaussBlur(src, w, h, ch, sigma) {
  if (sigma <= 0) return src.slice();
  if (sigma <= 2.2) return gaussExact(src, w, h, ch, sigma);
  const boxes = boxesForGauss(sigma, 3);
  let a = src.slice();
  const tmp = new Float32Array(src.length);
  let b = new Float32Array(src.length);
  for (const size of boxes) {
    const r = (size - 1) >> 1;
    if (r <= 0) continue;
    boxBlurPass(a, tmp, b, w, h, ch, r);
    [a, b] = [b, a];
  }
  return a;
}

// 精确小半径高斯（用于 420px 能量图的 Sobel 前平滑，sigma 1.2）
function gaussianExact1(src, w, h, sigma) {
  const rad = Math.ceil(sigma * 3);
  const k = new Float32Array(rad * 2 + 1);
  let sum = 0;
  for (let i = -rad; i <= rad; i++) { const v = Math.exp(-(i * i) / (2 * sigma * sigma)); k[i + rad] = v; sum += v; }
  for (let i = 0; i < k.length; i++) k[i] /= sum;
  const tmp = new Float32Array(w * h), out = new Float32Array(w * h);
  const refl = (i, n) => { while (i < 0 || i >= n) i = i < 0 ? -i : 2 * n - 2 - i; return i; };
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      let acc = 0;
      for (let i = -rad; i <= rad; i++) acc += src[y * w + refl(x + i, w)] * k[i + rad];
      tmp[y * w + x] = acc;
    }
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      let acc = 0;
      for (let i = -rad; i <= rad; i++) acc += tmp[refl(y + i, h) * w + x] * k[i + rad];
      out[y * w + x] = acc;
    }
  return out;
}

// ───────────────────────── 裁切（能量取景） ─────────────────────────

function energyMap(small) {
  const { w, h, data } = small;
  const g = new Float32Array(w * h);
  for (let p = 0, i = 0; p < w * h; p++, i += 3) g[p] = data[i] * LUMA_R + data[i + 1] * LUMA_G + data[i + 2] * LUMA_B;
  const gs = gaussianExact1(g, w, h, 1.2);
  const refl = (i, n) => { while (i < 0 || i >= n) i = i < 0 ? -i : 2 * n - 2 - i; return i; };
  const e = new Float32Array(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const at = (xx, yy) => gs[refl(yy, h) * w + refl(xx, w)];
      const gx = (at(x + 1, y - 1) + 2 * at(x + 1, y) + at(x + 1, y + 1)) - (at(x - 1, y - 1) + 2 * at(x - 1, y) + at(x - 1, y + 1));
      const gy = (at(x - 1, y + 1) + 2 * at(x, y + 1) + at(x + 1, y + 1)) - (at(x - 1, y - 1) + 2 * at(x, y - 1) + at(x + 1, y - 1));
      const cx = (w - 1) / 2, cy = (h - 1) / 2;
      const prior = 0.55 + 0.45 * Math.exp(-(Math.pow((x - cx) / (0.45 * w), 2) + Math.pow((y - cy) / (0.45 * h), 2)));
      e[y * w + x] = Math.sqrt(gx * gx + gy * gy) * prior;
    }
  }
  return e;
}

function bestWindow(e, winH, winW, axis) {
  const w = Math.round(e.w), h = Math.round(e.h);
  // 积分图
  const ii = new Float64Array((h + 1) * (w + 1));
  for (let y = 0; y < h; y++) {
    let rowSum = 0;
    for (let x = 0; x < w; x++) {
      rowSum += e[y * w + x];
      ii[(y + 1) * (w + 1) + x + 1] = ii[y * (w + 1) + x + 1] + rowSum;
    }
  }
  let maxOff, best = 0, bestSum = -Infinity;
  if (axis === "x") {
    maxOff = w - winW;
    if (maxOff <= 0) return 0;
    const cands = [];
    for (let i = 0; i < 41; i++) cands.push(Math.round((maxOff * i) / 40));
    for (const c of cands) {
      const s = ii[winH * (w + 1) + c + winW] - ii[0 * (w + 1) + c + winW] - ii[winH * (w + 1) + c] + ii[c];
      if (s > bestSum) { bestSum = s; best = c; }
    }
  } else {
    maxOff = h - winH;
    if (maxOff <= 0) return 0;
    const cands = [];
    for (let i = 0; i < 41; i++) cands.push(Math.round((maxOff * i) / 40));
    for (const c of cands) {
      let s = ii[(c + winH) * (w + 1) + winW] - ii[c * (w + 1) + winW];
      s *= 1 - (0.1 * (c + winH / 2)) / h;
      if (s > bestSum) { bestSum = s; best = c; }
    }
  }
  return best;
}

/** 按目标宽高比裁切；mode: energy | center | top | bottom | left | right */
export function cropToRatio(img, ratio, mode = "energy") {
  if (!ratio) return img;
  const { w: W, h: H } = img;
  const cur = W / H;
  if (Math.abs(cur - ratio) < 0.002) return img;
  const smallLong = 420;
  const s = Math.min(1, smallLong / Math.max(H, W));
  const st = Math.max(1, Math.round(1 / s));
  const sw = Math.floor(W / st), sh = Math.floor(H / st);
  const small = new Float32Array(sw * sh * 3);
  for (let y = 0; y < sh; y++)
    for (let x = 0; x < sw; x++) {
      const si = (y * st * W + x * st) * 3, di = (y * sw + x) * 3;
      small[di] = img.data[si]; small[di + 1] = img.data[si + 1]; small[di + 2] = img.data[si + 2];
    }
  const smallImg = { w: sw, h: sh, data: small };
  const kx = W / sw, ky = H / sh;
  let x0 = 0, y0 = 0, nw = W, nh = H;
  if (cur > ratio) {
    nw = Math.round(H * ratio);
    if (mode === "center") x0 = Math.floor((W - nw) / 2);
    else if (mode === "left") x0 = 0;
    else if (mode === "right") x0 = W - nw;
    else {
      const winW = Math.max(2, Math.round(nw / kx));
      const e = energyMap(smallImg);
      e.w = sw; e.h = sh;
      x0 = Math.round(bestWindow(e, sh, winW, "x") * kx);
      x0 = clamp(x0, 0, W - nw);
    }
  } else {
    nh = Math.round(W / ratio);
    if (mode === "center") y0 = Math.floor((H - nh) / 2);
    else if (mode === "top") y0 = 0;
    else if (mode === "bottom") y0 = H - nh;
    else {
      const winH = Math.max(2, Math.round(nh / ky));
      const e = energyMap(smallImg);
      e.w = sw; e.h = sh;
      y0 = Math.round(bestWindow(e, winH, sw, "y") * ky);
      y0 = clamp(y0, 0, H - nh);
    }
  }
  const out = new Float32Array(nw * nh * 3);
  for (let y = 0; y < nh; y++) {
    const src = ((y + y0) * W + x0) * 3;
    out.set(img.data.subarray(src, src + nw * 3), y * nw * 3);
  }
  return { w: nw, h: nh, data: out };
}

// ───────────────────────── 分析 / 自动规则 ─────────────────────────

function percentileSorted(sorted, q) {
  const n = sorted.length;
  if (!n) return 0;
  const pos = ((n - 1) * q) / 100;
  const lo = Math.floor(pos), hi = Math.ceil(pos);
  return lo === hi ? sorted[lo] : sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

export function analyze(img) {
  const { w, h, data } = img;
  const step = Math.max(1, Math.round(Math.max(w, h) / 480));
  const sw = Math.ceil(w / step), sh = Math.ceil(h / step);
  const m = sw * sh;
  const lums = new Float32Array(m), sats = new Float32Array(m), hues = new Float32Array(m), vals = new Float32Array(m);
  let k = 0, sumL = 0, sumL2 = 0, sumS = 0, sumV = 0, hiClip = 0, dark = 0;
  for (let y = 0; y < h; y += step) {
    for (let x = 0; x < w; x += step) {
      if (k >= m) break;
      const i = (y * w + x) * 3;
      const r = data[i], g = data[i + 1], b = data[i + 2];
      const l = r * LUMA_R + g * LUMA_G + b * LUMA_B;
      const mx = r > g ? (r > b ? r : b) : g > b ? g : b;
      const mn = r < g ? (r < b ? r : b) : g < b ? g : b;
      const sat = mx > 1e-6 ? (mx - mn) / mx : 0;
      const [hh, ss, vv] = rgbToHsv(r, g, b);
      lums[k] = l; sats[k] = sat; hues[k] = hh; vals[k] = vv;
      sumL += l; sumL2 += l * l; sumS += sat; sumV += vv;
      if (mx >= 0.995) hiClip++;
      if (l < 0.02) dark++;
      k++;
    }
  }
  const n = k;
  const meanL = sumL / n;
  const stdL = Math.sqrt(Math.max(0, sumL2 / n - meanL * meanL));
  const sortL = lums.slice(0, n).sort();
  const sortS = sats.slice(0, n).sort();
  let bN = 0, gN = 0, wN = 0;
  const bHue = [], gHue = [];
  let bS = 0, bV = 0, gS = 0, gV = 0;
  for (let i = 0; i < n; i++) {
    const s = sats[i], hh = hues[i], v = vals[i];
    if (s <= 0.12) continue;
    if (hh >= 185 && hh <= 255) { bN++; bHue.push(hh); bS += s; bV += v; }
    else if (hh >= 60 && hh < 170) { gN++; gHue.push(hh); gS += s; gV += v; }
    if (hh < 55 || hh > 330) wN++;
  }
  const med = (arr) => { if (!arr.length) return null; arr.sort((a, b) => a - b); const mid = arr.length >> 1; return arr.length % 2 ? arr[mid] : (arr[mid - 1] + arr[mid]) / 2; };
  const pct = (arr, q) => (arr.length > 80 ? percentileSorted(arr.slice().sort(), q) : null);
  return {
    width: w, height: h,
    mean_lum: meanL * 100,
    contrast_sd: stdL * 100,
    black_p1: percentileSorted(sortL, 1) * 100,
    black_p5: percentileSorted(sortL, 5) * 100,
    mid_p50: percentileSorted(sortL, 50) * 100,
    white_p95: percentileSorted(sortL, 95) * 100,
    white_p99: percentileSorted(sortL, 99) * 100,
    sat_mean: (sumS / n) * 100,
    sat_p90: percentileSorted(sortS, 90) * 100,
    blue_px: (bN / n) * 100, green_px: (gN / n) * 100, warm_px: (wN / n) * 100,
    blue_hue: bN > 80 ? med(bHue) : null,
    blue_sat: bN > 80 ? (bS / bN) * 100 : null,
    blue_val: bN > 80 ? (bV / bN) * 100 : null,
    green_hue: gN > 80 ? med(gHue) : null,
    green_sat: gN > 80 ? (gS / gN) * 100 : null,
    green_val: gN > 80 ? (gV / gN) * 100 : null,
    hi_clip: (hiClip / n) * 100,
    dark: (dark / n) * 100,
  };
}

/** 与 core.detect_preset 相同的规则 */
export function detectPreset(st) {
  const lum = st.mean_lum, warm = st.warm_px, sky = st.blue_px, green = st.green_px;
  if (lum < 13) return "night_warm";
  if (lum < 26) {
    if (green > 28 && warm < 25) return "moody_rich";
    if (green >= 18 && warm >= 35) return "golden_autumn";
    return "night_warm";
  }
  if (lum < 33 && warm > 50 && sky >= 15) return "night_warm";
  if (warm > 36 && sky < 32 && green < 48) return "golden_autumn";
  return "day_azure";
}

export function autoExposureStops(img, cfg) {
  if (!cfg || cfg.lift_below == null) return 0;
  const { w, h, data } = img;
  const step = Math.max(1, Math.round(Math.max(w, h) / 480));
  const m = Math.ceil(w / step) * Math.ceil(h / step);
  const arr = new Float32Array(m);
  let k = 0;
  for (let y = 0; y < h; y += step)
    for (let x = 0; x < w; x += step) {
      if (k >= m) break;
      const i = (y * w + x) * 3;
      const l = data[i] * LUMA_R + data[i + 1] * LUMA_G + data[i + 2] * LUMA_B;
      arr[k++] = srgbToLinear(l);
    }
  const p95 = percentileSorted(arr.slice(0, k).sort(), 95);
  const p95s = linearToSrgb(p95);
  let stops = 0;
  if (cfg.lift_below != null && p95s < cfg.lift_below) {
    const to = cfg.lift_to != null ? cfg.lift_to : cfg.lift_below + 0.10;
    stops = Math.min(Math.log2(Math.max(srgbToLinear(to), 1e-4) / Math.max(p95, 1e-4)), cfg.max_lift != null ? cfg.max_lift : 0.4);
  }
  if (cfg.pull_above != null && p95s > cfg.pull_above) {
    const to = cfg.pull_to != null ? cfg.pull_to : cfg.pull_above - 0.03;
    stops = -Math.min(Math.log2(Math.max(p95, 1e-4) / Math.max(srgbToLinear(to), 1e-4)), cfg.max_pull != null ? cfg.max_pull : 0.25);
  }
  return clamp(stops, -1, 1);
}

export function autoStrengthScale(st, preset) {
  const tg = preset.targets;
  if (!tg) return 1;
  const rCon = st.contrast_sd / (tg.contrast || 20);
  const rSat = st.sat_mean / (tg.sat || 40);
  const punch = 0.65 * rSat + 0.35 * rCon;
  let scale;
  if (punch <= 0.80) scale = 1;
  else if (punch >= 0.85) scale = 0.5;
  else scale = 1 - (0.5 * (punch - 0.80)) / 0.05;
  return r3(scale);
}

// ───────────────────────── 选择性调色 ─────────────────────────

export function selectiveColor(data, w, h, cfg, strength = 1) {
  if (!cfg || strength <= 0) return data.slice();
  const n = w * h;
  const out = new Float32Array(n * 3);
  const bands = [];
  for (const key of ["sky", "green", "warm"]) if (cfg[key]) bands.push(cfg[key]);
  const nb = bands.length;
  if (!nb) return data.slice();
  // 逐像素、逐色带（顺序 sky → green → warm，与 Python 版一致）；全程标量运算，无数组分配
  for (let p = 0, i = 0; p < n; p++, i += 3) {
    let r = data[i], g = data[i + 1], b = data[i + 2];
    for (let bi = 0; bi < nb; bi++) {
      const band = bands[bi];
      const mx = r > g ? (r > b ? r : b) : g > b ? g : b;
      const mn = r < g ? (r < b ? r : b) : g < b ? g : b;
      const d = mx - mn;
      let hh = 0;
      if (d > 1e-7) {
        if (mx === r) hh = (60 * (g - b)) / d;
        else if (mx === g) hh = (60 * (b - r)) / d + 120;
        else hh = (60 * (r - g)) / d + 240;
        if (hh < 0) hh += 360;
      }
      const ss = mx > 1e-6 ? d / mx : 0;
      const vv = mx;
      const lo = band.lo != null ? band.lo : 185, hi = band.hi != null ? band.hi : 252;
      const feather = band.feather != null ? band.feather : 18;
      let wt = smoothstep(lo - feather, lo, hh) * (1 - smoothstep(hi, hi + feather, hh));
      const smin = band.sat_min != null ? band.sat_min : 0.1;
      wt *= smoothstep(smin, smin + 0.1, ss);
      const vmin = band.val_min != null ? band.val_min : 0.06;
      wt *= smoothstep(vmin, vmin + 0.08, vv);
      if (wt <= 1e-5) continue;
      const shift = band.shift != null ? band.shift : 0;
      const satK = band.sat != null ? band.sat : 1, valK = band.val != null ? band.val : 1;
      let dh = ((band.hue != null ? band.hue : 0) - hh + 180) % 360;
      if (dh < 0) dh += 360;
      dh -= 180;
      let nh = hh + wt * shift * strength * dh;
      let ns = ss * (1 + wt * (satK - 1) * strength);
      let nv = vv * (1 + wt * (valK - 1) * strength);
      ns = ns < 0 ? 0 : ns > 1 ? 1 : ns;
      nv = nv < 0 ? 0 : nv > 1 ? 1 : nv;
      const h6 = (((nh % 360) + 360) % 360) / 60;
      const ii = Math.floor(h6) % 6, f = h6 - Math.floor(h6);
      const pv = nv * (1 - ns), qv = nv * (1 - ns * f), tv = nv * (1 - ns * (1 - f));
      switch (ii) {
        case 0: r = nv; g = tv; b = pv; break;
        case 1: r = qv; g = nv; b = pv; break;
        case 2: r = pv; g = nv; b = tv; break;
        case 3: r = pv; g = qv; b = nv; break;
        case 4: r = tv; g = pv; b = nv; break;
        default: r = nv; g = pv; b = qv;
      }
      r = r < 0 ? 0 : r > 1 ? 1 : r;
      g = g < 0 ? 0 : g > 1 ? 1 : g;
      b = b < 0 ? 0 : b > 1 ? 1 : b;
    }
    out[i] = r; out[i + 1] = g; out[i + 2] = b;
  }
  return out;
}

// ───────────────────────── 后处理算子（线性空间） ─────────────────────────

function applyHalation(lin, w, h, threshold, radiusFrac, tint, strength) {
  if (strength <= 0) return;
  const n = w * h;
  const sigma = Math.max(1, radiusFrac * Math.min(w, h));
  const src = new Float32Array(n * 3);
  const inv = 1 / Math.max(1e-6, 1 - threshold);
  for (let p = 0, i = 0; p < n; p++, i += 3) {
    const l = lin[i] * LUMA_R + lin[i + 1] * LUMA_G + lin[i + 2] * LUMA_B;
    const m = clamp((l - threshold) * inv, 0, 1);
    src[i] = clamp(lin[i], 0, 1) * m;
    src[i + 1] = clamp(lin[i + 1], 0, 1) * m;
    src[i + 2] = clamp(lin[i + 2], 0, 1) * m;
  }
  const glow = gaussBlur(src, w, h, 3, sigma);
  const tr = tint[0] * strength, tg = tint[1] * strength, tb = tint[2] * strength;
  for (let i = 0; i < n * 3; i += 3) {
    const br = lin[i], bg = lin[i + 1], bb = lin[i + 2];
    const gr = glow[i] * tr, gg = glow[i + 1] * tg, gb = glow[i + 2] * tb;
    lin[i] = br + gr - clamp(br, 0, 1) * gr;
    lin[i + 1] = bg + gg - clamp(bg, 0, 1) * gg;
    lin[i + 2] = bb + gb - clamp(bb, 0, 1) * gb;
  }
}

// 双线性重采样（用于色散/畸变，边界 reflect-101）
function sampleBilinear(data, w, h, ch, x, y, out, oi, c) {
  const refl = (i, n) => { while (i < 0 || i >= n) i = i < 0 ? -i : 2 * n - 2 - i; return i; };
  const x0 = Math.floor(x), y0 = Math.floor(y);
  const fx = x - x0, fy = y - y0;
  const xa = refl(x0, w), xb = refl(x0 + 1, w), ya = refl(y0, h), yb = refl(y0 + 1, h);
  const v00 = data[(ya * w + xa) * ch + c], v10 = data[(ya * w + xb) * ch + c];
  const v01 = data[(yb * w + xa) * ch + c], v11 = data[(yb * w + xb) * ch + c];
  out[oi] = (v00 * (1 - fx) + v10 * fx) * (1 - fy) + (v01 * (1 - fx) + v11 * fx) * fy;
}

function applyChromaticAberration(srgb, w, h, amount) {
  if (!amount) return;
  const n = w * h;
  const cx = (w - 1) / 2, cy = (h - 1) / 2;
  const out = new Float32Array(n * 3);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const o = (y * w + x) * 3;
      const dx = x - cx, dy = y - cy;
      sampleBilinear(srgb, w, h, 3, cx + dx / (1 + amount), cy + dy / (1 + amount), out, o, 0);
      out[o + 1] = srgb[o + 1];
      sampleBilinear(srgb, w, h, 3, cx + dx / (1 - amount), cy + dy / (1 - amount), out, o + 2, 2);
    }
  srgb.set(out);
}

function applyDistortion(srgb, w, h, k) {
  if (!k) return;
  const n = w * h;
  const cx = (w - 1) / 2, cy = (h - 1) / 2;
  const norm = Math.hypot(cx, cy);
  const out = new Float32Array(n * 3);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const dx = (x - cx) / norm, dy = (y - cy) / norm;
      const f = 1 + k * (dx * dx + dy * dy);
      const mx = cx + (x - cx) * f, my = cy + (y - cy) * f;
      const o = (y * w + x) * 3;
      sampleBilinear(srgb, w, h, 3, mx, my, out, o, 0);
      sampleBilinear(srgb, w, h, 3, mx, my, out, o + 1, 1);
      sampleBilinear(srgb, w, h, 3, mx, my, out, o + 2, 2);
    }
  srgb.set(out);
}

// ───────────────────────── 颗粒 ─────────────────────────

function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function makeNormal(rng) {
  let spare = null;
  return () => {
    if (spare !== null) { const v = spare; spare = null; return v; }
    let u = 0, v = 0, s = 0;
    do { u = rng() * 2 - 1; v = rng() * 2 - 1; s = u * u + v * v; } while (s >= 1 || s === 0);
    const m = Math.sqrt((-2 * Math.log(s)) / s);
    spare = v * m;
    return u * m;
  };
}

function upsampleBilinear(src, sw, sh, ch, dw, dh) {
  const out = new Float32Array(dw * dh * ch);
  const rx = sw / dw, ry = sh / dh;
  for (let y = 0; y < dh; y++) {
    const fy = (y + 0.5) * ry - 0.5;
    const y0 = Math.floor(fy), ty = fy - y0;
    const ya = clamp(y0, 0, sh - 1), yb = clamp(y0 + 1, 0, sh - 1);
    for (let x = 0; x < dw; x++) {
      const fx = (x + 0.5) * rx - 0.5;
      const x0 = Math.floor(fx), tx = fx - x0;
      const xa = clamp(x0, 0, sw - 1), xb = clamp(x0 + 1, 0, sw - 1);
      for (let c = 0; c < ch; c++) {
        const v00 = src[(ya * sw + xa) * ch + c], v10 = src[(ya * sw + xb) * ch + c];
        const v01 = src[(yb * sw + xa) * ch + c], v11 = src[(yb * sw + xb) * ch + c];
        out[(y * dw + x) * ch + c] = (v00 * (1 - tx) + v10 * tx) * (1 - ty) + (v01 * (1 - tx) + v11 * tx) * ty;
      }
    }
  }
  return out;
}

function applyGrain(srgb, w, h, lumaAmt, chromaAmt, size, floor, seed) {
  if (lumaAmt <= 0 && chromaAmt <= 0) return;
  const longEdge = Math.max(w, h);
  const scale = Math.min(1, (1024 / Math.max(0.25, size)) / longEdge);
  const lh = Math.max(2, Math.round(h * scale)), lw = Math.max(2, Math.round(w * scale));
  const rng = mulberry32((seed >>> 0) || 1);
  const nrm = makeNormal(rng);
  const lumaN = upsampleBilinear(Float32Array.from({ length: lw * lh }, () => nrm()), lw, lh, 1, w, h);
  const chromaSrc = new Float32Array(lw * lh * 3);
  for (let i = 0; i < chromaSrc.length; i++) chromaSrc[i] = nrm();
  const chromaN = upsampleBilinear(chromaSrc, lw, lh, 3, w, h);
  const n = w * h;
  for (let p = 0, i = 0; p < n; p++, i += 3) {
    const lum = clamp(srgb[i] * LUMA_R + srgb[i + 1] * LUMA_G + srgb[i + 2] * LUMA_B, 0, 1);
    let mid = 1 - (2 * lum - 1) * (2 * lum - 1);
    mid = floor + (1 - floor) * mid;
    const ln = lumaAmt * lumaN[p] * mid;
    const k = chromaAmt * mid;
    srgb[i] = clamp01(srgb[i] + ln + k * chromaN[i]);
    srgb[i + 1] = clamp01(srgb[i + 1] + ln + k * chromaN[i + 1]);
    srgb[i + 2] = clamp01(srgb[i + 2] + ln + k * chromaN[i + 2]);
  }
}

// ───────────────────────── 主流程 ─────────────────────────

/**
 * 处理一张图。opts: { strength=1, autoExposure=true, autoStrength=true, selective=true, seed=0, skipGrain=false }
 * 返回 { img, info }
 */
export function processImage(img, preset, opts = {}) {
  const { strength = 1, autoExposure = true, autoStrength = true, selective = true, seed = 0, skipGrain = false } = opts;
  const { w, h } = img;
  const n = w * h;
  const src = img.data;
  const th = preset.theme;
  const info = {};

  let stops = th.exposure.stops || 0;
  if (autoExposure && preset.auto_exposure && Object.keys(preset.auto_exposure).length) {
    const auto = autoExposureStops(img, preset.auto_exposure);
    stops = clamp(stops + auto, -4, 4);
    info.auto_stops = r2(auto);
  }
  const scale = autoStrength && preset.targets ? autoStrengthScale(analyze(img), preset) : 1;
  const eff = strength * scale;
  info.auto_scale = scale;
  info.strength = r3(eff);
  if (eff <= 0) return { img: cloneImage(img), info };

  // 1) 选择性调色（sRGB 空间）
  const x = selective && preset.selective ? selectiveColor(src, w, h, preset.selective, eff) : src.slice();

  // 2) sRGB → 线性
  for (let i = 0; i < n * 3; i++) x[i] = s2lFast(x[i]);

  // 3) 白平衡
  const wb = th.white_balance;
  if (wb.temp !== 0 || wb.tint !== 0) {
    const m = whiteBalanceMatrix(wb.temp, wb.tint);
    for (let i = 0; i < n * 3; i += 3) {
      const r = x[i], g = x[i + 1], b = x[i + 2];
      x[i] = m[0] * r + m[1] * g + m[2] * b;
      x[i + 1] = m[3] * r + m[4] * g + m[5] * b;
      x[i + 2] = m[6] * r + m[7] * g + m[8] * b;
    }
  }

  // 4) 曝光
  if (stops !== 0) {
    const k = Math.pow(2, stops);
    for (let i = 0; i < n * 3; i++) x[i] *= k;
  }

  // 5) 高光滚降
  const hr = th.highlight_rolloff;
  if (hr.strength > 0) {
    const knee = hr.knee, s = hr.strength;
    for (let i = 0; i < n * 3; i++) {
      const v = x[i];
      if (v > knee) x[i] = knee + (v - knee) / (1 + s * (v - knee));
    }
  }

  // 6) Lift / Gamma / Gain（预设均为中性；非中性时才执行）
  const lgg = th.lift_gamma_gain;
  if (lgg && (lgg.lift.some((v) => v !== 0) || lgg.gain.some((v) => v !== 1) || lgg.gamma.some((v) => v !== 1))) {
    const { lift, gamma, gain } = lgg;
    const neutralG = gamma[0] === 1 && gamma[1] === 1 && gamma[2] === 1;
    for (let i = 0; i < n * 3; i += 3) {
      for (let c = 0; c < 3; c++) {
        let v = Math.max(x[i + c] * gain[c] + lift[c], 0);
        if (!neutralG) v = Math.pow(v, 1 / gamma[c]);
        x[i + c] = v;
      }
    }
  }

  // 7) 分离色调
  const st = th.split_toning;
  if (st.strength > 0 && (st.shadow.some((v) => v !== 0) || st.highlight.some((v) => v !== 0))) {
    const sh = st.shadow, hi = st.highlight, s = st.strength;
    for (let i = 0; i < n * 3; i += 3) {
      const l = clamp(x[i] * LUMA_R + x[i + 1] * LUMA_G + x[i + 2] * LUMA_B, 0, 1);
      const sw = (1 - l) * (1 - l) * s, hw = l * l * s;
      x[i] += sw * sh[0] + hw * hi[0];
      x[i + 1] += sw * sh[1] + hw * hi[1];
      x[i + 2] += sw * sh[2] + hw * hi[2];
    }
  }

  // 8) S 曲线
  const tc = th.tone_curve;
  if (tc.strength > 0) {
    const a = tc.strength * 4, piv = tc.pivot;
    const t0 = Math.tanh(-a * piv), t1 = Math.tanh(a * (1 - piv));
    const k = 1 / (t1 - t0);
    for (let i = 0; i < n * 3; i++) {
      const v = (Math.tanh(a * (x[i] - piv)) - t0) * k;
      x[i] = v < 0 ? 0 : v;
    }
  }

  // 9) 鲜艳度 + 饱和（线性空间，与 postfx 一致）
  const vs = th.vibrance;
  if (vs.saturation !== 1 || vs.vibrance !== 0) {
    const sat = vs.saturation, vib = vs.vibrance, skinP = vs.skin_protect != null ? vs.skin_protect : 0.5;
    for (let i = 0; i < n * 3; i += 3) {
      let r = x[i], g = x[i + 1], b = x[i + 2];
      const luma = r * LUMA_R + g * LUMA_G + b * LUMA_B;
      if (sat !== 1) { r = luma + sat * (r - luma); g = luma + sat * (g - luma); b = luma + sat * (b - luma); }
      if (vib !== 0) {
        const cr = clamp01(r), cg = clamp01(g), cb = clamp01(b);
        const mx = cr > cg ? (cr > cb ? cr : cb) : cg > cb ? cg : cb;
        const mn = cr < cg ? (cr < cb ? cr : cb) : cg < cb ? cg : cb;
        let wt = 1 - (mx - mn) / (mx + 1e-6);
        if (skinP > 0 && cr > cg && cg > cb && cr - cb > 0.02) wt *= 1 - skinP;
        const k = 1 + vib * wt;
        r = luma + k * (r - luma); g = luma + k * (g - luma); b = luma + k * (b - luma);
      }
      x[i] = r; x[i + 1] = g; x[i + 2] = b;
    }
  }

  // 10) 光晕（线性）
  const ha = th.halation;
  if (ha.strength > 0) applyHalation(x, w, h, ha.threshold, ha.radius_frac, ha.tint, ha.strength);

  // 11) 线性 → sRGB
  for (let i = 0; i < n * 3; i++) x[i] = l2sFast(x[i]);

  // 12) 镜头畸变 / 色散（预设默认 0）
  if (th.distortion && th.distortion.k) applyDistortion(x, w, h, th.distortion.k);
  if (th.chromatic_aberration && th.chromatic_aberration.amount) applyChromaticAberration(x, w, h, th.chromatic_aberration.amount);

  // 13) 暗角
  const vg = th.vignette;
  if (vg.strength > 0) {
    const cx = (w - 1) / 2, cy = (h - 1) / 2;
    const norm = Math.hypot(cx, cy);
    const round = vg.roundness != null ? vg.roundness : 1;
    const feather = vg.feather != null ? vg.feather : 0.5;
    for (let y = 0; y < h; y++)
      for (let x2 = 0; x2 < w; x2++) {
        const rr = Math.hypot((x2 - cx) * round, y - cy) / norm;
        let t = (rr - feather) / Math.max(1e-6, 1 - feather);
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        const fall = t * t * (3 - 2 * t);
        const v = 1 - vg.strength * fall;
        const i = (y * w + x2) * 3;
        x[i] *= v; x[i + 1] *= v; x[i + 2] *= v;
      }
  }

  // 14) 黑位
  const bp = th.black_point;
  if (bp.lift > 0) {
    const l = bp.lift;
    for (let i = 0; i < n * 3; i++) x[i] = l + (1 - l) * x[i];
  }

  // 15) 清晰度（亮度细节）
  const cl = th.clarity;
  if (cl.amount !== 0) {
    const sigma = Math.max(1, cl.radius_frac * Math.min(w, h));
    const luma = new Float32Array(n);
    for (let p = 0, i = 0; p < n; p++, i += 3) luma[p] = x[i] * LUMA_R + x[i + 1] * LUMA_G + x[i + 2] * LUMA_B;
    const blur = gaussBlur(luma, w, h, 1, sigma);
    const amt = cl.amount;
    for (let p = 0, i = 0; p < n; p++, i += 3) {
      const d = amt * (luma[p] - blur[p]);
      x[i] = clamp01(x[i] + d); x[i + 1] = clamp01(x[i + 1] + d); x[i + 2] = clamp01(x[i + 2] + d);
    }
  }

  // 16) 颗粒
  const gr = th.grain;
  if (!skipGrain && (gr.luma > 0 || gr.chroma > 0)) applyGrain(x, w, h, gr.luma, gr.chroma, gr.size, gr.floor != null ? gr.floor : 0.1, seed);

  // 17) 锐化
  const sh = th.sharpen;
  if (sh.amount > 0) {
    const sigma = Math.max(0.5, sh.radius_frac * Math.min(w, h));
    const blur = gaussBlur(x, w, h, 3, sigma);
    const amt = sh.amount;
    for (let i = 0; i < n * 3; i++) x[i] = clamp01(x[i] + amt * (x[i] - blur[i]));
  }

  // 18) 裁剪 + 整体力度混合
  for (let i = 0; i < n * 3; i++) {
    let v = x[i];
    if (eff !== 1) v = src[i] + eff * (v - src[i]);
    x[i] = clamp01(v);
  }
  return { img: { w, h, data: x }, info };
}

// ───────────────────────── AI 自动调参（闭环拟合） ─────────────────────────

const FIT_DEFAULT = { sat: 1.35, con: 1.10, blue_sat: 1.30, blue_val: 0.88, green_sat: 1.30 };

/** 自动调参的目标：预设的「明显度倍率」profile（presets/*.yaml 的 fit:，由训练得到）× 当前力度 scale。
 *  输出/输入的目标倍率随 scale 线性缩放（scale<1 时不硬推到满力水平）。st0 用原尺寸图的统计。 */
function fitTargets(st0, preset, scale) {
  const hasGreen = st0.green_px >= 6 && st0.green_sat != null && st0.green_val != null;
  const hasBlue = st0.blue_px >= 1.2 && st0.blue_sat != null && st0.blue_val != null;
  const f = { ...FIT_DEFAULT, ...(preset.fit || {}) };
  const sc = clamp(scale == null ? 1 : scale, 0.4, 1.2);
  const ratio = (k) => 1 + (f[k] - 1) * sc;
  return {
    hasGreen, hasBlue,
    desiredSat: clamp(Math.max(st0.sat_mean * ratio("sat"), Math.min(48, st0.sat_mean + 12)), 30, 66),
    targetCon: clamp(Math.max(preset.targets.contrast, st0.contrast_sd * ratio("con")), 14, 36),
    targetGSat: hasGreen ? clamp(st0.green_sat * ratio("green_sat"), 32, 92) : 0,
    targetGVal: hasGreen ? clamp(Math.min(st0.green_val * 0.92, 29), 14, 30) : 0,
    targetBSat: hasBlue ? clamp(st0.blue_sat * ratio("blue_sat"), 28, 88) : 0,
    targetBVal: hasBlue ? clamp(st0.blue_val * ratio("blue_val"), 6, 92) : 0,
    clipTarget: Math.max(2.5, st0.hi_clip * 1.8),
  };
}

function fitError(st, t, st0) {
  let e = Math.abs(st.sat_mean - t.desiredSat) / 8 + Math.abs(st.contrast_sd - t.targetCon) / 5;
  if (t.hasGreen) e += Math.abs(st.green_sat - t.targetGSat) / 10;
  if (t.hasBlue) e += Math.abs(st.blue_sat - t.targetBSat) / 10 + Math.abs(st.blue_val - t.targetBVal) / 9;
  e += Math.max(0, st.white_p99 - 99.4) * 1.5 + Math.max(0, st.hi_clip - t.clipTarget) * 0.8;
  e += Math.max(0, st0.mean_lum - 9 - st.mean_lum) / 8;
  return e;
}

const FIT_SUMMARY_KEYS = ["mean_lum", "contrast_sd", "sat_mean", "sat_p90", "green_sat", "green_val", "blue_sat", "white_p99", "hi_clip"];

function fitStats(st) {
  const o = {};
  for (const k of FIT_SUMMARY_KEYS) if (st[k] != null) o[k] = Math.round(st[k] * 10) / 10;
  return o;
}

/**
 * AI 自动调参：按画面统计选预设 → 小尺寸闭环迭代 → 原尺寸再精修 → 贴近参考风格。
 * opts.full: 原尺寸图（提供后会在原尺寸上再精修 1–3 轮，最终指标更准）；opts.trace: 记录每轮指标。
 * 返回 { preset, info }；preset 可直接交给 processImage（auto_exposure 已清空，曝光折算进 exposure.stops）。
 */
export function autoFit(img, baseName = "auto", opts = {}) {
  const full = opts.full || img;
  const st0 = analyze(img);
  const st0Full = full === img ? st0 : analyze(full);
  const picked = baseName && baseName !== "auto" ? baseName : detectPreset(st0);
  const base = PRESETS[picked];
  if (!base) throw new Error("未知预设: " + baseName);
  const p = clonePreset(base);
  const th = p.theme, sel = p.selective || {};

  const autoStop = p.auto_exposure && Object.keys(p.auto_exposure).length ? autoExposureStops(full, p.auto_exposure) : 0;
  const scale = autoStrengthScale(st0, p);
  const t = fitTargets(st0Full, p, scale);

  const init = {
    vib: th.vibrance.vibrance,
    satMul: th.vibrance.saturation,
    gSat: sel.green ? sel.green.sat : 1,
    gVal: sel.green ? sel.green.val : 1,
    bSat: sel.sky ? sel.sky.sat : 1,
    bVal: sel.sky ? sel.sky.val : 1,
    exp: (th.exposure.stops || 0) + autoStop,
    hlStr: th.highlight_rolloff.strength,
    tc: th.tone_curve.strength,
  };
  const baseHlStr = th.highlight_rolloff.strength, baseHlKnee = th.highlight_rolloff.knee;
  const k = { ...init };

  const write = () => {
    th.vibrance.vibrance = k.vib;
    th.vibrance.saturation = k.satMul;
    if (sel.green) { sel.green.sat = k.gSat; sel.green.val = k.gVal; }
    if (sel.sky) { sel.sky.sat = k.bSat; sel.sky.val = k.bVal; }
    th.exposure.stops = k.exp;
    th.highlight_rolloff.strength = k.hlStr;
    th.highlight_rolloff.knee = clamp(baseHlKnee - 0.35 * (k.hlStr - baseHlStr), 0.58, 0.85);
    th.tone_curve.strength = k.tc;
  };

  const runOpts = { strength: scale, autoExposure: false, autoStrength: false, seed: 7, skipGrain: true };
  const evaluate = (im) => {
    write();
    const out = processImage(im, p, runOpts);
    return analyze(out.img);
  };

  const step = (st, isFull) => {
    const eSat = t.desiredSat - st.sat_mean;
    k.vib = clamp(k.vib + clamp(0.006 * eSat, -0.025, 0.03), 0, 0.5);
    k.satMul = clamp(k.satMul + clamp(0.008 * eSat, -0.03, 0.04), 0.92, 1.32);
    if (t.hasGreen) {
      k.gSat = clamp(k.gSat + clamp(0.02 * (t.targetGSat - st.green_sat), -0.06, 0.1), 0.9, 2.2);
      k.gVal = clamp(k.gVal + clamp(0.008 * (t.targetGVal - st.green_val), -0.03, 0.02), 0.78, 1.02);
    }
    if (t.hasBlue) {
      k.bSat = clamp(k.bSat + clamp(0.028 * (t.targetBSat - st.blue_sat), -0.1, 0.16), 0.9, 2.2);
      k.bVal = clamp(k.bVal + clamp(0.008 * (t.targetBVal - st.blue_val), -0.03, 0.02), 0.78, 1.02);
    }
    const p99Lim = isFull ? 99.0 : 97.0;
    const clipLim = isFull ? t.clipTarget : t.clipTarget * 0.7;
    if (st.white_p99 > p99Lim || st.hi_clip > clipLim) {
      k.exp = clamp(k.exp - (isFull ? 0.03 : 0.04), -0.35, 0.15);
      k.hlStr = clamp(k.hlStr + 0.05, 0, 0.8);
    } else if (st.white_p99 < 92 && st.mean_lum < st0.mean_lum - 7) {
      k.exp = clamp(k.exp + 0.02, -0.35, 0.15);
    }
    k.tc = clamp(k.tc + clamp(0.008 * (t.targetCon - st.contrast_sd), -0.03, 0.03), 0.12, 0.62);
  };

  const trace = [];
  let bestSmall = { ...k }, bestSmallErr = Infinity;
  for (let it = 0; it < 7; it++) {
    const st = evaluate(img);
    const err = fitError(st, t, st0);
    trace.push({ size: "small", err: r3(err), stats: fitStats(st), k: { ...k } });
    if (err < bestSmallErr) { bestSmallErr = err; bestSmall = { ...k }; }
    if (err < 0.25) break;
    step(st, false);
  }
  Object.assign(k, bestSmall);

  write();
  let finalStats = evaluate(full);
  let finalErr = fitError(finalStats, t, st0Full);
  if (full !== img && opts.refine !== false) {
    let best = { ...k }, bestErr = finalErr, bestStats = finalStats;
    for (let it = 0; it < 3; it++) {
      trace.push({ size: "full", err: r3(finalErr), stats: fitStats(finalStats), k: { ...k } });
      if (finalErr < 0.28) break;
      step(finalStats, true);
      finalStats = evaluate(full);
      finalErr = fitError(finalStats, t, st0Full);
      if (finalErr < bestErr) { bestErr = finalErr; best = { ...k }; bestStats = finalStats; }
    }
    Object.assign(k, best);
    finalStats = bestStats;
    finalErr = bestErr;
  }
  write();

  // 关闭 auto_exposure（已折进 exposure.stops），保留 targets 供力度缩放
  p.auto_exposure = {};

  const changed = [];
  const diff = (name, label, a, b, digits = 2) => { if (Math.abs(a - b) > 0.5 * Math.pow(10, -digits)) changed.push({ name, label, from: +a.toFixed(digits), to: +b.toFixed(digits) }); };
  diff("vibrance", "鲜艳度", init.vib, k.vib);
  diff("saturation", "整体饱和", init.satMul, k.satMul);
  if (t.hasGreen) { diff("green.sat", "绿植饱和", init.gSat, k.gSat); diff("green.val", "绿植明度", init.gVal, k.gVal); }
  if (t.hasBlue) { diff("sky.sat", "蓝天饱和", init.bSat, k.bSat); diff("sky.val", "蓝天明度", init.bVal, k.bVal); }
  diff("exposure", "曝光(档)", init.exp, k.exp);
  diff("highlight", "高光滚降", init.hlStr, k.hlStr);
  diff("tone_curve", "S曲线", init.tc, k.tc);

  const score = Math.round(clamp(100 - finalErr * 10, 0, 99));
  return {
    preset: p,
    info: {
      picked, baseName: picked, scale, auto_stops: r2(autoStop),
      score, changed, targets: t, input: st0, fitted: fitStats(finalStats),
      iterations: trace.length, trace: opts.trace ? trace : undefined,
    },
  };
}

// ───────────────────────── 预设 → YAML（与 presets/*.yaml 同格式） ─────────────────────────

const fnum = (v, d = 4) => { let s = (+v).toFixed(d).replace(/0+$/, "").replace(/\.$/, ""); return s === "-0" ? "0" : s; };
const bandYaml = (b) => (b ? `{ hue: ${fnum(b.hue, 1)}, sat: ${fnum(b.sat, 3)}, val: ${fnum(b.val, 3)}, shift: ${fnum(b.shift, 2)}, lo: ${fnum(b.lo, 0)}, hi: ${fnum(b.hi, 0)}, sat_min: ${fnum(b.sat_min, 2)} }` : "{}");

/** 把工作预设导出成与 presets/*.yaml 相同结构的 YAML 文本（可用于 `ins.py run -p 文件.yaml`） */
export function presetToYaml(p, name = "custom_preset", header = "") {
  const th = p.theme;
  const L = [];
  if (header) L.push(...header.split("\n").map((s) => "# " + s));
  L.push(`name: ${String(name).replace(/[^a-zA-Z0-9_\-]/g, "_")}`);
  L.push(`label: 自定义 · ${p.label}`);
  L.push(`tagline: ${p.tagline || ""}`);
  L.push(`when: ${p.when || "由工作台导出"}`);
  L.push(`targets: { contrast: ${fnum(p.targets.contrast, 1)}, sat: ${fnum(p.targets.sat, 1)} }`);
  L.push("auto_exposure: {}");
  L.push("selective:");
  L.push(`  sky:   ${bandYaml(p.selective && p.selective.sky)}`);
  L.push(`  green: ${bandYaml(p.selective && p.selective.green)}`);
  L.push("postfx:");
  L.push(`  white_balance: { temp: ${fnum(th.white_balance.temp)}, tint: ${fnum(th.white_balance.tint)} }`);
  L.push(`  exposure: { stops: ${fnum(th.exposure.stops)} }`);
  L.push(`  highlight_rolloff: { knee: ${fnum(th.highlight_rolloff.knee)}, strength: ${fnum(th.highlight_rolloff.strength)} }`);
  L.push("  lift_gamma_gain:");
  L.push("    lift: [0.0, 0.0, 0.0]");
  L.push("    gamma: [1.0, 1.0, 1.0]");
  L.push("    gain: [1.0, 1.0, 1.0]");
  L.push("  split_toning:");
  L.push(`    shadow: [${th.split_toning.shadow.map((v) => fnum(v, 4)).join(", ")}]`);
  L.push(`    highlight: [${th.split_toning.highlight.map((v) => fnum(v, 4)).join(", ")}]`);
  L.push(`    strength: ${fnum(th.split_toning.strength)}`);
  L.push(`  tone_curve: { strength: ${fnum(th.tone_curve.strength)}, pivot: ${fnum(th.tone_curve.pivot)} }`);
  L.push(`  vibrance: { vibrance: ${fnum(th.vibrance.vibrance)}, saturation: ${fnum(th.vibrance.saturation)}, skin_protect: ${fnum(th.vibrance.skin_protect)} }`);
  L.push(`  halation: { threshold: ${fnum(th.halation.threshold)}, radius_frac: ${fnum(th.halation.radius_frac)}, tint: [${th.halation.tint.map((v) => fnum(v, 2)).join(", ")}], strength: ${fnum(th.halation.strength)} }`);
  L.push("  distortion: { k: 0.0 }");
  L.push(`  chromatic_aberration: { amount: ${fnum(th.chromatic_aberration.amount, 4)} }`);
  L.push(`  vignette: { strength: ${fnum(th.vignette.strength)}, feather: ${fnum(th.vignette.feather)} }`);
  L.push(`  black_point: { lift: ${fnum(th.black_point.lift)} }`);
  L.push(`  clarity: { amount: ${fnum(th.clarity.amount)}, radius_frac: ${fnum(th.clarity.radius_frac)} }`);
  L.push(`  grain: { luma: ${fnum(th.grain.luma)}, chroma: ${fnum(th.grain.chroma)}, size: ${fnum(th.grain.size, 2)}, floor: ${fnum(th.grain.floor, 2)} }`);
  L.push(`  sharpen: { amount: ${fnum(th.sharpen.amount)}, radius_frac: ${fnum(th.sharpen.radius_frac, 4)}, halo: ${fnum(th.sharpen.halo)} }`);
  L.push("  jpeg: { quality: 93, cycles: 0 }");
  return L.join("\n") + "\n";
}

export { PRESETS };
