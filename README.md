# INS 风修图工作流 · `ins.py`

把手机照片一键修成统一的「ins 风」：**4:5 竖构图、天空更深更蓝、绿植更浓更沉、暗部扎实、暖光染金、细胶片颗粒**。
纯本地 CPU 运行（约 2.5 秒/张，成品 1080×1350），不联网、不上传；iPhone 的 HEIC 直接能读。

**▶ AI 修图工作台（上传照片 → AI 自动调参 → 拖滑块微调 → 下载成片 / 预设 YAML）**：<https://guoiijj.github.io/ins-photo-workflow/studio/>
**▶ 在线对比画廊（拖动白色分割线看原图 / 修后）**：<https://guoiijj.github.io/ins-photo-workflow/>
· [6 张网络样张实测](https://guoiijj.github.io/ins-photo-workflow/web/) · [四预设并排图](https://guoiijj.github.io/ins-photo-workflow/sheets/sheet_09_amsterdam.jpg)

| 原图 | 修后 | 原图 | 修后 |
|:---:|:---:|:---:|:---:|
| <img src="docs/gallery/09_amsterdam_before.jpg" width="240"> | <img src="docs/gallery/09_amsterdam_after.jpg" width="240"> | <img src="docs/gallery/04_tree_sun_before.jpg" width="240"> | <img src="docs/gallery/04_tree_sun_after.jpg" width="240"> |
| 阿姆斯特丹 · 晴日蔚蓝 `day_azure` | | 逆光树 · 暖金秋日 `golden_autumn` | |
| <img src="docs/gallery/02_tower_bridge_before.jpg" width="240"> | <img src="docs/gallery/02_tower_bridge_after.jpg" width="240"> | <img src="docs/gallery/08_eiffel_before.jpg" width="240"> | <img src="docs/gallery/08_eiffel_after.jpg" width="240"> |
| 塔桥 · 晴日蔚蓝 `day_azure` | | 铁塔蓝调 · 暖夜胶片 `night_warm` | |

```
samples/某张照片 ─▶ 裁 4:5 ─▶ 场景分析/选预设 ─▶ 自动曝光+自动力度 ─▶ 选择性调色 ─▶ postfx 影调/颗粒 ─▶ out/final/*.jpg
```

---

## 1. 这组参考图的风格，量出来是什么样

对 9 张参考图逐张统计（脚本 `analysis/analyze_refs.py`）：

| 参考图 | 对比度 sd | 饱和均值 | 蓝天 H / S / V | 绿植 H / S / V | 黑位 p1 | 白位 p99 |
|---|---|---|---|---|---|---|
| 01 球场 | 13.7 | 54.5 | 214 / 48 / 9 | 85 / 79 / 25 | 0.8 | 66.9 |
| 02 塔桥 | 21.1 | 41.3 | 210 / 46 / 41 | — | 0.9 | 83.8 |
| 03 暗客厅 | 15.5 | 35.5 | 200 / 39 / 26 | — | 0.4 | 68.8 |
| 04 逆光树 | 27.2 | 42.7 | 210 / 34 / 72 | 94 / 49 / 14 | 0.6 | 94.6 |
| 05 公园长椅 | 26.3 | 35.3 | 203 / 17 / 78 | 84 / 56 / 12 | 1.9 | 99.4 |
| 06 彩色客厅 | 22.0 | 28.2 | 202 / 27 / 57 | 78 / 40 / 34 | 2.6 | 90.8 |
| 07 酒桌 | 7.5 | 58.3 | 240 / 70 / 5 | 105 / 74 / 2 | 0.0 | 29.4 |
| 08 铁塔蓝调 | 18.5 | 43.0 | 220 / 63 / 33 | — | 1.0 | 82.3 |
| 09 阿姆斯特丹 | 23.0 | 45.2 | 212 / 50 / 59 | 77 / 70 / 37 | 6.1 | 98.0 |
| **中位** | **21.1** | **42.7** | **210 / 47 / —** | **85 / 56 / 14** | **0.9** | **83.8** |

结论：这不是「褪色 + 灰雾」的胶片，而是 **iPhone HDR 底子 + 高对比 punchy + 深蓝深绿 + 暖高光/暖灯 + 微颗粒**：

- 黑位压得很深（p1 中位 0.9%，几乎没有灰雾），对比度中位 21，比原片更「硬朗」；
- 天空色相落在 **210–220°**（偏青的湛蓝），饱和 46–64，且明度被压低（V 33–59）；
- 绿植色相 **78–94°**（偏黄的深绿），饱和 50–70，明度很低（V 12–25）；
- 室内/夜景的高光明显偏暖（Lab b\* +15~+24），蓝调时刻的蓝与暖灯形成冷暖对撞；
- 饱和均值 28–58，但**不是全图一起加饱和**——是蓝天、绿植、暖灯这几个色族浓，其他克制（所以肤色不会脏）。

---

## 2. 工作流（9 步）

| # | 步骤 | 说明 |
|---|---|---|
| 1 | 读图 | PIL 读入 + EXIF 旋转 + HEIC（pillow-heif）+ 截断 JPEG 容错；保留 ICC |
| 2 | 裁切 4:5（默认） | **能量取景**：Sobel 边缘积分滑窗，选「主体/细节最多」的窗口，带中心与上半部先验；可换 `center / top / bottom / left / right` |
| 3 | 缩放 | 先裁后缩，长边 1350 → 1080×1350；小图最多放大 1.15 倍，避免糊 |
| 4 | 场景分析 | 亮度/对比/饱和 + 蓝·绿·暖像素占比 → 自动选 4 个预设之一 |
| 5 | 自动曝光 | 只救明显欠曝（p95 < 0.58 时最多 +0.45 档）或过曝（p95 > 0.985 时最多 −0.25 档），**不拉亮刻意的暗调** |
| 6 | 自动力度 | `punch = 0.65×(饱和/目标) + 0.35×(对比/目标)`；≤0.80 满力 1.0，≥0.85 收到 0.50；中间线性（饱和为主，避免高对比低饱和的图被误收力） |
| 7 | 选择性调色（自研） | HSV 色带：天空拉到 H≈211 并 sat ×1.25~1.45、压暗 5–6%；绿植拉到 H≈86–92 并 sat ×1.30~1.40、压暗 6–14%；暖色/肤色不动 |
| 8 | postfx 影调 | 白平衡 → 曝光 → 高光滚降 → Lift/Gamma/Gain → 分离色调 → S 曲线 → 鲜艳度 → 光晕 → 暗角 → 黑位 → 清晰度 → 颗粒 → 锐化 |
| 9 | 输出 | JPEG q=93（保留 ICC）/ PNG；可同时出左右对比图、`report.json`、HTML 画廊、`.cube` LUT |

第 8 步的算子全部来自开源项目 **0xBeycan/postfx**（MIT，已整包内置在 `postfx/`）。本仓库在它之上加了构图裁切、场景自动识别、自动曝光/力度、选择性调色和 LUT 烘焙。

---

## 3. 快速开始

需要 Python **3.11+**。

```bash
git clone https://github.com/guoiijj/ins-photo-workflow.git
cd ins-photo-workflow

# 任选其一
uv venv && uv pip install -r requirements.txt        # 有 uv 更快
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Windows
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt      # macOS / Linux
```

> `requirements.txt` 里没有 postfx —— 引擎已经放在仓库的 `postfx/` 目录里，离线也能装。

**最省事（Windows）**：把照片（或整个文件夹）拖到 `一键修图.cmd` 上；或者把照片放进 `inbox\` 双击它。
成片在 `out\final\`，对比图在 `out\compare\`，报告在 `out\report.json`。
想看一张图在四个预设下分别什么样：把照片拖到 `看四个预设.cmd`。

**命令行**：

```bash
python ins.py run photos/                       # 批量，自动选预设
python ins.py run photos/ -o out --compare      # 指定目录 + 左右对比图
python ins.py run photos/ -p golden_autumn --strength 1.2
python ins.py run photos/ --ratio 3:4 --long 1600   # 小红书 3:4 / 高清
python ins.py run photos/ --no-auto-strength    # 强制满力
python ins.py sheet samples/09_amsterdam.jpg    # 一张图 × 4 预设 + 自动
python ins.py lut -o luts                       # 重新烘焙 LUT
python ins.py presets                           # 列出预设
python ins.py demo                              # 跑 samples/ 并生成 HTML 画廊
python tools/export_presets.py                  # 预设 YAML → studio/presets.js（改了预设后跑）
python tools/build_docs.py                      # 重建 docs/ 静态站点（画廊 + sheets + studio）
python -m http.server 8000                      # 本地预览工作台 http://localhost:8000/studio/
```

常用参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `-p/--preset` | `auto` | `auto` / `day_azure` / `golden_autumn` / `night_warm` / `moody_rich` / `golden_palm`，也可给 YAML 路径 |
| `--ratio` | `4:5` | `4:5` `1:1` `3:4` `9:16` `16:9` `4:3` `5:4` 或 `keep` |
| `--long` | `1350` | 成片长边（4:5 即 1080×1350；9:16 建议 1920） |
| `--strength` | `1.0` | 总力度：0.6 更轻，1.2–1.4 更浓（作用在自动力度之上的乘数） |
| `--crop` | `energy` | 取景：`energy` / `center` / `top` / `bottom` / `left` / `right` |
| `--compare` | 关 | 同时输出左右对比图到 `out/compare` |
| `--no-auto-strength` | 关 | 关闭「照片已够浓时自动收力」 |
| `--no-auto-exposure` | 关 | 关闭欠曝/过曝补偿 |
| `-o/--out` | `out` | 输出根目录（`final/`、`compare/`、`report.json`） |

---

## 4. 浏览器工作台（AI 自动调参）

打开 **<https://guoiijj.github.io/ins-photo-workflow/studio/>**（手机浏览器也行）：把照片拖进去（或点一张样张），几秒后 **AI 自动调参**跑完，之后可以拖滑块微调、拖分割线对比、下载成片 / 对比图 / 参数 YAML。

- **全部在浏览器本地计算**：不上传图片、不联网、不要 API key。界面里的「AI 自动调参」= 分析画面 → 按规则选预设 → 在小尺寸上闭环迭代 9 个旋钮（鲜艳度 / 整体饱和 / 绿植饱和·明度 / 蓝天饱和·明度 / 曝光 / 高光滚降 / S 曲线）→ 回原尺寸再精修 1–3 轮 → 按预设的 `fit:` 明显度倍率（饱和 ×1.25~1.5、对比 ×1.05~1.13、蓝天/绿植 ×1.15~1.9，见第 6 节）定目标，用小图→原尺寸两轮精修逼近并打「匹配分」。
- **引擎是 Python 版的 JS 移植**（`studio/engine.js`，逐算子对齐：选择性调色 → Bradford 白平衡 → 曝光 → 高光滚降 → 分离色调 → S 曲线 → 鲜艳度 → 光晕 → 色散 → 暗角 → 黑位 → 清晰度 → 颗粒 → 锐化）；预设数据由 `tools/export_presets.py` 从 `presets/*.yaml` 生成（`studio/presets.js`），不是手抄的。
- **可调**：力度、曝光、对比 S 曲线、高光滚降、白平衡、清晰度、暗角、鲜艳度、整体饱和、蓝天浓度 / 明度、绿植浓度 / 明度、颗粒；开关：自动力度 / 自动曝光补偿。
- **输出**：
  - 「下载成片 JPG」：按当前参数在成品尺寸（长边 ≤1350，4:5 能量取景裁切已在加载时完成）重渲染；
  - 「下载对比图」：左原图 / 右修后；
  - 「导出参数 YAML」：格式与 `presets/*.yaml` 相同，放进 `presets/` 后 `python ins.py run 照片目录 -p 你的.yaml` 即可批量套用，`python ins.py lut` 可再烘成 `.cube`。
- **本地跑**：`python -m http.server 8000` 后打开 <http://localhost:8000/studio/>（要用 http，不能 `file://` —— ES module 有同源限制）。

---

## 5. 预设（五个）

| 名称 | 标签 | 适合 | 配方重点 |
|---|---|---|---|
| `day_azure` | 晴日蔚蓝 | 白天户外、晴天、建筑、海边、草坪 | 天空 H→211、sat ×1.38 / val ×0.95；绿植 H→86、sat ×1.35 / val ×0.90；鲜艳度 0.16、整体饱和 1.07；S 曲线 0.44；高光滚降 0.44/0.75；清晰 0.20；颗粒 0.016 |
| `golden_autumn` | 暖金秋日 | 黄金时刻、秋叶、逆光、暖灯室内 | 白平衡 +0.022、高光分离色调染金；绿植 H→92、sat ×1.35 / val ×0.86；鲜艳度 0.18；S 曲线 0.42；光晕 0.36；颗粒 0.016 |
| `night_warm` | 暖夜胶片 | 夜晚、蓝调时刻、暖灯室内、餐桌 | 暖白平衡 +0.028；天空 H→219、sat ×1.30 / val ×0.94；光晕 0.42 与颗粒 0.024；暗角 0.15；S 曲线 0.40 |
| `moody_rich` | 浓郁暗调 | 球场、舞台、霓虹、夜景绿植 | 冷阴影 + 暖高光分离色调；绿植 H→86、sat ×1.40 / val ×0.88；天空 sat ×1.30 / val ×0.92；鲜艳度 0.22、饱和 1.08；S 曲线 0.38；颗粒 0.022 |
| `golden_palm` | 暖阳金绿 | 黄金时刻的浅色墙 / 棕榈与草坪 / 暖光逆光 | 在 `golden_autumn` 上为「浅色瓷砖墙 + 棕榈」样片调出来的专属预设：绿植 sat 1.50 / val 0.85、蓝天 sat 1.65 / val 0.86、鲜艳度 0.26、曝光 −0.12、高光滚降 0.68/0.50 |

**自动选择规则**（`analyze()` 的统计 → `detect_preset()`）：

1. 亮度 < 13 → `night_warm`
2. 亮度 < 26：绿 > 28% 且暖 < 25% → `moody_rich`；绿 ≥ 18% 且暖 ≥ 35%（逆光秋景）→ `golden_autumn`；否则 `night_warm`
3. 亮度 < 33 且 暖 > 50% 且 天空 ≥ 15%（蓝调时刻）→ `night_warm`
4. 暖 > 36% 且 天空 < 32% 且 绿 < 48%（黄金时刻/暖室内/秋景）→ `golden_autumn`
5. 其余 → `day_azure`

9 张参考图的自动结果：球场→moody、塔桥→day、暗客厅→night、逆光树→golden、长椅→golden、彩色客厅→golden、酒桌→night、铁塔→night、阿姆斯特丹→day，全部与人工判断一致。每张预设的具体数值都在 `presets/*.yaml`，改完直接重跑即可。

---

## 6. 数据集与「训练」：把效果调明显的过程

第一版效果偏淡（普通照片饱和只 +3~+5）。为了调成「一眼看出是 INS 风」，做了一套可复现的数据集校准（脚本都在 `analysis/`）：

| 步骤 | 脚本 | 做了什么 |
|---|---|---|
| 1. 素材 | `fetch_picsum.py` | 从 Lorem Picsum（Unsplash）取 973 张缩略图，按 亮度/对比/饱和/蓝·绿·暖占比/锐度 筛出 **38 张 1200×1500 高质量照片**（天空 10 / 绿植 8 / 黄金时刻 8 / 夜景 6 / 街景 6） |
| 2. 量「真滤镜有多浓」 | `learn_ig_filters.py` | 用开源 Instagram 滤镜实现 [pilgram](https://github.com/akiomik/pilgram) 跑 25 支经典滤镜：真实社交滤镜的力度 = 饱和 **+27%~+64%**、对比 **+14%~+32%**、黑位下压 4–6 点（clarendon / lofi / kelvin / mayfair 最猛）。旧版只到 +10~15%，所以显淡 |
| 3. 定目标签名 | `teacher_style.py` | 给 38 张图套「老师滤镜」（clarendon / lofi / kelvin / nashville / mayfair），得到目标风格签名做参照 |
| 4. 调参 | `train_look.py`、`try_preset.py` | 在 38 张图上坐标下降 + 试验对比（真实管线、strength=1、关自动曝光/自动力度）：把每个预设调到「饱和 ×1.25~1.4、对比 ×1.07~1.13、蓝天 sat ×1.3~1.5 / val ×0.86~0.95、绿植 sat ×1.3、亮度 −8~13%」，护栏：高光溢出不能爆、黑位不能压死（`black_point.lift` 0.010–0.012） |
| 5. 写进预设 | `train_look.py --write` | 把每个预设实测的「明显度倍率」写进 `presets/*.yaml` 的 `fit:` 字段（例：`fit: { sat: 1.40, con: 1.10, blue_sat: 1.45, blue_val: 0.87, green_sat: 1.30 }`），工作台 autoFit 按它定每张图的目标 |
| 6. 端到端验收 | `eval_autofit.mjs`（Node 直接跑工作台引擎） | 38 张图全走「autoFit → 出图」：饱和 ×1.24、对比 ×1.07、蓝天 sat ×1.21、绿植 sat ×1.11；高光溢出平均 −0.6%；匹配分均值 89 |

→ 结果就是现在的在线画廊 / 工作台：同一张普通照片，饱和从 +3~5 变成 **+8~+12**（低饱和图 17→28、20→32、23→35），蓝天和绿植明显更浓、更深。`dataset/raw`、`dataset/thumbs` 没进仓库（13MB+12MB），要复现：`python analysis/fetch_picsum.py thumbs && python analysis/fetch_picsum.py pull`。

---


## 7. 在剪映 / 达芬奇 / PR 里用同一套颜色（LUT）

`luts/ins_day_azure.cube`、`ins_golden_autumn.cube`、`ins_night_warm.cube`、`ins_moody_rich.cube`、`ins_golden_palm.cube`
是用 `ins.py lut` 把预设的**逐像素色彩链**（选择性调色 → 白平衡 → 曝光 → 高光滚降 → 分离色调 → S 曲线 → 鲜艳度 → 黑位）在 33³ 格点上烘焙出来的标准 `.cube`，校验误差 0.20–0.49/255。

- **剪映专业版**：调节 → LUT → 导入 LUT → 选 `ins_xxx.cube`，强度 60–85；颗粒再手动给 10–15、锐化 5 左右（LUT 不含颗粒/暗角/锐化这类空间效果）。
- **DaVinci Resolve**：节点上右键 → LUT → 选文件；或用 LUT 节点。
- **Premiere**：Lumetri 颜色 → 基本校正 → 输入 LUT。**Photoshop**：颜色查找调整图层 / Camera Raw。**Final Cut / OBS** 同理。
- 想改风格：改 `presets/*.yaml` → `python ins.py lut` 重新生成。

---

## 8. 项目结构

```
ins-photo-workflow/
├─ ins.py                 命令行入口：run / sheet / lut / presets / demo
├─ insgrade/              管线代码（core 影调与色彩、lut 烘焙、gallery 对比图与画廊）
├─ postfx/                内置的 0xBeycan/postfx v1.2.0 引擎（MIT，见 postfx/LICENSE）
├─ presets/*.yaml         5 个预设（4 个通用 + golden_palm 专属预设）
├─ luts/*.cube            导出的 3D LUT ×5（剪映/达芬奇/PR/PS 可用）
├─ studio/                浏览器工作台（index.html · style.css · app.js · engine.js · presets.js · 4 张样张）
├─ samples/*.jpg          9 张参考风格图
├─ web_samples/*.jpg      网上找的 6 张素材样张（Lorem Picsum / Unsplash）
├─ docs/                  GitHub Pages 静态站点（index.html + 可拖动对比画廊 + sheets + studio 副本）
├─ tools/build_docs.py    重建 docs/（画廊 + sheets + 拷贝 studio）
├─ tools/export_presets.py  presets/*.yaml → studio/presets.js
├─ analysis/              量风格 / 数据集抓取与筛选 / 滤镜参照 / 调参 / 验证脚本
├─ dataset/               训练数据说明 + selected.json / teacher_targets.json / ig_filter_signature.json（raw、thumbs 不入库）
├─ inbox/                 把照片丢这里，双击「一键修图.cmd」
├─ 一键修图.cmd / 看四个预设.cmd / 安装依赖.cmd
└─ requirements.txt
```

---

## 9. 验证（脚本都在 `analysis/`）

- **闭环不跑偏**：把 9 张参考图本身再跑一遍（它们已经是目标风格）：自动力度收到 0.5–1.0 倍，饱和再 +5~+11、对比 −1.0~+1.2、蓝天色相 ±2°、绿植色相 ≤5°（分辨率低的暗客厅那张绿植像素太少，属噪声）——比第一版更浓，但仍守住「不推爆」。
- **压平测试**：把参考图的对比度 ×0.92、饱和 ×0.90、加一点灰雾模拟「未修的 iPhone 原片」，再跑管线，关键指标基本回到参考水平（`analysis/validate_adaptive.py`）：

  | 图 | 对比 sd 原片→修后（参考） | 饱和 原片→修后（参考） | 蓝天饱和 →（参考） |
  |---|---|---|---|
  | 09 阿姆斯特丹 | 20.9 → 23.4（23.1） | 38.4 → 56.5（45.8） | 45 → 67（52） |
  | 02 塔桥 | 19.4 → 18.4（21.5） | 33.4 → 54.4（42.5） | 38 → 61（46） |
  | 04 逆光树 | 24.7 → 25.6（27.3） | 28.6 → 46.0（44.9） | 26 → 38（31） |
  | 05 公园长椅 | 26.0 → 29.2（28.7） | 25.3 → 40.1（37.6） | — |
  | 08 铁塔 | 17.9 → 19.5（19.7） | 32.4 → 41.9（42.9） | 50 → 68（59） |
  | 06 彩色客厅 | 20.4 → 22.6（22.6） | 21.8 → 30.4（27.9） | — |
  | 01 球场 | 14.0 → 14.9（15.4） | 38.7 → 56.8（56.9） | 33 → 44（53） |

- **LUT 校验**：随机 4000 个颜色，LUT 查表 vs 原色彩链 MAE 0.31–0.49/255。
- **浏览器引擎 vs Python**：同一张图、同一预设、同一强度下逐像素比对（4 张样片，776×1035）：平均绝对误差 2.2–5.1/255（差异主要来自颗粒用各自随机流；统计指标差 <1）。
- **工作台端到端自测**（headless Edge 打开 `studio/index.html?selftest=1`）：载入样张 → 4:5 裁切 → AI 自动调参 → 出图 → 导出 YAML 全链路通过，约 3.2 秒。暖阳棕榈样张自动选 `golden_autumn`、93 分：饱和 22.0→33.4、对比 25.4→28.1、绿植 30→46、高光溢出 1.2%→2.1%；其余样张：阿姆斯特丹 94 分（饱和 45.7→54.6、高光溢出 3.6%→2.1%）、逆光树 83 分、铁塔 94 分。
- **质量护栏**（`analysis/quality_check.py`）：参考图与 6 张网络样张上，高光溢出（≥254）最多 +1.8%（彩色客厅那张），其余 ≤ +0.9%，多张反而下降；死黑（亮度<2%）最多 +2.6%（picsum_1018）。
- **网络素材实测**：6 张非参考图里低饱和的 3 张，饱和 17→28、20→32、23→35，对比 28→30、29→32，一眼能看出差别；原本已经很浓的 3 张自动收到 0.50 倍（35→43、53→61、68→72）。

---

## 10. 开源项目与素材来源

- **引擎**：[0xBeycan/postfx](https://github.com/0xBeycan/postfx)（MIT）——白平衡/曝光/高光滚降/分离色调/S 曲线/鲜艳度/光晕/暗角/颗粒/锐化等算子与主题机制；本仓库内置 v1.2.0 源码于 `postfx/`，许可证见 `postfx/LICENSE`。
- **LUT 烘焙思路**：[homm/color-filters-reconstruction](https://github.com/homm/color-filters-reconstruction)——用色彩立方/3D LUT 重建 Instagram 滤镜。
- **Instagram 滤镜参考**：[akiomik/pilgram](https://github.com/akiomik/pilgram)、[mgineer85/pilgram2](https://github.com/mgineer85/pilgram2)（了解原生 ins 滤镜的倾向；本方案没有直接调用它们的滤镜）。
- **网络素材样张**：来自 [Lorem Picsum](https://picsum.photos)（Unsplash License），作者：1011 Roberto Nickson、1015 Alexey Topolyanskiy、1016 Philippe Wuyts、1018 Andrew Ridley、1040 Rachel Davis、1060 Karl Fredrickson。
- **字体**：对比图标题用系统自带微软雅黑 / 苹方 / DejaVu 回退。

## License

[MIT](LICENSE) © 2026 guoiijj · 第三方许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)（内置 postfx 的 MIT 全文在 `postfx/LICENSE`）

---

## 11. 已知限制 & 可以往下加的东西

- 场景识别是**启发式规则**，判偏了直接 `-p 名字` 指定（工作台里可以直接选预设再点「✨ 重新调参」）；`report.json` 里能看每张为什么被这样判（before 统计）。
- 工作台是**单张**交互式处理；批量用命令行。手机旧机型上 AI 调参可能 5–8 秒（在 864px 上做精修）。
- 不含 AI 扩图/换天/人像液化；这条管线专注「影调与色彩的一致性」。
- LUT 只包含色彩；颗粒、暗角、清晰度、锐化是空间操作，只有用 `ins.py` 跑才有。
- 批量 100 张约 4 分钟（CPU 单进程）；需要更快可在 `analysis/` 基础上用 `multiprocessing` 包一层。
- 如果某类照片想单独一套参数（比如人像），复制一个 `presets/*.yaml` 改数值即可；工作台导出的 YAML 也可以直接丢进 `presets/`。`auto` 规则可按需在 `insgrade/core.py: detect_preset`（以及 `studio/engine.js` 的同名函数）里加分支。
