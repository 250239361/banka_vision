# -*- coding: utf-8 -*-
"""批量检测断路器分合位：优先用「分位/合位平均图（质心）」做整图相关度判定，
平均图由现场照片生成，能抵消拍摄角度/光照抖动，准确率明显高于单张模板匹配。
若平均图缺失，则回退到原 分位参考/合位参考 的多尺度模板匹配。

用法：python detect_folder.py <文件夹路径>
输出 JSON：{"ok":true, "total":N, "results":[{"file":"a.jpg","state":"合位",...}]}
"""
import json
import sys
import os
from pathlib import Path
import numpy as np
from PIL import Image
from skimage.feature import match_template

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

_HERE = Path(__file__).resolve().parent
_CFG = json.load(open(_HERE / "路径配置.json", encoding="utf-8"))
FEN = _CFG["分位参考"]
HE = _CFG["合位参考"]

# 质心参考（平均图，若存在则优先使用）
_CENTROID_DIR = _HERE / "参考图"
CENTROID_FEN = _CENTROID_DIR / "分位平均.jpg"
CENTROID_HE = _CENTROID_DIR / "合位平均.jpg"
_SZ = (160, 120)


def load_gray(p):
    return np.array(Image.open(p).convert("L"))


def norm_corr(a, b):
    a = a.astype(np.float32) - a.mean()
    b = b.astype(np.float32) - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9))


def resize(gray, sz):
    return np.array(Image.fromarray(gray).resize(sz))


def best_match(gray, ref):
    best = (-1.0, 0.0)
    for s in (0.8, 1.0, 1.2, 1.5, 1.8, 2.0, 2.2, 2.5, 3.0):
        th = int(round(ref.shape[0] * s))
        tw = int(round(ref.shape[1] * s))
        if th < 15 or tw < 15 or th > gray.shape[0] or tw > gray.shape[1]:
            continue
        tpl = np.array(Image.fromarray(ref).resize((tw, th)))
        c = match_template(gray, tpl, pad_input=True)
        sc = float(c.max())
        if sc > best[0]:
            best = (sc, s)
    return best


def main():
    # 优先用 CNN 模型（若已训练）：迁移学习准确率更高
    _cnn_venv = Path(r"F:\大疆全景实现\检测代码\.venv_dl\Scripts\python.exe")
    _cnn_script = Path(r"F:\大疆全景实现\检测代码\detect_cnn.py")
    _cnn_model = Path(r"F:\大疆全景实现\检测代码\breaker_cnn.pt")
    if _cnn_model.exists() and _cnn_script.exists() and _cnn_venv.exists() and len(sys.argv) >= 2:
        import subprocess
        try:
            r = subprocess.run([str(_cnn_venv), str(_cnn_script), sys.argv[1]],
                               capture_output=True, timeout=300)
            out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
            if out:
                print(out)
                return
        except Exception:
            pass
        # CNN 失败则回退到质心法

    folder = sys.argv[1] if len(sys.argv) >= 2 else ""
    single_file = None
    if os.path.isfile(folder):
        single_file = os.path.basename(folder)
        folder = os.path.dirname(folder) or "."
    elif not os.path.isdir(folder):
        print(json.dumps({"ok": False, "error": "路径不存在（请输入文件夹或单个图片文件）: %s" % folder},
                         ensure_ascii=False))
        return

    try:
        fen_tpl = load_gray(FEN)
        he_tpl = load_gray(HE)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "参考图读取失败: %s" % e}, ensure_ascii=False))
        return

    # 质心参考（若存在）
    use_centroid = CENTROID_FEN.exists() and CENTROID_HE.exists()
    fen_avg = load_gray(str(CENTROID_FEN)) if use_centroid else None
    he_avg = load_gray(str(CENTROID_HE)) if use_centroid else None

    exts = {".jpg", ".jpeg", ".png", ".bmp"}
    if single_file:
        files = [single_file] if os.path.splitext(single_file)[1].lower() in exts else []
    else:
        files = sorted(f for f in os.listdir(folder)
                       if os.path.splitext(f)[1].lower() in exts)
    if not files:
        print(json.dumps({"ok": False, "error": "文件夹里没有图片"}, ensure_ascii=False))
        return

    results = []
    for f in files:
        fp = os.path.join(folder, f)
        try:
            gray = load_gray(fp)
        except Exception as e:
            results.append({"file": f, "state": "未知", "error": str(e)})
            continue

        if use_centroid:
            # 主判定：整图相关度到 分位平均/合位平均
            g = resize(gray, _SZ)
            fen_sc = norm_corr(g, fen_avg)
            he_sc = norm_corr(g, he_avg)
        else:
            # 回退：原模板多尺度匹配
            fen_sc = best_match(gray, fen_tpl)[0]
            he_sc = best_match(gray, he_tpl)[0]

        state = "合位" if he_sc > fen_sc else "分位"
        results.append({
            "file": f,
            "state": state,
            "合位匹配": round(he_sc, 4),
            "分位匹配": round(fen_sc, 4),
        })

    print(json.dumps({
        "ok": True,
        "folder": folder,
        "total": len(results),
        "results": results,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
