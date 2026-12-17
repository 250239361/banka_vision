# -*- coding: utf-8 -*-
"""独立帧提取工具：把视频抽帧为图片（供调试/人工复核）。"""
import os
import sys
import subprocess
import glob
import shutil
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import video as vid


def main():
    if len(sys.argv) < 2:
        print("用法：python extract_frames.py <视频或目录> [输出目录] [fps]")
        print("例：  python extract_frames.py ..\\待检测视频 frames 2")
        return
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "frames"
    fps = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
    os.makedirs(out, exist_ok=True)

    if os.path.isdir(src):
        vids = vid.list_videos(src)
    else:
        vids = [src]

    ffmpeg = os.environ.get("FFMPEG_PATH") or vid.find_ffmpeg()
    for vp in vids:
        base = os.path.splitext(os.path.basename(vp))[0]
        tmp = tempfile.mkdtemp(prefix="extract_")
        try:
            pat = os.path.join(tmp, base + "_%05d.jpg")
            cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", vp,
                   "-vf", "fps=%.4f" % fps, "-q:v", "3", pat]
            subprocess.run(cmd, check=True)
            files = sorted(glob.glob(os.path.join(tmp, "*.jpg")))
            for f in files:
                shutil.move(f, os.path.join(out, os.path.basename(f)))
            print("已提取 %s -> %d 帧" % (os.path.basename(vp), len(files)))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()