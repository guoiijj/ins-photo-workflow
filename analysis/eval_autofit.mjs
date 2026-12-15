// Evaluate the studio's autoFit on the training dataset (Node, no browser).
//   python analysis/dump_dataset_raw.py   (writes scratch/fix/ds/*.raw + ds_meta.json)
//   node analysis/eval_autofit.mjs <fix_dir> <out_dir>
// For each photo: full=1080x1350, small=432x540, refine=864x1080 (same as studio/app.js)
//   → autoFit(small, "auto", {full: refine}) → processImage(full, preset, {strength:1, seed:20261215})
// Prints per-photo stats and writes <out_dir>/<id>_after.raw for contact sheets.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixDir = process.argv[2];
const outDir = process.argv[3];
if (!fixDir || !outDir) { console.error("usage: node eval_autofit.mjs <fix_dir> <out_dir>"); process.exit(2); }
const E = await import("file://" + path.join(here, "..", "studio", "engine.js").replace(/\\/g, "/"));

const meta = JSON.parse(fs.readFileSync(path.join(fixDir, "ds_meta.json"), "utf8"));
fs.mkdirSync(outDir, { recursive: true });
const rows = [];
const t0 = Date.now();
for (const it of meta) {
  const buf = fs.readFileSync(path.join(fixDir, "ds", it.id + ".raw"));
  const src = { w: it.w, h: it.h, data: new Float32Array(it.w * it.h * 3) };
  for (let i = 0; i < src.data.length; i++) src.data[i] = buf[i] / 255;
  const full = E.resizeArea(src, 1080, 1350);
  const small = E.resizeArea(full, 432, 540);
  const refine = E.resizeArea(full, 864, 1080);
  const stB = E.analyze(full);
  const fit = E.autoFit(small, "auto", { full: refine });
  const { img, info } = E.processImage(full, fit.preset, { strength: 1, autoExposure: true, autoStrength: true, seed: 20261215 });
  const stA = E.analyze(img);
  const ratio = (a, b) => (a != null && b != null && a > 0 ? b / a : null);
  rows.push({
    id: it.id, cat: it.cat, picked: fit.info.picked, scale: fit.info.scale, score: fit.info.score,
    changes: fit.info.changed.length,
    before: stB, after: stA,
    r_sat: ratio(stB.sat_mean, stA.sat_mean), r_con: ratio(stB.contrast_sd, stA.contrast_sd),
    r_bs: ratio(stB.blue_sat, stA.blue_sat), r_bv: ratio(stB.blue_val, stA.blue_val),
    r_gs: ratio(stB.green_sat, stA.green_sat), r_gv: ratio(stB.green_val, stA.green_val),
    clipB: stB.hi_clip, clipA: stA.hi_clip,
  });
  const u8 = new Uint8Array(full.w * full.h * 3);
  for (let i = 0; i < u8.length; i++) u8[i] = Math.max(0, Math.min(255, Math.round(img.data[i] * 255)));
  fs.writeFileSync(path.join(outDir, it.id + "_after.raw"), u8);
  const r = rows[rows.length - 1];
  const f = (x) => (x == null ? "  - " : x.toFixed(1));
  console.log(`${it.id.padStart(5)} ${String(it.cat).padEnd(6)}→${fit.info.picked.padEnd(13)} sc ${fit.info.scale.toFixed(2)} q ${String(fit.info.score).padStart(2)} | con ${f(stB.contrast_sd)}→${f(stA.contrast_sd)} sat ${f(stB.sat_mean)}→${f(stA.sat_mean)} | ×sat ${r.r_sat.toFixed(2)} ×con ${r.r_con.toFixed(2)} ×Bs ${r.r_bs ? r.r_bs.toFixed(2) : "-"} ×Bv ${r.r_bv ? r.r_bv.toFixed(2) : "-"} ×Gs ${r.r_gs ? r.r_gs.toFixed(2) : "-"} ×Gv ${r.r_gv ? r.r_gv.toFixed(2) : "-"} | clip ${stB.hi_clip.toFixed(1)}→${stA.hi_clip.toFixed(1)}`);
}
fs.writeFileSync(path.join(outDir, "eval_rows.json"), JSON.stringify(rows, null, 1));
const mean = (k) => { const v = rows.map((r) => r[k]).filter((x) => x != null); return v.reduce((a, b) => a + b, 0) / Math.max(1, v.length); };
const byBucket = {};
for (const r of rows) (byBucket[r.picked] ||= []).push(r);
console.log(`\nALL (${rows.length} photos, ${((Date.now() - t0) / 1000).toFixed(0)}s): ×sat ${mean("r_sat").toFixed(2)} ×con ${mean("r_con").toFixed(2)} ×Bs ${mean("r_bs").toFixed(2)} ×Bv ${mean("r_bv").toFixed(2)} ×Gs ${mean("r_gs").toFixed(2)} ×Gv ${mean("r_gv").toFixed(2)} | clip +${(mean("clipA") - mean("clipB")).toFixed(2)}% | score ${mean("score").toFixed(0)}`);
for (const [k, arr] of Object.entries(byBucket)) {
  const m = (key) => { const v = arr.map((r) => r[key]).filter((x) => x != null); return v.reduce((a, b) => a + b, 0) / Math.max(1, v.length); };
  console.log(`  ${k.padEnd(14)} n=${String(arr.length).padStart(2)}  ×sat ${m("r_sat").toFixed(2)}  ×con ${m("r_con").toFixed(2)}  ×Bs ${m("r_bs").toFixed(2)}  ×Gs ${m("r_gs").toFixed(2)}  ×Gv ${m("r_gv").toFixed(2)}  clip +${(m("clipA") - m("clipB")).toFixed(2)}%`);
}
