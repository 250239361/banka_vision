# -*- coding: utf-8 -*-
"""柜子面板计数与定位（镜头平移场景）。

原理：
  镜头从左到右平移，柜子面板依次出现。用相位相关估计相邻帧镜头平移，
  把每帧检测到的面板映射到"世界坐标"（帧内x + 累计平移），再聚类计数。
"""
import numpy as np
import core

try:
    from skimage.feature import match_template, peak_local_max
    from skimage.registration import phase_cross_correlation
    HAVE_SKIMAGE = True
except Exception:
    HAVE_SKIMAGE = False


def estimate_pan(frames):
    """相邻帧相位相关，返回每帧累计平移 dx。"""
    if not HAVE_SKIMAGE:
        return np.zeros(len(frames))
    cum = [0.0]
    for i in range(1, len(frames)):
        a2 = core.resize_gray(frames[i - 1][2], (180, 320))
        b2 = core.resize_gray(frames[i][2], (180, 320))
        sh, _, _ = phase_cross_correlation(a2, b2, upsample_factor=4)
        cum.append(cum[-1] + sh[1] * 2.0)
    return np.array(cum)


def detect_panels_world(frames, tpl_path, y_band=(110, 200)):
    """返回 [(world_x, score, frame_idx, x, y)]。"""
    if not HAVE_SKIMAGE:
        return []
    tpl = core.load_gray(tpl_path)
    cum = estimate_pan(frames)
    out = []
    for i, (t, idx, g) in enumerate(frames):
        dx = cum[i]
        for s in (0.8, 1.0, 1.3, 1.6):
            th = int(round(tpl.shape[0] * s)); tw = int(round(tpl.shape[1] * s))
            if th > g.shape[0] or tw > g.shape[1]:
                continue
            t0 = core.resize_gray(tpl, (th, tw))
            c = match_template(g, t0, pad_input=True)
            ps = peak_local_max(c, min_distance=35, threshold_abs=0.6, num_peaks=8)
            for y, x in ps:
                if y_band[0] <= y <= y_band[1]:
                    out.append((int(x + dx), float(c[y, x]), i, int(x), int(y)))
    return out


def cluster_panels(detections, bin_width=90, min_hits=4):
    """世界坐标聚类，返回 [(world_center, 命中数, 最佳样本)]。"""
    if not detections:
        return []
    xs = np.array([d[0] for d in detections])
    lo, hi = int(xs.min()), int(xs.max())
    bins = list(range(lo, hi + bin_width, bin_width))
    hist, edges = np.histogram(xs, bins=bins + [hi + bin_width])
    clusters = []
    for i in range(len(hist)):
        if hist[i] < min_hits:
            continue
        c0, c1 = edges[i], edges[i + 1]
        # 该箱内取分最高的样本作为代表
        members = [d for d in detections if c0 <= d[0] < c1]
        best = max(members, key=lambda d: d[1])
        clusters.append({
            "world_x": (c0 + c1) / 2.0,
            "hits": int(hist[i]),
            "best_score": best[1],
            "frame_idx": best[2],
            "x": best[3], "y": best[4],
        })
    return clusters