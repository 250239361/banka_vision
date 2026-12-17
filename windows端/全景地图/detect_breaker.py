# -*- coding: utf-8 -*-
"""断路器分合状态检测（独立脚本）。
读视频，与 分位参考/合位参考 图比对，输出 JSON：{"state":"合位"/"分位", ...}
"""
import json
from pathlib import Path
import numpy as np
from PIL import Image
from skimage.feature import match_template

_HERE = Path(__file__).resolve().parent
_CFG = json.load(open(_HERE / "路径配置.json", encoding="utf-8"))
VIDEO = _CFG["视频路径"]
FEN = _CFG["分位参考"]
HE = _CFG["合位参考"]


def load_gray(p):
    return np.array(Image.open(p).convert("L"))


def read_frames(video, n=9):
    import cv2
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        return []
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        cap.release()
        return []
    idxs = [int(total * i / (n + 1)) for i in range(1, n + 1)]
    frames = []
    for i in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = cap.read()
        if ok:
            frames.append(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY))
    cap.release()
    return frames


def best_match(gray, ref):
    best = (-1.0, 0.0)
    for s in (0.8, 1.0, 1.2, 1.5, 1.8, 2.0, 2.2, 2.5, 3.0):
        th = int(round(ref.shape[0] * s)); tw = int(round(ref.shape[1] * s))
        if th < 15 or tw < 15 or th > gray.shape[0] or tw > gray.shape[1]:
            continue
        tpl = np.array(Image.fromarray(ref).resize((tw, th)))
        c = match_template(gray, tpl, pad_input=True)
        sc = float(c.max())
        if sc > best[0]:
            best = (sc, s)
    return best


def main():
    try:
        fen = load_gray(FEN)
        he = load_gray(HE)
    except Exception as e:
        print(json.dumps({"state": "未知", "error": "参考图读取失败: %s" % e}, ensure_ascii=True))
        return
    frames = read_frames(VIDEO)
    if not frames:
        print(json.dumps({"state": "未知", "error": "无法读取视频"}, ensure_ascii=True))
        return
    fen_scores = [best_match(g, fen)[0] for g in frames]
    he_scores = [best_match(g, he)[0] for g in frames]
    fen_avg = float(np.mean(fen_scores))
    he_avg = float(np.mean(he_scores))
    state = "合位" if he_avg > fen_avg else "分位"
    print(json.dumps({
        "state": state,
        "合位参考平均匹配": round(he_avg, 4),
        "分位参考平均匹配": round(fen_avg, 4),
        "帧数": len(frames),
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()