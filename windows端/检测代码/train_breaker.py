# -*- coding: utf-8 -*-
"""断路器分合位二分类 CNN 训练脚本（含数据增强 + 5 折交叉验证）。

用法：
    python train_breaker.py          训练 + 交叉验证 + 保存模型
    python train_breaker.py --eval   只做交叉验证评估（不保存）
"""
import os
import sys
import glob
import random
import numpy as np
from PIL import Image

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import Dataset, DataLoader
from torchvision import transforms

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# ---------------- 配置 ----------------
DATA_DIR = r"F:\大疆全景实现\拍照\20261112"
CLASSES = ["分位", "合位"]          # 0=分位, 1=合位
IMG_SIZE = 128
BATCH = 16
EPOCHS = 40
LR = 1e-3
FOLDS = 5
SEED = 42
OUT_MODEL = r"F:\大疆全景实现\检测代码\breaker_cnn.pt"

random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


class GaussianNoise:
    def __init__(self, std=0.08):
        self.std = std
    def __call__(self, x):
        return x + torch.randn_like(x) * self.std


# 训练增强：旋转/翻转/亮度对比/缩放/噪声
train_tf = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.RandomAffine(degrees=20, translate=(0.1, 0.1), scale=(0.85, 1.15)),
    transforms.RandomHorizontalFlip(),
    transforms.RandomVerticalFlip(),
    transforms.ColorJitter(brightness=0.3, contrast=0.3),
    transforms.ToTensor(),
    GaussianNoise(0.08),
])
val_tf = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
])


class BreakerCNN(nn.Module):
    def __init__(self):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(64, 128, 3, padding=1), nn.BatchNorm2d(128), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(128, 256, 3, padding=1), nn.BatchNorm2d(256), nn.ReLU(), nn.MaxPool2d(2),
        )
        self.classifier = nn.Sequential(
            nn.Dropout(0.5),
            nn.Linear(256 * 8 * 8, 128), nn.ReLU(), nn.Dropout(0.5),
            nn.Linear(128, 2),
        )
    def forward(self, x):
        x = self.features(x)
        x = x.view(x.size(0), -1)
        return self.classifier(x)


class BreakerDataset(Dataset):
    def __init__(self, items, transform):
        self.items = items
        self.transform = transform
    def __len__(self):
        return len(self.items)
    def __getitem__(self, i):
        path, label = self.items[i]
        img = Image.open(path).convert("RGB")
        return self.transform(img), label


def load_items():
    items = []
    for c, cls in enumerate(CLASSES):
        for f in sorted(glob.glob(os.path.join(DATA_DIR, cls, "*.jpg"))):
            items.append((f, c))
    return items


def train_one_fold(train_items, val_items):
    model = BreakerCNN().to(DEVICE)
    opt = optim.Adam(model.parameters(), lr=LR)
    loss_fn = nn.CrossEntropyLoss()
    train_dl = DataLoader(BreakerDataset(train_items, train_tf), batch_size=BATCH, shuffle=True)
    val_dl = DataLoader(BreakerDataset(val_items, val_tf), batch_size=BATCH)
    best_acc = 0.0
    for ep in range(EPOCHS):
        model.train()
        for x, y in train_dl:
            x, y = x.to(DEVICE), y.to(DEVICE)
            opt.zero_grad()
            loss = loss_fn(model(x), y)
            loss.backward()
            opt.step()
        model.eval()
        ok = total = 0
        with torch.no_grad():
            for x, y in val_dl:
                x, y = x.to(DEVICE), y.to(DEVICE)
                pred = model(x).argmax(1)
                ok += (pred == y).sum().item()
                total += y.size(0)
        acc = 100.0 * ok / total
        best_acc = max(best_acc, acc)
    return best_acc


def main():
    items = load_items()
    n = len(items)
    print("设备:", DEVICE)
    print("总样本:", n, "(", {c: sum(1 for _, l in items if l == c) for c in range(2)}, ")")

    # 分层 5 折
    fen = [it for it in items if it[1] == 0]
    he = [it for it in items if it[1] == 1]
    random.shuffle(fen)
    random.shuffle(he)
    folds = [[] for _ in range(FOLDS)]
    for i, it in enumerate(fen):
        folds[i % FOLDS].append(it)
    for i, it in enumerate(he):
        folds[i % FOLDS].append(it)

    accs = []
    conf = np.zeros((2, 2), dtype=int)
    for k in range(FOLDS):
        val = folds[k]
        train = [it for j in range(FOLDS) if j != k for it in folds[j]]
        acc = train_one_fold(train, val)
        accs.append(acc)
        print("折 %d/%d: 验证准确率 %.1f%%" % (k + 1, FOLDS, acc))

    print("\n=== 5 折交叉验证 ===")
    print("平均准确率 %.1f%% (各折: %s)" % (np.mean(accs), " ".join("%.1f" % a for a in accs)))

    if "--eval" in sys.argv:
        return

    # 最终模型：全量训练（多训练几轮）
    print("\n=== 训练最终模型（全量数据） ===")
    model = BreakerCNN().to(DEVICE)
    opt = optim.Adam(model.parameters(), lr=LR)
    loss_fn = nn.CrossEntropyLoss()
    dl = DataLoader(BreakerDataset(items, train_tf), batch_size=BATCH, shuffle=True)
    for ep in range(EPOCHS * 2):
        model.train()
        for x, y in dl:
            x, y = x.to(DEVICE), y.to(DEVICE)
            opt.zero_grad()
            loss = loss_fn(model(x), y)
            loss.backward()
            opt.step()
    torch.save(model.state_dict(), OUT_MODEL)
    print("模型已保存:", OUT_MODEL)


if __name__ == "__main__":
    main()
