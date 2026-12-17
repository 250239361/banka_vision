# -*- coding: utf-8 -*-
"""自动标定：从“状态位置视图”标注图中自动发现指示灯/变化区域，生成状态描述文件。

流程：
  1) 载入整柜面板图，挑选参考图，将各图对齐到参考坐标系；
  2) 计算逐像素标准差（变化图）——变化大的位置通常是会亮的指示灯或数码管；
  3) 阈值分割 + 连通域，得到候选“指示灯区域”；
  4) 输出 indicator_regions.json 与变化热力图 change_heatmap.png。

说明：该标定为“自动初筛”，区域与语义（哪个区域对应哪个指示灯）需结合
      标准面板与人工经验确认，详见《操作说明.md》。
"""
import os
import json
import numpy as np

import core
import templates as tpl

try:
    from scipy import ndimage
    HAVE_SCIPY = True
except Exception:
    HAVE_SCIPY = False


def _align_stack(full_templates, ref_gray):
    """把整柜面板图对齐到参考图，返回 [(file, warped, method, inliers)]。"""
    aligned = []
    for t in full_templates:
        g = t["gray_work"]
        if g.shape != ref_gray.shape:
            g = core.resize_gray(g, ref_gray.shape)
        H, n_in = core.find_homography(g, ref_gray)
        if H is not None:
            w = core.warp_gray(g, H, ref_gray.shape)
            if w is not None:
                aligned.append((t["file"], w, "homography", n_in))
                continue
        aligned.append((t["file"], g, "raw", 0))
    return aligned


def _connected_components(mask):
    if HAVE_SCIPY:
        labels, n = ndimage.label(mask)
        return labels, n
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    n = 0
    for i in range(h):
        for j in range(w):
            if mask[i, j] and labels[i, j] == 0:
                n += 1
                stack = [(i, j)]
                labels[i, j] = n
                while stack:
                    y, x = stack.pop()
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and labels[ny, nx] == 0:
                            labels[ny, nx] = n
                            stack.append((ny, nx))
    return labels, n


def _threshold(std_map):
    """对标准差图自适应取阈值；返回 mask。"""
    v = std_map[std_map > 0]
    if v.size == 0:
        return np.zeros_like(std_map, dtype=bool)
    # 用中位数 + k*MAD 做稳健阈值（比 Otsu 更抗整体噪声）
    med = np.median(v)
    mad = np.median(np.abs(v - med))
    if mad < 1e-6:
        thr = float(np.percentile(v, 90))
    else:
        thr = med + 3.0 * mad
    thr = max(thr, 12.0)
    return std_map > thr


def calibrate(sta_dir, data_dir, calib_dim=900, min_area=15):
    """执行标定，返回 (regions, heatmap_path, std_map)。"""
    os.makedirs(data_dir, exist_ok=True)
    lib = tpl.build_templates(sta_dir, None, work_dim=calib_dim)
    templates = lib["templates"]
    full = [t for t in templates if t["is_full_panel"]]
    if not full:
        full = templates
    ref = tpl.pick_reference(templates)
    ref_gray = ref["gray_work"]

    aligned = _align_stack(full, ref_gray)
    stack = [w for _, w, _, _ in aligned if w is not None]
    if len(stack) < 2:
        return [], None, None

    stack = np.stack(stack).astype(np.float32)
    std_map = np.std(stack, axis=0)

    heatmap_path = os.path.join(data_dir, "change_heatmap.png")
    _save_heatmap(std_map, heatmap_path)

    mask = _threshold(std_map)
    if HAVE_SCIPY:
        mask = ndimage.binary_closing(mask, iterations=1).astype(bool)

    labels, n = _connected_components(mask)
    regions = []
    for cid in range(1, n + 1):
        ys, xs = np.where(labels == cid)
        if len(ys) < min_area:
            continue
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
        region_vals = [float(np.mean(w[y0:y1 + 1, x0:x1 + 1])) for w in stack]
        regions.append({
            "id": cid,
            "bbox": [y0, x0, y1, x1],  # 参考图坐标系 [y0, x0, y1, x1]
            "area": int(len(ys)),
            "mean_gray_per_image": [round(v, 1) for v in region_vals],
            "files": [f for f, _, _, _ in aligned],
        })
    regions.sort(key=lambda r: -r["area"])

    out = {
        "参考图": ref["file"],
        "参考图尺寸": [int(ref_gray.shape[0]), int(ref_gray.shape[1])],
        "参与标定图数量": len(stack),
        "std_min": round(float(std_map.min()), 2),
        "std_max": round(float(std_map.max()), 2),
        "std_mean": round(float(std_map.mean()), 2),
        "区域数量": len(regions),
        "regions": regions,
    }
    with open(os.path.join(data_dir, "indicator_regions.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return regions, heatmap_path, std_map


def _save_heatmap(std_map, path):
    """保存变化热力图。优先 matplotlib，否则存灰度图。"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.figure(figsize=(8, 6))
        plt.imshow(std_map, cmap="hot", interpolation="nearest")
        plt.colorbar(label="pixel std")
        plt.title("Panel change heatmap (auto-calibration)")
        plt.axis("off")
        plt.tight_layout()
        plt.savefig(path, dpi=120, bbox_inches="tight")
        plt.close()
    except Exception:
        v = std_map - std_map.min()
        v = v / (v.max() + 1e-9) * 255.0
        core.save_image(v, path)