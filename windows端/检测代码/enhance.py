# -*- coding: utf-8 -*-
"""输入图像清晰度增强（检测前预处理）。

对检测前的输入帧做增强，改善模糊、低对比度、噪声，提升指示灯等细节的可辨识度。
只强依赖 numpy + Pillow；scipy / scikit-image 可选（缺失时自动降级）。

流程（按 config["图像增强"] 开关）：
  去噪 -> 对比度增强(CLAHE / 全局直方图均衡 / 伽马) -> 锐化(反锐化掩模)
"""
import numpy as np
from PIL import Image, ImageFilter

try:
    import scipy.ndimage as _ndi
    HAVE_SCIPY = True
except Exception:
    HAVE_SCIPY = False

try:
    from skimage.exposure import equalize_adapthist
    from skimage.restoration import denoise_bilateral
    HAVE_SKIMAGE = True
except Exception:
    HAVE_SKIMAGE = False


def _gaussian_blur(a, sigma):
    if sigma <= 0:
        return a.astype(np.float32)
    if HAVE_SCIPY:
        return _ndi.gaussian_filter(a, sigma).astype(np.float32)
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(radius=sigma)), dtype=np.float32)


def denoise(a, method="gaussian", strength=1.0):
    """去噪。method: gaussian / median / bilateral。"""
    a = a.astype(np.float32)
    if method == "median":
        im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        return np.asarray(im.filter(ImageFilter.MedianFilter(size=3)), dtype=np.float32)
    if method == "bilateral" and HAVE_SKIMAGE:
        v = denoise_bilateral(np.clip(a / 255.0, 0, 1), sigma_color=0.05,
                              sigma_spatial=max(strength, 0.5), channel_axis=None)
        return (v * 255.0).astype(np.float32)
    return _gaussian_blur(a, strength)


def global_equalize(a):
    v = np.clip(a, 0, 255).astype(np.uint8)
    hist = np.bincount(v.ravel(), minlength=256).astype(np.float64)
    cdf = hist.cumsum()
    cdf = (cdf - cdf.min()) / (cdf.max() - cdf.min() + 1e-9)
    lut = (cdf * 255.0).astype(np.uint8)
    return lut[v].astype(np.float32)


def contrast_clahe(a, clip_limit=0.03):
    if HAVE_SKIMAGE:
        v = equalize_adapthist(np.clip(a / 255.0, 0, 1), clip_limit=clip_limit)
        return (v * 255.0).astype(np.float32)
    return global_equalize(a)


def gamma_correct(a, gamma=1.0):
    if abs(float(gamma) - 1.0) < 1e-6:
        return a.astype(np.float32)
    v = np.clip(a / 255.0, 0, 1)
    return (np.power(v, float(gamma)) * 255.0).astype(np.float32)


def sharpen(a, amount=0.8, radius=1.5):
    """反锐化掩模锐化。amount=0 不锐化，越大越锐。"""
    if amount <= 0:
        return a.astype(np.float32)
    blur = _gaussian_blur(a, radius)
    return np.clip(a + amount * (a - blur), 0, 255).astype(np.float32)


def enhance_gray(gray, cfg):
    """按配置增强灰度图；cfg 为空或 enabled=False 时原样返回。"""
    if not cfg or not cfg.get("enabled", False):
        return gray
    a = np.asarray(gray, dtype=np.float32)

    dn = cfg.get("去噪", {})
    if dn.get("enabled", True):
        a = denoise(a, method=dn.get("method", "gaussian"),
                    strength=float(dn.get("strength", 0.8)))

    ct = cfg.get("对比度增强", {})
    if ct.get("enabled", True):
        method = ct.get("method", "clahe")
        if method == "gamma":
            a = gamma_correct(a, float(ct.get("gamma", 1.0)))
        else:
            a = contrast_clahe(a, clip_limit=float(ct.get("clip_limit", 0.03)))

    sh = cfg.get("锐化", {})
    if sh.get("enabled", True):
        a = sharpen(a, amount=float(sh.get("amount", 0.8)),
                    radius=float(sh.get("radius", 1.5)))
    return a


def side_by_side(orig, enh, gap=4):
    """水平拼接 [原图 | 增强后]，用于预览对比。输入为灰度 float/uint8。"""
    o = np.clip(orig, 0, 255).astype(np.uint8)
    e = np.clip(enh, 0, 255).astype(np.uint8)
    h = o.shape[0]
    g = np.full((h, gap), 255, dtype=np.uint8)
    return np.concatenate([o, g, e], axis=1)