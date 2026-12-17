# 开关柜 / 断路器状态检测装置

基于 **数据驱动模板匹配 + 自动标定** 的开关柜、断路器状态检测原型项目。

输入三个文件夹：
- `标准面板/`：标准面板参考图（1 张）；
- `状态位置视图/`：不同状态的面板照片，文件名即状态描述（19 张，已解析为结构化状态）；
- `待检测视频/`：待检测的视频文件（3 段）。

输出：
- `output/检测报告_*.docx`：Word 检测报告（总览 + 模板清单 + 各视频时间线）；
- `output/检测结果_*.xlsx`：Excel 结果（汇总 / 柜子状态 / 时间线 / 模板清单）；
- `output/检测结果_*.json`：完整结构化结果；
- `output/检测结果_*.csv`：逐帧结果；
- `data/state_labels.json`：由文件名解析出的“状态描述文件”；
- `data/state_rules.json`：状态推断规则 + 每张标注图的推断结果（工作/热备/冷备/异常/未知）；
- `data/indicator_regions.json`：自动标定出的候选指示灯区域；
- `data/change_heatmap.png`：面板变化热力图（可视化哪些区域会随状态变化）；
- `output/柜子定位预览/`：柜子框选预览图（核对柜子定位效果）。

## 目录结构

```
开关柜状态检测/
├── README.md             本文件
├── 思路说明.md           设计思路与算法说明
├── 操作说明.md           使用与二次开发说明
├── requirements.txt      Python 依赖
├── config.json           检测参数配置
├── 路径配置.json         输入/输出文件夹路径（改路径只改这里）
├── main.py               一键入口
├── state_parser.py       文件名 -> 结构化状态
├── state_rules.py        状态推断与异常判定（工作/热备/冷备/异常/未知）
├── cabinets.py           柜子检测与编号（统计柜子数、每柜状态）
├── core.py               图像读写 / 相似度 / 对齐
├── templates.py          模板库构建
├── calibrate.py          指示灯区域自动标定
├── augment.py           数据扩充（模板增强：缩放/旋转/亮度等）
├── validate.py          鲁棒性自检（模拟不同机位画面评估准确率）
├── detector.py           检测器（粗筛+精排，按状态算置信度差）
├── enhance.py            输入图像清晰度增强（可选，默认关）
├── video.py              视频 / 帧读取
├── report.py             结果输出（Word/Excel/JSON/CSV）
├── tools/extract_frames.py  抽帧工具
├── data/                 生成的中间文件（状态描述等）
└── output/               检测结果
```

## 环境

Python 3.9+，安装依赖：

```bash
pip install -r requirements.txt
```

视频读取有三种方式，满足其一即可：
1. `opencv-python`（推荐，最稳）；
2. 系统里可用的 `ffmpeg`（把路径填入 `config.json` 的 `ffmpeg路径`，或设环境变量 `FFMPEG_PATH`）；
3. 先用 `tools/extract_frames.py` 抽帧，再用 `python main.py --frames <帧目录>` 检测。

## 快速开始

1. 目录在 `路径配置.json` 里改；检测阈值等参数在 `config.json` 里改；
2. 运行：
   ```bash
   python main.py
   ```
3. 查看 `output/` 下的报告。

## 重要说明

本版采用“整图模板匹配”判定状态，其精度高度依赖 **视频画面与模板照片的相似程度**（同一机位、角度、光照时效果最好）。
当前提供的三段视频与模板照片取景/画面差异较大，检测的“置信度差”很小，因此大多数帧被如实标记为“无法识别/低区分度”。
如何提高精度、如何校准，详见《操作说明.md》与《思路说明.md》。