# -*- coding: utf-8 -*-
"""视频/帧读取。优先 opencv，其次 ffmpeg 子进程，支持图片文件夹作为帧源。"""
import os
import glob
import shutil
import subprocess
import tempfile

import numpy as np

import core

try:
    import cv2  # noqa
    HAVE_CV2 = True
except Exception:
    HAVE_CV2 = False

VIDEO_EXTS = (".mp4", ".avi", ".mov", ".mkv", ".flv", ".wmv", ".ts")


def find_ffmpeg():
    """在 PATH 及常见位置查找 ffmpeg。"""
    for p in os.environ.get("PATH", "").split(os.pathsep):
        for name in ("ffmpeg.exe", "ffmpeg"):
            fp = os.path.join(p, name)
            if os.path.isfile(fp):
                return fp
    for extra in (r"C:\ffmpeg\bin\ffmpeg.exe",
                  r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"):
        if os.path.isfile(extra):
            return extra
    return "ffmpeg"


def list_videos(video_dir):
    out = []
    for fn in sorted(os.listdir(video_dir)):
        if fn.lower().endswith(VIDEO_EXTS):
            out.append(os.path.join(video_dir, fn))
    return out


def iter_video_frames(video_path, interval=0.5, max_dim=640, ffmpeg_path=None, tmp_dir=None):
    """逐帧生成 (t_sec, frame_index, gray_float32)。采样间隔由 interval 控制。"""
    if HAVE_CV2:
        try:
            yield from _cv2_iter(video_path, interval, max_dim)
            return
        except Exception:
            pass
    yield from _ffmpeg_iter(video_path, interval, max_dim, ffmpeg_path or find_ffmpeg(), tmp_dir)


def _cv2_iter(video_path, interval, max_dim):
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError("无法打开视频: %s" % video_path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or np.isnan(fps):
        fps = 25.0
    step = max(1, int(round(fps * interval)))
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % step == 0:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if max_dim and max(gray.shape) > max_dim:
                s = max_dim / max(gray.shape)
                gray = cv2.resize(gray, (int(round(gray.shape[1] * s)),
                                         int(round(gray.shape[0] * s))),
                                  interpolation=cv2.INTER_AREA)
            yield (idx / fps, idx, gray.astype(np.float32))
        idx += 1
    cap.release()


def _ffmpeg_iter(video_path, interval, max_dim, ffmpeg, tmp_dir=None):
    # 临时目录尽量放在视频同目录（或指定目录），避免沙箱对系统临时目录的写入限制
    base = tmp_dir or os.path.dirname(os.path.abspath(video_path))
    tmp = tempfile.mkdtemp(prefix=".dsh_frames_", dir=base)
    try:
        outpat = os.path.join(tmp, "frame_%05d.jpg")
        fps = 1.0 / max(interval, 0.05)
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error",
               "-i", video_path,
               "-vf", "fps=%.4f,scale='min(%d,iw)':-2" % (fps, max_dim),
               "-q:v", "3", outpat]
        subprocess.run(cmd, check=True)
        files = sorted(glob.glob(os.path.join(tmp, "frame_*.jpg")))
        for i, f in enumerate(files):
            g = core.load_gray(f, max_dim=max_dim)
            yield (i * interval, i, g)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def iter_image_folder(folder, max_dim=640):
    """把图片文件夹当作帧序列（按文件名排序）。生成 (index, gray)。"""
    files = sorted(fn for fn in os.listdir(folder)
                   if fn.lower().endswith(core.SUPPORTED_EXT))
    for i, fn in enumerate(files):
        g = core.load_gray(os.path.join(folder, fn), max_dim=max_dim)
        yield (i, g)