# -*- coding: utf-8 -*-
"""柜子检测与编号：统计视频中出现的柜子数量，给每个柜子编号并输出各自状态。

思路：
  1) 用一个“柜面模板”图（默认取标准面板第一张，可在 config 里指定）做单个柜面的模板；
  2) 对每一帧做多尺度归一化互相关（match_template），找局部峰值 = 候选柜面位置；
  3) 跨帧把位置相近的峰值聚成“柜子”，再做重叠框合并(NMS)；
  4) 按“从左到右、从上到下”排序编号（柜1、柜2、…），裁剪各自区域跑状态检测。

命名/排序约定（可自行修改）：
  - 名称：柜1、柜2、柜3 …；
  - 排序：先按横向位置 x 从左到右，再按纵向位置 y 从上到下。

重要：柜子定位的准确性完全取决于“柜面模板”是否与视频里的柜子长得像。
      若模板与视频画面不是同一场景，会大量误检；请用视频里真实柜面截图替换模板。
"""
import os
import numpy as np

import core

try:
    from skimage.feature import match_template, peak_local_max
    HAVE_SKIMAGE = True
except Exception:
    HAVE_SKIMAGE = False


def load_cabinet_template(std_dir, ref_width=320, explicit_path=None):
    """加载柜面模板并缩放到参考宽度（保持宽高比）。优先用 explicit_path。"""
    path = explicit_path if explicit_path and os.path.isfile(explicit_path) else None
    if path is None and std_dir and os.path.isdir(std_dir):
        for fn in sorted(os.listdir(std_dir)):
            if fn.lower().endswith(core.SUPPORTED_EXT):
                path = os.path.join(std_dir, fn)
                break
    if path is None:
        return None
    g = core.load_gray(path, max_dim=900)
    h, w = g.shape
    scale = ref_width / w
    return core.resize_gray(g, (max(1, int(round(h * scale))), ref_width))


def detect_cabinet_regions(frame, template, cfg):
    """单帧多尺度匹配，返回候选柜面 [(cy, cx, score, (th, tw))]（中心坐标）。"""
    if not HAVE_SKIMAGE or template is None:
        return []
    scales = cfg.get("缩放比例", [0.5, 0.7, 1.0, 1.3, 1.6])
    min_score = float(cfg.get("最小相关度", 0.5))
    min_dist = int(cfg.get("最小距离", 60))
    n_max = int(cfg.get("最多柜子数", 12))
    fh, fw = frame.shape
    peaks = []
    for s in scales:
        th = int(round(template.shape[0] * s))
        tw = int(round(template.shape[1] * s))
        if th < 20 or tw < 20 or th > fh or tw > fw:
            continue
        t = core.resize_gray(template, (th, tw))
        corr = match_template(frame, t, pad_input=True)
        ps = peak_local_max(corr, min_distance=min_dist,
                            threshold_abs=min_score, num_peaks=n_max)
        for y, x in ps:
            peaks.append((int(y), int(x), float(corr[y, x]), (th, tw)))
    return peaks


def _iou(a, b):
    y0 = max(a[0], b[0]); x0 = max(a[1], b[1])
    y1 = min(a[2], b[2]); x1 = min(a[3], b[3])
    inter = max(0, y1 - y0) * max(0, x1 - x0)
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / max(1e-6, area_a + area_b - inter)


def track_cabinets(peaks_per_frame, frame_shape, cfg):
    """跨帧聚类 + 重叠合并(NMS) + 排序编号。返回柜子列表。"""
    min_frames = int(cfg.get("最少出现帧数", 2))
    dist_thresh = int(cfg.get("最小距离", 60))
    iou_thresh = float(cfg.get("盒子去重阈值", 0.4))
    fh, fw = frame_shape

    all_peaks = []
    for t, peaks in peaks_per_frame:
        for cy, cx, score, (th, tw) in peaks:
            all_peaks.append({"t": t, "y": cy, "x": cx, "h": th, "w": tw, "score": score})
    if not all_peaks:
        return []

    clusters = []
    for p in all_peaks:
        placed = False
        for c in clusters:
            if abs(p["y"] - c["cy"]) < dist_thresh and abs(p["x"] - c["cx"]) < dist_thresh:
                c["items"].append(p)
                c["cy"] = float(np.mean([q["y"] for q in c["items"]]))
                c["cx"] = float(np.mean([q["x"] for q in c["items"]]))
                placed = True
                break
        if not placed:
            clusters.append({"cy": float(p["y"]), "cx": float(p["x"]), "items": [p]})

    clusters = [c for c in clusters if len(c["items"]) >= min_frames]

    # 计算每个簇的 bbox，再做 NMS 合并重叠框
    boxes = []
    for c in clusters:
        cy = int(np.median([q["y"] for q in c["items"]]))
        cx = int(np.median([q["x"] for q in c["items"]]))
        th = int(np.median([q["h"] for q in c["items"]]))
        tw = int(np.median([q["w"] for q in c["items"]]))
        y0 = max(0, cy - th // 2); y1 = min(fh, cy + th // 2)
        x0 = max(0, cx - tw // 2); x1 = min(fw, cx + tw // 2)
        boxes.append({"items": c["items"], "box": [y0, x0, y1, x1]})

    merged = []
    for b in boxes:
        hit = None
        for m in merged:
            if _iou(b["box"], m["box"]) > iou_thresh:
                hit = m
                break
        if hit:
            hit["items"].extend(b["items"])
            y0 = min(hit["box"][0], b["box"][0]); x0 = min(hit["box"][1], b["box"][1])
            y1 = max(hit["box"][2], b["box"][2]); x1 = max(hit["box"][3], b["box"][3])
            hit["box"] = [y0, x0, y1, x1]
        else:
            merged.append(b)

    # 排序：左→右，再上→下
    merged.sort(key=lambda m: ((m["box"][1] + m["box"][3]) / 2, (m["box"][0] + m["box"][2]) / 2))

    cabinets = []
    for i, m in enumerate(merged):
        y0, x0, y1, x1 = m["box"]
        cabinets.append({
            "id": "柜%d" % (i + 1),
            "cy": (y0 + y1) // 2, "cx": (x0 + x1) // 2,
            "th": y1 - y0, "tw": x1 - x0,
            "bbox": [y0, x0, y1, x1],
            "n_frames": len(m["items"]),
            "score": round(float(np.mean([q["score"] for q in m["items"]])), 3),
        })
    return cabinets


def crop_region(frame, cabinet):
    """按柜子 bbox 裁剪帧。"""
    y0, x0, y1, x1 = cabinet["bbox"]
    return frame[y0:y1, x0:x1]


def draw_boxes(frame, cabinets, path):
    """把柜子框画到一帧上并保存（供人工核对定位效果）。"""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return
    rgb = np.stack([frame, frame, frame], axis=-1).astype(np.uint8)
    im = Image.fromarray(rgb)
    d = ImageDraw.Draw(im)
    for cab in cabinets:
        y0, x0, y1, x1 = cab["bbox"]
        d.rectangle([x0, y0, x1, y1], outline=(255, 0, 0), width=3)
        d.text((x0, max(0, y0 - 16)), cab["id"], fill=(255, 0, 0))
    im.save(path)