// app.js — INS 修图工作台：拖放 → 裁切 → AI 自动调参 → 实时调参/对比 → 下载成片 / 对比图 / 预设 YAML
import * as E from "./engine.js";
import { PRESETS, PRESET_ORDER, clonePreset } from "./presets.js";

const $ = (s) => document.querySelector(s);
const cvBefore = $("#cvBefore");
const cvAfter = $("#cvAfter");
const ba = $("#ba");
const tick = () => new Promise((r) => setTimeout(r, 16));

const state = {
  full: null, preview: null, small: null, refine: null,
  baseName: "auto", preset: null, refPreset: null, fitted: false,
  params: { strength: 1, autoStrength: true, autoExposure: true },
  statsBefore: null, statsAfter: null,
  info: null, lastFitMs: 0, seed: 20261215, fileName: "photo",
  loaded: false,
};

// ───────────────────────── 小工具 ─────────────────────────

let busyN = 0;
function showBusy(on, text) {
  busyN = Math.max(0, busyN + (on ? 1 : -1));
  $("#busy").classList.toggle("hidden", busyN === 0);
  if (text) $("#busyText").textContent = text;
}
let toastTimer = null;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2200);
}
function fmt(v, d = 1) { return v == null || Number.isNaN(v) ? "—" : v.toFixed(d); }

// ───────────────────────── 图像 ↔ canvas ─────────────────────────

function putImage(canvas, img) {
  canvas.width = img.w; canvas.height = img.h;
  const ctx = canvas.getContext("2d");
  const id = ctx.createImageData(img.w, img.h);
  const d = id.data, src = img.data;
  for (let i = 0, j = 0; i < src.length; i += 3, j += 4) {
    d[j] = src[i] * 255; d[j + 1] = src[i + 1] * 255; d[j + 2] = src[i + 2] * 255; d[j + 3] = 255;
  }
  ctx.putImageData(id, 0, 0);
}
function imageToCanvas(img) {
  const c = document.createElement("canvas");
  c.width = img.w; c.height = img.h;
  const ctx = c.getContext("2d");
  const id = ctx.createImageData(img.w, img.h);
  const d = id.data, src = img.data;
  for (let i = 0, j = 0; i < src.length; i += 3, j += 4) {
    d[j] = src[i] * 255; d[j + 1] = src[i + 1] * 255; d[j + 2] = src[i + 2] * 255; d[j + 3] = 255;
  }
  ctx.putImageData(id, 0, 0);
  return c;
}
function canvasToImg(canvas) {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const id = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const img = { w: canvas.width, h: canvas.height, data: new Float32Array(canvas.width * canvas.height * 3) };
  for (let i = 0, j = 0; i < img.data.length; i += 3, j += 4) {
    img.data[i] = id.data[j] / 255; img.data[i + 1] = id.data[j + 1] / 255; img.data[i + 2] = id.data[j + 2] / 255;
  }
  return img;
}
function resizeViaCanvas(img, tw, th) {
  const src = imageToCanvas(img);
  const c = document.createElement("canvas");
  c.width = tw; c.height = th;
  const ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
  ctx.drawImage(src, 0, 0, tw, th);
  return canvasToImg(c);
}

// ───────────────────────── 读图流程 ─────────────────────────

async function fileFromURL(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error("加载失败 " + r.status);
  return await r.blob();
}

async function loadBlob(blob, name) {
  state.loaded = false;
  showBusy(true, "读取照片…");
  await tick();
  try {
    const url = URL.createObjectURL(blob);
    const imgEl = new Image();
    imgEl.src = url;
    await imgEl.decode();
    const sw = imgEl.naturalWidth, sh = imgEl.naturalHeight;
    const cap = 2400;
    const sc = Math.min(1, cap / Math.max(sw, sh));
    const cw = Math.max(1, Math.round(sw * sc)), chh = Math.max(1, Math.round(sh * sc));
    const c = document.createElement("canvas");
    c.width = cw; c.height = chh;
    const ctx = c.getContext("2d", { willReadFrequently: true });
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(imgEl, 0, 0, cw, chh);
    URL.revokeObjectURL(url);
    const src = canvasToImg(c);

    // 4:5 能量取景裁切 → 成品尺寸（≤1350 长边，小图不放大）
    const cropped = E.cropToRatio(src, 0.8, "energy");
    const th = Math.min(1350, cropped.h), tw = Math.round(th * 0.8);
    let full;
    if (cropped.h === th && cropped.w === tw) full = cropped;
    else full = resizeViaCanvas(cropped, tw, th);

    state.full = full;
    state.preview = E.resizeArea(full, Math.round(tw * 2 / 3), Math.round(th * 2 / 3));
    state.small = E.resizeArea(full, 432, Math.round(432 * 1.25));
    state.refine = th > 1200 ? E.resizeArea(full, 864, 1080) : full;
    state.statsBefore = E.analyze(full);
    state.fileName = (name || "photo").replace(/\.[a-z0-9]+$/i, "");
    state.seed = 20261215;
    putImage(cvBefore, full);
    $("#drop").classList.add("hidden");
    $("#studio").classList.remove("hidden");
    $("#preset").value = "auto";
    state.loaded = true;
    await tick();
    await runAIFit("auto");
  } catch (e) {
    console.error(e);
    toast("读图失败：" + (e && e.message ? e.message : e));
  } finally {
    showBusy(false);
  }
}

// ───────────────────────── 渲染 ─────────────────────────

function render(full = true) {
  if (!state.full || !state.preset) return;
  const srcImg = full ? state.full : state.preview;
  const { img, info } = E.processImage(srcImg, state.preset, {
    strength: state.params.strength,
    autoExposure: state.params.autoExposure,
    autoStrength: state.params.autoStrength,
    seed: state.seed,
  });
  putImage(cvAfter, img);
  state.lastInfo = info;
  if (full) {
    state.statsAfter = E.analyze(img);
    updateChips();
    $("#dlMeta").textContent = `${state.full.w}×${state.full.h}`;
  }
}

let fastTimer = null, fullTimer = null;
function scheduleRender() {
  clearTimeout(fastTimer); clearTimeout(fullTimer);
  fastTimer = setTimeout(() => render(false), 30);
  fullTimer = setTimeout(() => render(true), 300);
}

// ───────────────────────── 指标 chips ─────────────────────────

function updateChips() {
  const b = state.statsBefore, a = state.statsAfter;
  if (!b || !a) return;
  const p = state.preset;
  const eff = state.lastInfo ? state.lastInfo.strength : state.params.strength;
  const chips = [];
  chips.push(`<span class="chip preset-chip">预设 <b>${p.label}</b> · 力度 ${fmt(eff, 2)}</span>`);
  chips.push(`<span class="chip">对比 <b>${fmt(b.contrast_sd)}→${fmt(a.contrast_sd)}</b></span>`);
  chips.push(`<span class="chip ${a.sat_mean > b.sat_mean + 1 ? "up" : ""}">饱和 <b>${fmt(b.sat_mean)}→${fmt(a.sat_mean)}</b></span>`);
  if (b.blue_sat != null && a.blue_sat != null) chips.push(`<span class="chip">蓝天 <b>${fmt(b.blue_sat, 0)}→${fmt(a.blue_sat, 0)}</b></span>`);
  if (b.green_sat != null && a.green_sat != null) chips.push(`<span class="chip ${a.green_sat > b.green_sat + 2 ? "up" : ""}">绿植 <b>${fmt(b.green_sat, 0)}→${fmt(a.green_sat, 0)}</b></span>`);
  chips.push(`<span class="chip ${a.hi_clip > Math.max(3.2, b.hi_clip * 2.2) ? "warn" : ""}">高光溢出 <b>${fmt(b.hi_clip)}%→${fmt(a.hi_clip)}%</b></span>`);
  $("#chips").innerHTML = chips.join("");
}

// ───────────────────────── 预设与 AI 调参 ─────────────────────────

function initPresetSelect() {
  const sel = $("#preset");
  sel.innerHTML = `<option value="auto">✨ 自动（AI 按场景选预设）</option>` +
    PRESET_ORDER.map((n) => `<option value="${n}">${PRESETS[n].label} · ${PRESETS[n].tagline}</option>`).join("");
}
function presetHint() {
  const p = state.preset;
  if (!p) return;
  $("#presetHint").textContent = `适用：${p.when || "—"}。选中预设后点「✨ 重新调参」会让 AI 在这个预设基础上按画面微调。`;
}

async function runAIFit(baseName) {
  if (!state.full) return;
  showBusy(true, "AI 正在分析画面并调参（约 2–5 秒）…");
  await tick();
  const t0 = performance.now();
  try {
    const res = E.autoFit(state.small, baseName || "auto", { full: state.refine });
    state.preset = res.preset;
    state.refPreset = clonePreset(res.preset);
    state.info = res.info;
    state.fitted = true;
    state.lastFitMs = Math.round(performance.now() - t0);
    state.baseName = baseName || "auto";
    $("#preset").value = state.baseName;
    syncSlidersFromPreset();
    presetHint();
    updateAIStatus();
    render(true);
  } catch (e) {
    console.error(e);
    toast("AI 调参失败：" + (e && e.message ? e.message : e));
  } finally {
    showBusy(false);
  }
}

function updateAIStatus() {
  const el = $("#aiStatus"), ch = $("#aiChanges");
  const info = state.info;
  if (!state.preset) { el.textContent = "还没有照片"; ch.innerHTML = ""; return; }
  if (!info || !state.fitted) {
    el.innerHTML = `当前为手动预设 <b>${state.preset.label}</b>（未做 AI 微调）`;
    ch.innerHTML = "";
    return;
  }
  const cls = info.score >= 80 ? "score" : "warn";
  el.innerHTML = `已匹配 <span class="${cls}">${info.score} 分</span> · 自动选中「${state.preset.label}」· 微调 ${info.changed.length} 项 · 用时 ${(state.lastFitMs / 1000).toFixed(1)}s`;
  ch.innerHTML = info.changed.map((c) => `<span>${c.label} ${c.from}→${c.to}</span>`).join("");
}

// ───────────────────────── 滑块 ─────────────────────────

const SLIDER_GROUPS = [
  {
    title: "力度",
    sliders: [
      { id: "strength", label: "整体力度", min: 0.4, max: 1.6, step: 0.02, d: 2, get: () => state.params.strength, set: (v) => { state.params.strength = v; } },
    ],
  },
  {
    title: "影调",
    sliders: [
      { id: "exposure", label: "曝光 EV", min: -0.6, max: 0.5, step: 0.02, d: 2, get: (p) => p.theme.exposure.stops, set: (p, v) => { p.theme.exposure.stops = v; } },
      { id: "tone_curve", label: "对比 S 曲线", min: 0, max: 0.65, step: 0.01, d: 2, get: (p) => p.theme.tone_curve.strength, set: (p, v) => { p.theme.tone_curve.strength = v; } },
      { id: "highlight", label: "高光滚降", min: 0, max: 0.8, step: 0.02, d: 2, get: (p) => p.theme.highlight_rolloff.strength, set: (p, v) => { p.theme.highlight_rolloff.strength = v; } },
      { id: "wb", label: "白平衡 暖↔冷", min: -0.03, max: 0.05, step: 0.002, d: 3, get: (p) => p.theme.white_balance.temp, set: (p, v) => { p.theme.white_balance.temp = v; } },
      { id: "clarity", label: "清晰度", min: 0, max: 0.3, step: 0.01, d: 2, get: (p) => p.theme.clarity.amount, set: (p, v) => { p.theme.clarity.amount = v; } },
      { id: "vignette", label: "暗角", min: 0, max: 0.3, step: 0.01, d: 2, get: (p) => p.theme.vignette.strength, set: (p, v) => { p.theme.vignette.strength = v; } },
    ],
  },
  {
    title: "色彩 · 选择性",
    sliders: [
      { id: "vibrance", label: "鲜艳度", min: 0, max: 0.5, step: 0.01, d: 2, get: (p) => p.theme.vibrance.vibrance, set: (p, v) => { p.theme.vibrance.vibrance = v; } },
      { id: "saturation", label: "整体饱和", min: 0.9, max: 1.35, step: 0.01, d: 2, get: (p) => p.theme.vibrance.saturation, set: (p, v) => { p.theme.vibrance.saturation = v; } },
      { id: "sky_sat", label: "蓝天浓度", min: 0.8, max: 2.2, step: 0.02, d: 2, get: (p) => (p.selective.sky ? p.selective.sky.sat : 1), set: (p, v) => { if (p.selective.sky) p.selective.sky.sat = v; } },
      { id: "sky_val", label: "蓝天明度", min: 0.75, max: 1.05, step: 0.01, d: 2, get: (p) => (p.selective.sky ? p.selective.sky.val : 1), set: (p, v) => { if (p.selective.sky) p.selective.sky.val = v; } },
      { id: "green_sat", label: "绿植浓度", min: 0.8, max: 2.2, step: 0.02, d: 2, get: (p) => (p.selective.green ? p.selective.green.sat : 1), set: (p, v) => { if (p.selective.green) p.selective.green.sat = v; } },
      { id: "green_val", label: "绿植明度", min: 0.75, max: 1.05, step: 0.01, d: 2, get: (p) => (p.selective.green ? p.selective.green.val : 1), set: (p, v) => { if (p.selective.green) p.selective.green.val = v; } },
    ],
  },
  {
    title: "质感",
    sliders: [
      { id: "grain", label: "胶片颗粒", min: 0, max: 0.045, step: 0.001, d: 3, get: (p) => p.theme.grain.luma, set: (p, v) => { p.theme.grain.luma = v; } },
    ],
  },
];
const sliderEls = [];

function buildSliders() {
  const host = $("#sliders");
  host.innerHTML = "";
  for (const g of SLIDER_GROUPS) {
    const sec = document.createElement("div");
    sec.className = "sgroup";
    sec.innerHTML = `<h3>${g.title}</h3>`;
    for (const def of g.sliders) {
      const row = document.createElement("div");
      row.className = "sl";
      row.innerHTML = `<label for="sl_${def.id}">${def.label}</label><input class="sl-r" type="range" id="sl_${def.id}" min="${def.min}" max="${def.max}" step="${def.step}"><output></output>`;
      const input = row.querySelector("input"), out = row.querySelector("output");
      input.addEventListener("input", () => {
        const v = parseFloat(input.value);
        def.set(v);
        paintSlider(def, v);
        markModified();
        scheduleRender();
      });
      sec.appendChild(row);
      sliderEls.push({ def, row, input, out });
    }
    host.appendChild(sec);
  }
}
function paintSlider(def, v) {
  const s = sliderEls.find((x) => x.def === def);
  if (!s) return;
  s.input.value = String(v);
  s.out.textContent = v.toFixed(def.d);
  const fill = ((v - def.min) / (def.max - def.min)) * 100;
  s.input.style.setProperty("--fill", Math.max(0, Math.min(100, fill)) + "%");
}
function syncSlidersFromPreset() {
  for (const { def } of sliderEls) {
    const v = state.preset ? def.get(state.preset) : 0;
    paintSlider(def, v);
  }
  markModified();
}
function markModified() {
  const ref = state.refPreset;
  for (const { def, row } of sliderEls) {
    let mod = false;
    if (def.id === "strength") mod = Math.abs(state.params.strength - 1) > 1e-9;
    else if (ref) {
      try { mod = Math.abs(def.get(state.preset) - def.get(ref)) > 1e-9; } catch { mod = false; }
    }
    row.classList.toggle("modified", mod);
  }
}

// ───────────────────────── 下载 / 导出 ─────────────────────────

function downloadBlob(blob, filename) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
}
function canvasToBlob(canvas, quality = 0.93) {
  return new Promise((res) => canvas.toBlob((b) => res(b), "image/jpeg", quality));
}

async function downloadFinal() {
  if (!state.full) return;
  showBusy(true, "生成全尺寸成片…");
  await tick();
  try {
    const { img } = E.processImage(state.full, state.preset, {
      strength: state.params.strength, autoExposure: state.params.autoExposure,
      autoStrength: state.params.autoStrength, seed: state.seed,
    });
    const c = imageToCanvas(img);
    const blob = await canvasToBlob(c, 0.93);
    downloadBlob(blob, `ins_${state.preset.name}_${state.fileName}.jpg`);
    toast(`已下载 ${img.w}×${img.h}`);
  } finally { showBusy(false); }
}

async function downloadCompare() {
  if (!state.full || !state.statsAfter) return;
  showBusy(true, "生成对比图…");
  await tick();
  try {
    const { img } = E.processImage(state.full, state.preset, {
      strength: state.params.strength, autoExposure: state.params.autoExposure,
      autoStrength: state.params.autoStrength, seed: state.seed,
    });
    const before = imageToCanvas(state.full), after = imageToCanvas(img);
    const gap = 12;
    const c = document.createElement("canvas");
    c.width = before.width + after.width + gap; c.height = before.height;
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#101216"; ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(before, 0, 0);
    ctx.drawImage(after, before.width + gap, 0);
    const blob = await canvasToBlob(c, 0.92);
    downloadBlob(blob, `ins_compare_${state.fileName}.jpg`);
    toast("对比图已下载");
  } finally { showBusy(false); }
}

function exportYamlText() {
  if (!state.preset) return "";
  const header = [
    "由 INS 修图工作台导出 · https://guoiijj.github.io/ins-photo-workflow/studio/",
    `生成时间: ${new Date().toLocaleString()}`,
    `来源模板: ${state.preset.label}`,
  ].join("\n");
  return E.presetToYaml(state.preset, `custom_${state.fileName}`, header);
}

function downloadYaml() {
  if (!state.preset) return;
  const blob = new Blob([exportYamlText()], { type: "text/yaml;charset=utf-8" });
  downloadBlob(blob, `preset_${state.preset.name}_${state.fileName}.yaml`);
  toast("已导出参数 YAML");
}

// ───────────────────────── 交互绑定 ─────────────────────────

function bindUI() {
  // 拖放 / 选择 / 粘贴
  const drop = $("#drop");
  const fileInput = $("#file");
  $("#pick").addEventListener("click", () => fileInput.click());
  drop.addEventListener("click", (e) => { if (e.target.closest("button")) return; fileInput.click(); });
  fileInput.addEventListener("change", () => {
    const f = fileInput.files && fileInput.files[0];
    if (f) loadBlob(f, f.name);
    fileInput.value = "";
  });
  document.querySelectorAll("[data-sample]").forEach((b) => {
    b.addEventListener("click", async (e) => {
      e.stopPropagation();
      try { const blob = await fileFromURL(b.dataset.sample); await loadBlob(blob, b.dataset.sample.split("/").pop()); }
      catch (err) { toast("样张加载失败：" + err.message); }
    });
  });
  let dragDepth = 0;
  window.addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth++; ba.classList.add("dragging"); if (!state.loaded) drop.classList.add("over"); });
  window.addEventListener("dragover", (e) => { e.preventDefault(); });
  window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) { drop.classList.remove("over"); } });
  window.addEventListener("drop", (e) => {
    e.preventDefault(); dragDepth = 0; drop.classList.remove("over");
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) loadBlob(f, f.name);
  });
  window.addEventListener("paste", (e) => {
    const items = e.clipboardData && e.clipboardData.items;
    if (!items) return;
    for (const it of items) {
      if (it.type && it.type.startsWith("image/")) {
        const f = it.getAsFile();
        if (f) { loadBlob(f, "pasted." + (it.type.split("/")[1] || "png")); break; }
      }
    }
  });

  // 对比分割线
  const wipe = $("#wipe");
  wipe.addEventListener("input", () => ba.style.setProperty("--p", wipe.value + "%"));
  const cmp = $("#compareOn");
  cmp.addEventListener("change", () => ba.classList.toggle("nocompare", !cmp.checked));

  // 预设 / AI 调参 / 重置 / 换一张
  $("#preset").addEventListener("change", () => {
    const v = $("#preset").value;
    if (!state.full) return;
    if (v === "auto") { runAIFit("auto"); return; }
    state.preset = clonePreset(PRESETS[v]);
    state.refPreset = clonePreset(PRESETS[v]);
    state.fitted = false; state.info = null; state.baseName = v;
    syncSlidersFromPreset();
    presetHint();
    updateAIStatus();
    render(true);
  });
  $("#btnAI").addEventListener("click", () => { const v = $("#preset").value || "auto"; runAIFit(v); });
  $("#btnReset").addEventListener("click", () => {
    if (!state.refPreset) return;
    state.preset = clonePreset(state.refPreset);
    state.params.strength = 1;
    syncSlidersFromPreset();
    render(true);
    toast("已重置到预设原值");
  });
  $("#btnChange").addEventListener("click", () => {
    state.full = null; state.loaded = false;
    $("#studio").classList.add("hidden");
    $("#drop").classList.remove("hidden");
    $("#aiStatus").textContent = "还没有照片";
    $("#aiChanges").innerHTML = "";
    $("#chips").innerHTML = "";
  });
  $("#btnDownload").addEventListener("click", downloadFinal);
  $("#btnCompare").addEventListener("click", downloadCompare);
  $("#btnYaml").addEventListener("click", downloadYaml);

  $("#autoStrength").addEventListener("change", (e) => { state.params.autoStrength = e.target.checked; scheduleRender(); });
  $("#autoExposure").addEventListener("change", (e) => { state.params.autoExposure = e.target.checked; scheduleRender(); });
}

// ───────────────────────── 自测（?selftest=1） ─────────────────────────

async function selftest() {
  const out = $("#selftest");
  const pick = (st) => st ? Object.fromEntries(["mean_lum", "contrast_sd", "sat_mean", "sat_p90", "green_sat", "green_val", "blue_sat", "white_p99", "hi_clip"].map((k) => [k, Math.round(st[k] * 10) / 10])) : null;
  try {
    const t0 = performance.now();
    const blob = await fileFromURL("samples/palm_wall.jpg");
    await loadBlob(blob, "palm_wall.jpg");
    // 再跑一次"改预设 → 渲染 → 导出 YAML"路径，确保 UI 全链路可用
    const yaml = exportYamlText();
    const res = {
      ok: true, ms: Math.round(performance.now() - t0),
      picked: state.info && state.info.picked, score: state.info && state.info.score,
      size: [state.full.w, state.full.h], canvas: [cvAfter.width, cvAfter.height],
      before: pick(state.statsBefore), after: pick(state.statsAfter),
      changed: state.info && state.info.changed, yamlLen: yaml.length, yamlHead: yaml.split("\n").slice(3, 6),
      chips: $("#chips").textContent, aiStatus: $("#aiStatus").textContent,
    };
    out.textContent = JSON.stringify(res, null, 1);
    document.title = "SELFTEST_DONE";
  } catch (e) {
    out.textContent = JSON.stringify({ ok: false, error: String((e && e.stack) || e) }, null, 1);
    document.title = "SELFTEST_FAIL";
  }
}

// ───────────────────────── 启动 ─────────────────────────

initPresetSelect();
buildSliders();
bindUI();
state.preset = clonePreset(PRESETS.golden_autumn);
state.refPreset = clonePreset(PRESETS.golden_autumn);
syncSlidersFromPreset();
const qs = new URLSearchParams(location.search);
if (qs.get("selftest")) {
  selftest();
} else if (qs.get("sample")) {
  fileFromURL(qs.get("sample")).then((b) => loadBlob(b, qs.get("sample").split("/").pop())).catch((e) => toast("样张加载失败：" + e.message));
}
