# dataset — 训练/校准数据说明

这里记录「把 INS 风格调明显」用到的数据集清单与测量结果（脚本在 `analysis/`）。

| 文件 | 内容 |
|---|---|
| `selected.json` | 最终选用的 38 张 Lorem Picsum（Unsplash）照片 `[id, 场景类]`：sky 10 / green 8 / golden 8 / night 6 / street 6 |
| `ig_filter_signature.json` | 25 支 pilgram（开源 Instagram 滤镜）在 12 张输入上的平均变换：Δ对比 / Δ饱和 / 黑位白位 / 阴影·高光色调 / 蓝天绿植变化 |
| `teacher_targets.json` | 「老师滤镜」（clarendon / lofi / kelvin / nashville / mayfair）按场景类作用在 38 张上的风格签名（目标区间参照） |
| `ref_assignment.json` | 9 张参考图被 `detect_preset` 分到的预设（day 2 / golden 3 / night 3 / moody 1） |

`raw/`（1200×1500 的 38 张原图，约 13MB）、`thumbs/`（973 张 240px 缩略图，约 12MB）不入库；重建方法：

```bash
python analysis/fetch_picsum.py thumbs   # 抓列表 + 973 张缩略图 + 统计（约 10–20 分钟，看网速）
python analysis/fetch_picsum.py pull     # 下载 selected.json 里的 38 张到 raw/
python analysis/learn_ig_filters.py      # 滤镜力度参照 → ig_filter_signature.json
python analysis/teacher_style.py         # 老师滤镜签名 + 对照图 → teacher_targets.json
python analysis/try_preset.py analysis/trials.json   # 在 38 张上看某个假设的倍率/护栏
node analysis/eval_autofit.mjs <fix_dir> <out_dir>  # 端到端跑工作台 autoFit（先 python analysis/dump_dataset_raw.py <fix_dir>）
```

素材来源：Lorem Picsum（<https://picsum.photos>，图片来自 Unsplash，Unsplash License），作者信息见 `list.json`（本地生成）或 picsum 列表接口。
