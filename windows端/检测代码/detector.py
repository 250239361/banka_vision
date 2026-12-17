# -*- coding: utf-8 -*-
"""检测器：把单帧画面与“模板变体库”匹配，输出最接近的状态及置信度。

匹配策略（两级，兼顾速度与鲁棒性）：
  1) 帧与所有变体统一缩放到“匹配分辨率”；
  2) 用 FFT 归一化互相关（平移不变）对全部变体快速粗筛；
  3) 对粗筛前 K 个变体再做结构相似度 SSIM 精排；
  4) 每个“父模板”取最高分作为该状态的得分，取最高分状态；
  5) “置信度差(margin)”= 最高状态分 - 次高状态分，只有置信度与 margin 都达标才判为识别。

可选：config 中 use_homography=true 时对前 K 个再做单应对齐（更准但更慢）。
"""
import numpy as np

import core


class Detector:
    def __init__(self, variants, config):
        self.variants = variants
        self.match_dim = int(config.get("匹配分辨率", 256))
        self.threshold = float(config.get("检测置信度阈值", 0.30))
        self.margin_threshold = float(config.get("最小置信度差", 0.02))
        self.top_k = int(config.get("精细比对候选数", 25))
        self.use_homography = bool(config.get("use_homography", False))

        # 父模板信息（file -> {file,label,summary}）
        self.match_shape = variants[0]["gray"].shape if variants else (192, 256)
        self.parents = {}
        for v in variants:
            f = v["parent_file"]
            if f not in self.parents:
                self.parents[f] = {"file": f, "label": v["label"], "summary": v["summary"]}
            # 预计算零均值 FFT，供逐帧批量 NCC 复用
            v["_prep"] = core.ncc_prep(v["gray"])

    def detect_frame(self, frame_gray):
        """返回 (best_dict, confidence, margin, matched_variant_desc)。"""
        fg = core.resize_to_max(frame_gray, self.match_dim)
        fg = core.resize_gray(fg, self.match_shape)
        fgp = core.ncc_prep(fg)
        n = len(self.variants)
        scores = np.empty(n, dtype=np.float64)
        for i, v in enumerate(self.variants):
            scores[i] = (core.ncc_score(fgp, v["_prep"]) + 1.0) / 2.0

        k = min(self.top_k, n)
        top_idx = np.argpartition(-scores, k - 1)[:k]
        for i in top_idx:
            s = float(np.clip(core.ssim(fg, self.variants[i]["gray"]), 0.0, 1.0))
            if s > scores[i]:
                scores[i] = s

        # 每个父模板取最高分（同一状态的不同变体视为同一状态）
        parent_best = {}
        best_variant = {}
        for i, v in enumerate(self.variants):
            p = v["parent_file"]
            if p not in parent_best or scores[i] > parent_best[p]:
                parent_best[p] = scores[i]
                best_variant[p] = v

        ordered = sorted(parent_best.items(), key=lambda x: -x[1])
        best_parent_file = ordered[0][0]
        best_score = float(ordered[0][1])
        second_score = float(ordered[1][1]) if len(ordered) > 1 else 0.0
        margin = best_score - second_score

        best = dict(self.parents[best_parent_file])
        best["desc"] = best_variant[best_parent_file]["desc"]
        return best, best_score, margin, best_variant[best_parent_file]["desc"]

    def detect_frames(self, frames):
        """frames: [(t_sec, idx, gray), ...] -> 逐帧结果列表。"""
        out = []
        for t, idx, gray in frames:
            best, score, margin, desc = self.detect_frame(gray)
            recognized = score >= self.threshold and margin >= self.margin_threshold
            out.append({
                "t": round(float(t), 2),
                "idx": int(idx),
                "confidence": round(float(score), 4),
                "margin": round(float(margin), 4),
                "recognized": bool(recognized),
                "best_file": best["file"],
                "summary": best["summary"],
                "state": best["label"],
                "matched_variant": desc,
            })
        return out


def build_timeline(frame_results):
    """把逐帧结果合并成状态时间段（相邻同状态合并）。"""
    if not frame_results:
        return []
    segments = []
    cur = dict(frame_results[0])
    cur["start_t"] = frame_results[0]["t"]
    cur["end_t"] = frame_results[0]["t"]
    for r in frame_results[1:]:
        same = (r["summary"] == cur["summary"] and r["best_file"] == cur["best_file"])
        if same and (r["t"] - cur["end_t"]) <= 2.0:
            cur["end_t"] = r["t"]
        else:
            segments.append(cur)
            cur = dict(r)
            cur["start_t"] = r["t"]
            cur["end_t"] = r["t"]
    segments.append(cur)
    return segments


def summarize_timeline(frame_results, segments):
    """统计：主状态、低置信度占比、平均置信度/置信度差等。"""
    stats = {
        "帧数": len(frame_results),
        "段数": len(segments),
        "平均置信度": 0.0,
        "平均置信度差": 0.0,
        "低置信度段数": 0,
        "低置信度占比": 0.0,
        "主状态": "无",
        "状态时长": {},
    }
    if not frame_results:
        return stats
    stats["平均置信度"] = round(float(np.mean([r["confidence"] for r in frame_results])), 4)
    stats["平均置信度差"] = round(float(np.mean([r.get("margin", 0) for r in frame_results])), 4)
    low = sum(1 for s in segments if not s["recognized"])
    dur = {}
    for s in segments:
        d = s["end_t"] - s["start_t"] + 0.01
        key = s["summary"]
        dur[key] = dur.get(key, 0) + d
    dominant = max(dur.items(), key=lambda kv: kv[1])[0] if dur else "无"
    stats["低置信度段数"] = low
    stats["低置信度占比"] = round(low / len(segments), 3) if segments else 0.0
    stats["主状态"] = dominant
    stats["状态时长"] = {k: round(v, 2) for k, v in dur.items()}
    return stats