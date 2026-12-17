# -*- coding: utf-8 -*-
"""面板「工作状态」批量检测：读文件夹图片，用状态模板库匹配，输出 JSON。

用法：python detect_panel.py <文件夹路径>
输出：{"ok":true, "total":N, "results":[{"file":"a.jpg","state":"运行",...}]}

依赖：状态位置视图 / 标准面板 目录（模板来源，位于原项目）。
"""
import os
import sys
import json

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
# 状态模板来源（原项目位置）
STA_DIR = r"F:\工作\景浩南\人才入库\2026人才立项\状态位置视图"
STD_DIR = r"F:\工作\景浩南\人才入库\2026人才立项\标准面板"

sys.path.insert(0, HERE)
import core
import state_parser
import templates
import augment
import detector


def main():
    folder = sys.argv[1] if len(sys.argv) >= 2 else ""
    single_file = None
    if os.path.isfile(folder):
        single_file = os.path.basename(folder)
        folder = os.path.dirname(folder) or "."
    elif not os.path.isdir(folder):
        print(json.dumps({"ok": False, "error": "路径不存在（请输入文件夹或单个图片文件）: %s" % folder},
                         ensure_ascii=False))
        return

    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))

    try:
        state_labels = state_parser.parse_directory(STA_DIR)
        lib = templates.build_templates(STA_DIR, STD_DIR,
                                        work_dim=int(cfg.get("工作分辨率", 384)))
        variants = augment.build_variants(lib["templates"],
                                          cfg.get("数据扩充", {}),
                                          match_dim=int(cfg.get("匹配分辨率", 256)))
        det = detector.Detector(variants, cfg)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "模板初始化失败: %s" % e},
                         ensure_ascii=False))
        return

    if single_file:
        files = [single_file] if single_file.lower().endswith(core.SUPPORTED_EXT) else []
    else:
        files = sorted(fn for fn in os.listdir(folder)
                       if fn.lower().endswith(core.SUPPORTED_EXT))
    if not files:
        print(json.dumps({"ok": False, "error": "文件夹里没有图片"},
                         ensure_ascii=False))
        return

    max_dim = int(cfg.get("视频帧最大尺寸", 640))
    results = []
    for fn in files:
        try:
            g = core.load_gray(os.path.join(folder, fn), max_dim=max_dim)
        except Exception as e:
            results.append({"file": fn, "state": "未知", "error": str(e)})
            continue
        best, score, margin, _desc = det.detect_frame(g)
        recognized = score >= det.threshold and margin >= det.margin_threshold
        results.append({
            "file": fn,
            "state": best["summary"],
            "label": best["label"],
            "confidence": round(float(score), 4),
            "margin": round(float(margin), 4),
            "recognized": bool(recognized),
        })

    print(json.dumps({"ok": True, "folder": folder, "total": len(results),
                      "results": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
