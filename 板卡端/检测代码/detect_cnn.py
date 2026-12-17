# -*- coding: utf-8 -*-
"""断路器分合位 CNN 推理：用迁移学习模型（ResNet-18）检测文件夹/单张图片。

用法：python detect_cnn.py <文件夹或单图路径>
输出 JSON：{"ok":true, "total":N, "results":[{"file":"a.jpg","state":"合位","合位匹配":0.9,"分位匹配":0.1}]}
"""
import os
import sys
import glob
import json

import torch
import torch.nn as nn
from torchvision import transforms
from torchvision.models import resnet18
from PIL import Image

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "breaker_cnn.pt")
IMG_SIZE = 224
CLASSES = ["分位", "合位"]

_tf = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
])


def build_model():
    m = resnet18(weights=None)
    m.fc = nn.Linear(512, 2)
    m.load_state_dict(torch.load(MODEL_PATH, map_location="cpu"))
    m.eval()
    return m


def main():
    folder = sys.argv[1] if len(sys.argv) >= 2 else ""
    single_file = None
    if os.path.isfile(folder):
        single_file = os.path.basename(folder)
        folder = os.path.dirname(folder) or "."
    elif not os.path.isdir(folder):
        print(json.dumps({"ok": False, "error": "路径不存在: %s" % folder}, ensure_ascii=False))
        return

    if not os.path.exists(MODEL_PATH):
        print(json.dumps({"ok": False, "error": "模型不存在，请先训练: %s" % MODEL_PATH}, ensure_ascii=False))
        return

    model = build_model()

    exts = {".jpg", ".jpeg", ".png", ".bmp"}
    if single_file:
        files = [single_file] if os.path.splitext(single_file)[1].lower() in exts else []
    else:
        files = sorted(f for f in os.listdir(folder)
                       if os.path.splitext(f)[1].lower() in exts)

    results = []
    for f in files:
        fp = os.path.join(folder, f)
        try:
            img = Image.open(fp).convert("RGB")
        except Exception as e:
            results.append({"file": f, "state": "未知", "error": str(e)})
            continue
        x = _tf(img).unsqueeze(0)
        with torch.no_grad():
            probs = torch.softmax(model(x), dim=1)[0]
        fen_p, he_p = float(probs[0]), float(probs[1])
        state = CLASSES[0] if fen_p > he_p else CLASSES[1]
        results.append({
            "file": f,
            "state": state,
            "合位匹配": round(he_p, 4),
            "分位匹配": round(fen_p, 4),
        })

    print(json.dumps({
        "ok": True,
        "folder": folder,
        "total": len(results),
        "results": results,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
