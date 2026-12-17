# -*- coding: utf-8 -*-
"""迁移学习：预训练 ResNet-18 微调，做断路器分合位二分类。"""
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
from torchvision.models import resnet18, ResNet18_Weights

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DATA_DIR = r"F:\大疆全景实现\拍照\20261112"
CLASSES = ["分位", "合位"]
IMG_SIZE = 224
BATCH = 16
EPOCHS = 25
LR = 3e-4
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


train_tf = transforms.Compose([
    transforms.RandomResizedCrop(IMG_SIZE, scale=(0.8, 1.0)),
    transforms.RandomHorizontalFlip(),
    transforms.RandomVerticalFlip(),
    transforms.RandomRotation(20),
    transforms.ColorJitter(brightness=0.3, contrast=0.3),
    transforms.ToTensor(),
    GaussianNoise(0.08),
])
val_tf = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
])


class BreakerDataset(Dataset):
    def __init__(self, items, transform):
        self.items = items
        self.transform = transform
    def __len__(self):
        return len(self.items)
    def __getitem__(self, i):
        path, label = self.items[i]
        return self.transform(Image.open(path).convert("RGB")), label


def load_items():
    items = []
    for c, cls in enumerate(CLASSES):
        for f in sorted(glob.glob(os.path.join(DATA_DIR, cls, "*.jpg"))):
            items.append((f, c))
    return items


def build_model():
    m = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1)
    m.fc = nn.Linear(512, 2)
    return m.to(DEVICE)


def train_one_fold(train_items, val_items):
    model = build_model()
    opt = optim.Adam(model.parameters(), lr=LR, weight_decay=1e-4)
    loss_fn = nn.CrossEntropyLoss()
    train_dl = DataLoader(BreakerDataset(train_items, train_tf), batch_size=BATCH, shuffle=True)
    val_dl = DataLoader(BreakerDataset(val_items, val_tf), batch_size=BATCH)
    best = 0.0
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
                ok += (model(x).argmax(1) == y).sum().item()
                total += y.size(0)
        best = max(best, 100.0 * ok / total)
    return best


def main():
    items = load_items()
    print("设备:", DEVICE, "样本:", len(items))

    fen = [it for it in items if it[1] == 0]
    he = [it for it in items if it[1] == 1]
    random.shuffle(fen); random.shuffle(he)
    folds = [[] for _ in range(FOLDS)]
    for i, it in enumerate(fen):
        folds[i % FOLDS].append(it)
    for i, it in enumerate(he):
        folds[i % FOLDS].append(it)

    accs = []
    for k in range(FOLDS):
        val = folds[k]
        train = [it for j in range(FOLDS) if j != k for it in folds[j]]
        a = train_one_fold(train, val)
        accs.append(a)
        print("折 %d/%d: %.1f%%" % (k + 1, FOLDS, a))
    print("\n=== 5 折交叉验证（迁移学习） ===")
    print("平均准确率 %.1f%% (各折: %s)" % (np.mean(accs), " ".join("%.1f" % a for a in accs)))

    if "--eval" in sys.argv:
        return

    print("\n=== 训练最终模型（全量） ===")
    model = build_model()
    opt = optim.Adam(model.parameters(), lr=LR, weight_decay=1e-4)
    loss_fn = nn.CrossEntropyLoss()
    dl = DataLoader(BreakerDataset(items, train_tf), batch_size=BATCH, shuffle=True)
    for ep in range(EPOCHS):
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
