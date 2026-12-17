# -*- coding: utf-8 -*-
"""基础工具：图像读写、缩放、相似度（SSIM / dHash）、特征对齐。

本模块只强依赖 numpy + Pillow。skimage/scipy 为可选增强，缺失时自动降级。
"""
import os
import numpy as np
from PIL import Image

# ---------- 可选依赖 ----------
try:
    from skimage.feature import ORB, match_descriptors
    from skimage.measure import ransac
    from skimage.transform import ProjectiveTransform, warp as _skwarp
    HAVE_SKIMAGE = True
except Exception:
    HAVE_SKIMAGE = False

try:
    import scipy.ndimage as _ndi
    HAVE_SCIPY = True
except Exception:
    HAVE_SCIPY = False


# ---------- 图像读写 ----------
SUPPORTED_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def load_gray(path, max_dim=None):
    """读取为灰度 float32 数组（0~255）。"""
    im = Image.open(path).convert("L")
    if max_dim is not None and max(im.size) > max_dim:
        s = max_dim / max(im.size)
        im = im.resize((int(round(im.width * s)), int(round(im.height * s))), Image.BILINEAR)
    return np.asarray(im, dtype=np.float32)


def load_rgb(path, max_dim=None):
    """读取为 RGB float32 数组 (H, W, 3)。"""
    im = Image.open(path).convert("RGB")
    if max_dim is not None and max(im.size) > max_dim:
        s = max_dim / max(im.size)
        im = im.resize((int(round(im.width * s)), int(round(im.height * s))), Image.BILINEAR)
    return np.asarray(im, dtype=np.float32)


def resize_gray(a, size):
    """size=(H, W)；返回 float32。"""
    return np.asarray(
        Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).resize((size[1], size[0]), Image.BILINEAR),
        dtype=np.float32)


def resize_to_max(a, max_dim):
    h, w = a.shape[:2]
    if max(h, w) <= max_dim:
        return a
    s = max_dim / max(h, w)
    return resize_gray(a, (int(round(h * s)), int(round(w * s))))


def save_image(a, path):
    """保存 float/uint8 灰度或 RGB 数组为图片。"""
    a = np.asarray(a)
    if a.ndim == 2:
        im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), mode="L")
    else:
        im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), mode="RGB")
    im.save(path)


# ---------- 相似度 ----------
def _separable_box_blur(a, k):
    """可分离盒式模糊（均值滤波）。有 scipy 时用 uniform_filter 加速。"""
    a = np.asarray(a, dtype=np.float64)
    if HAVE_SCIPY:
        return _ndi.uniform_filter(a, size=k, mode="reflect")
    kern = np.ones(k, dtype=np.float64) / k
    b = np.apply_along_axis(lambda r: np.convolve(r, kern, mode="same"), 1, a)
    b = np.apply_along_axis(lambda c: np.convolve(c, kern, mode="same"), 0, b)
    return b


def ssim(a, b, L=255.0, K1=0.01, K2=0.03, win=7):
    """结构相似度（灰度图），范围大致 [-1, 1]，1 表示完全一致。"""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if a.shape != b.shape:
        b = resize_gray(b, a.shape).astype(np.float64)
    C1 = (K1 * L) ** 2
    C2 = (K2 * L) ** 2
    ua = _separable_box_blur(a, win)
    ub = _separable_box_blur(b, win)
    ua2 = _separable_box_blur(a * a, win)
    ub2 = _separable_box_blur(b * b, win)
    uab = _separable_box_blur(a * b, win)
    va = ua2 - ua * ua
    vb = ub2 - ub * ub
    vab = uab - ua * ub
    num = (2 * ua * ub + C1) * (2 * vab + C2)
    den = (ua * ua + ub * ub + C1) * (va + vb + C2)
    return float(np.mean(num / np.maximum(den, 1e-12)))


def ncc(a, b):
    """归一化互相关系数（两图同尺寸）。"""
    a = np.asarray(a, dtype=np.float64).ravel()
    b = np.asarray(b, dtype=np.float64).ravel()
    if a.shape != b.shape:
        return -1.0
    a = a - a.mean()
    b = b - b.mean()
    den = (a.std() * b.std())
    if den < 1e-9:
        return 0.0
    return float(np.mean(a * b) / den)


def dhash(a, size=9):
    """差分哈希（difference hash），返回 bool 数组。"""
    g = resize_gray(np.asarray(a, dtype=np.float32), (size, size))
    return g[:, 1:] > g[:, :-1]


def hamming(a, b):
    return int(np.sum(np.asarray(a) != np.asarray(b)))


# ---------- 特征对齐 ----------
def find_homography(src_gray, dst_gray, n_keypoints=600, min_inliers=8):
    """估算 src -> dst 的投影变换（单应）。返回 (H(3x3), inlier数)；失败返回 (None, 0)。"""
    if not HAVE_SKIMAGE:
        return None, 0
    try:
        orb = ORB(n_keypoints=n_keypoints, fast_threshold=0.08)
        orb.detect_and_extract(np.asarray(src_gray, dtype=np.uint8))
        kp1, d1 = orb.keypoints, orb.descriptors
        orb.detect_and_extract(np.asarray(dst_gray, dtype=np.uint8))
        kp2, d2 = orb.keypoints, orb.descriptors
        if d1 is None or d2 is None or len(d1) < 8 or len(d2) < 8:
            return None, 0
        matches = match_descriptors(d1, d2, cross_check=True, max_ratio=0.85)
        if len(matches) < 8:
            return None, 0
        src = kp1[matches[:, 0]]
        dst = kp2[matches[:, 1]]
        model, inliers = ransac((src, dst), ProjectiveTransform,
                                min_samples=6, residual_threshold=3.0, max_trials=1200,
                                random_state=0)
        n_in = int(np.sum(inliers)) if inliers is not None else 0
        if n_in < min_inliers:
            return None, n_in
        return model.params, n_in
    except Exception:
        return None, 0


def warp_gray(a, H, output_shape):
    """按单应 H 对灰度图做投影变换。"""
    if not HAVE_SKIMAGE:
        return None
    out = _skwarp(np.asarray(a, dtype=np.float64), ProjectiveTransform(matrix=H),
                  output_shape=output_shape, order=1, preserve_range=True)
    return out.astype(np.float32)


def best_shift_match(src, ref, max_shift_frac=0.15, step=2):
    """暴力平移搜索，使 src 与 ref 的 NCC 最大。返回 (best_shift(dy,dx), best_ncc)。

    用于特征对齐失败时的退化方案（只处理平移，不处理旋转/缩放）。
    """
    sh, sw = ref.shape
    r = max(1, int(round(sh * max_shift_frac)))
    c = max(1, int(round(sw * max_shift_frac)))
    best = (-1.0, (0, 0))
    for dy in range(-r, r + 1, step):
        for dx in range(-c, c + 1, step):
            # 平移 src，与 ref 求重叠区域 NCC
            y0, y1 = max(0, dy), min(sh, sh + dy)
            x0, x1 = max(0, dx), min(sw, sw + dx)
            ry0, ry1 = y0 - dy, y1 - dy
            rx0, rx1 = x0 - dx, x1 - dx
            if (y1 - y0) < 8 or (x1 - x0) < 8:
                continue
            v = ncc(src[ry0:ry1, rx0:rx1], ref[y0:y1, x0:x1])
            if v > best[0]:
                best = (v, (dy, dx))
    return best[1], best[0]

def ncc_best(a, b):
    """FFT 快速归一化互相关：返回对任意整数平移都最优的归一化相关系数（0~1 量级，可为负）。

    用于“平移不变”的相似度，速度快（O(N log N)），适合逐帧与多模板比较。
    """
    return ncc_score(ncc_prep(a), ncc_prep(b))


def ncc_prep(a):
    """预计算零均值 FFT 与归一化分母，供批量 ncc_score 复用（避免重复 FFT）。"""
    a = np.asarray(a, dtype=np.float64)
    if a.ndim == 3:
        a = a.mean(axis=2)
    a = a - a.mean()
    return np.fft.fft2(a), float(a.std()), a.size


def ncc_score(prep_a, prep_b):
    """由两个 ncc_prep 结果计算最优平移 NCC。"""
    fft_a, std_a, n = prep_a
    fft_b, std_b, _ = prep_b
    den = std_a * std_b * n
    if den < 1e-9:
        return 0.0
    cc = np.fft.ifft2(fft_a * np.conj(fft_b)).real
    return float(cc.max() / den)