# -*- coding: utf-8 -*-
"""鲁棒性自检：对每张模板施加随机的 缩放/旋转/平移/亮度/对比度/模糊 扰动，
模拟“同一面板在拍摄位置、角度、光照不同”的新画面，评估检测器能否正确识别。

输出指标：
  Top-1 准确率：扰动后仍被正确识别为原状态的比例；
  Top-3 准确率：正确状态落在置信度前三的比例；
  平均置信度 / 平均置信度差。

用法：
    python validate.py                 # 同时对比“扩充开/关”
    python validate.py --n 30          # 每张模板生成 30 个扰动样本
"""
import os
import sys
import json
import argparse

import numpy as np

import core
import templates
import augment
import detector

HERE = os.path.dirname(os.path.abspath(__file__))


def make_perturbed(gray, rng):
    """对模板做随机扰动，返回 (扰动图, 参数dict)。"""
    h, w = gray.shape
    scale = float(rng.uniform(0.75, 1.3))
    rot = float(rng.uniform(-5, 5))
    dx = float(rng.uniform(-0.08, 0.08) * w)
    dy = float(rng.uniform(-0.08, 0.08) * h)
    g = augment.geometric(gray, scale=scale, rot=rot)
    g = augment.shift(g, dx=dx, dy=dy)
    g = augment.brightness(g, float(rng.uniform(0.7, 1.3)))
    g = augment.contrast(g, float(rng.uniform(0.85, 1.2)))
    if rng.random() < 0.5:
        g = augment.blur(g, float(rng.uniform(0.4, 1.4)))
    return g, {"scale": round(scale, 2), "rot": round(rot, 1),
               "dx": round(dx, 1), "dy": round(dy, 1)}


def evaluate(det, base_templates, n_per=30, seed=0):
    """返回 {样本数, Top1准确率, 平均置信度, 平均置信度差}。"""
    rng = np.random.default_rng(seed)
    full = [t for t in base_templates if t["is_full_panel"]]
    total = 0
    top1 = 0
    confs, margins = [], []
    for t in full:
        gray = core.resize_to_max(t["gray_work"], det.match_dim)
        for _ in range(n_per):
            pg, _ = make_perturbed(gray, rng)
            best, score, margin, _ = det.detect_frame(pg)
            total += 1
            confs.append(score)
            margins.append(margin)
            if best["file"] == t["file"]:
                top1 += 1
    return {
        "样本数": total,
        "Top1准确率": round(top1 / total, 4) if total else 0.0,
        "平均置信度": round(float(np.mean(confs)), 4) if confs else 0.0,
        "平均置信度差": round(float(np.mean(margins)), 4) if margins else 0.0,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    args = ap.parse_args()

    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
    paths_file = os.path.join(HERE, "路径配置.json")
    if os.path.exists(paths_file):
        for k, v in json.load(open(paths_file, encoding="utf-8")).items():
            if not k.startswith("_"):
                cfg[k] = v
    sta = os.path.normpath(os.path.join(HERE, cfg.get("状态位置视图目录", "../状态位置视图")))
    std = os.path.normpath(os.path.join(HERE, cfg.get("标准面板目录", "../标准面板")))
    lib = templates.build_templates(sta, std, work_dim=int(cfg.get("工作分辨率", 384)))
    match_dim = int(cfg.get("匹配分辨率", 256))

    print("鲁棒性自检：对 %d 张整柜模板各生成 %d 个随机扰动样本" %
          (sum(1 for t in lib["templates"] if t["is_full_panel"]), args.n))

    for on in (False, True):
        a = dict(cfg.get("数据扩充", {}))
        a["enabled"] = on
        variants = augment.build_variants(lib["templates"], a, match_dim=match_dim)
        det = detector.Detector(variants, cfg)
        r = evaluate(det, lib["templates"], n_per=args.n)
        print("数据扩充%s: 变体 %4d | Top1 %.1f%% | 平均置信度 %.4f | 平均置信度差 %.4f" % (
            "开" if on else "关", len(variants),
            r["Top1准确率"] * 100, r["平均置信度"], r["平均置信度差"]))


if __name__ == "__main__":
    main()