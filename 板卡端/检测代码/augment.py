# -*- coding: utf-8 -*-
"""数据扩充（模板增强）。

新视频中面板可能出现的位置/角度/距离/光照不同，为了提升模板匹配的鲁棒性，
对每张状态模板自动生成多组变体：

  几何变换（模拟摄像机位不同）：缩放（距离）、旋转（倾角）；
  光度变换（模拟光照/清晰度不同）：亮度、对比度、高斯模糊、高斯噪声。

所有变换可复现（噪声用固定随机种子）。生成的变体与原模板共享同一状态标签。
"""
import numpy as np
from PIL import Image, ImageFilter

import core


def _to_img(a):
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), mode="L")


def _fit(im, size):
    """把 PIL 图中心裁剪/填充到 size=(W, H)。"""
    w, h = size
    W, H = im.size
    left = (W - w) // 2
    top = (H - h) // 2
    if W >= w and H >= h:
        return im.crop((left, top, left + w, top + h))
    canvas = Image.new("L", size, 0)
    canvas.paste(im, (-left, -top))
    return canvas


def geometric(a, scale=1.0, rot=0.0):
    """保持输出尺寸不变，对内容做 缩放 + 旋转。a: 灰度 float (H, W)。"""
    h, w = a.shape
    im = _to_img(a)
    if rot != 0.0:
        im = im.rotate(rot, resample=Image.BILINEAR, expand=False)
    if scale != 1.0:
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        im = im.resize((nw, nh), Image.BILINEAR)
        im = _fit(im, (w, h))
    return np.asarray(im, dtype=np.float32)


def shift(a, dx=0.0, dy=0.0):
    """平移（超出部分填 0）。"""
    im = _to_img(a)
    im = im.transform(im.size, Image.AFFINE, (1, 0, dx, 0, 1, dy),
                      resample=Image.BILINEAR, fillcolor=0)
    return np.asarray(im, dtype=np.float32)


def brightness(a, factor=1.0):
    return np.clip(a * factor, 0, 255).astype(np.float32)


def contrast(a, factor=1.0, mid=127.5):
    return np.clip((a - mid) * factor + mid, 0, 255).astype(np.float32)


def gaussian_noise(a, sigma=6.0, seed=0):
    rng = np.random.default_rng(seed)
    return np.clip(a + rng.normal(0.0, sigma, a.shape), 0, 255).astype(np.float32)


def blur(a, radius=1.2):
    im = _to_img(a).filter(ImageFilter.GaussianBlur(radius=radius))
    return np.asarray(im, dtype=np.float32)


def augment_template(gray, cfg):
    """对单张模板生成变体列表 [(desc, variant_gray)]。第一项恒为“原图”。"""
    out = [("原图", gray.astype(np.float32))]
    for s in cfg.get("缩放比例", [0.8, 0.9, 1.1, 1.25]):
        out.append(("缩放%.2f" % s, geometric(gray, scale=s)))
    for r in cfg.get("旋转角度", [-4, -2, 2, 4]):
        out.append(("旋转%+d°" % r, geometric(gray, rot=r)))
    for b in cfg.get("亮度", [0.75, 1.25]):
        out.append(("亮度%.2f" % b, brightness(gray, b)))
    for c in cfg.get("对比度", [0.85, 1.2]):
        out.append(("对比度%.2f" % c, contrast(gray, c)))
    if cfg.get("加模糊", True):
        out.append(("模糊", blur(gray, cfg.get("模糊半径", 1.2))))
    if cfg.get("加噪声", True):
        out.append(("噪声", gaussian_noise(gray, cfg.get("噪声强度", 6.0))))
    return out


def build_variants(base_templates, aug_cfg, match_dim=256):
    """由基础模板构建变体列表。

    返回 list[dict]，每项含 parent_file / label / summary / gray(match_dim) / desc。
    未开启扩充时，每个模板只保留一个“原图”变体。
    """
    variants = []
    enabled = aug_cfg.get("enabled", False)
    for t in base_templates:
        gray = core.resize_to_max(t["gray_work"], match_dim)
        if not enabled:
            variants.append({
                "parent_file": t["file"],
                "label": t["label"],
                "summary": t["summary"],
                "gray": gray,
                "desc": "原图",
            })
            continue
        for desc, vg in augment_template(gray, aug_cfg):
            variants.append({
                "parent_file": t["file"],
                "label": t["label"],
                "summary": t["summary"],
                "gray": vg,
                "desc": desc,
            })
    return variants