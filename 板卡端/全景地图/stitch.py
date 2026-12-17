# -*- coding: utf-8 -*-
"""
从 DJI 360 视频（OSV 双鱼眼）按时间点提取并拼接成无缝 360 全景图。
时间点来自：F:\大疆全景实现\位置示意图\位置对应视频时间.txt
用法：python stitch.py [位置号...]
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"F:\大疆全景实现")
FFMPEG = r"D:\Program Files\Softdeluxe\Free Download Manager\ffmpeg.exe"
OSV = ROOT / "视频" / "CAM_20261030072530_0001_D.OSV"
TIME_FILE = ROOT / "位置示意图" / "位置对应视频时间.txt"
OUT_DIR = ROOT / "图片_无缝"


def parse_t(s):
    s = s.replace("：", ":").strip()
    parts = [p for p in s.split(":") if p.strip() != ""]
    if len(parts) == 3:
        return int(parts[0]) * 60 + int(parts[1]) + int(parts[2]) / 100.0
    if len(parts) == 2:
        return int(parts[0]) + int(parts[1]) / 100.0
    return float(s)


def parse_file():
    jobs = []
    for ln in TIME_FILE.read_text(encoding="utf-8").splitlines():
        m = re.search(r"位置\s*(\d+)\s*.*?(\d+(?:[:：]\d+){1,2})", ln)
        if m:
            jobs.append((int(m.group(1)), parse_t(m.group(2))))
    return jobs


def main():
    only = None
    if len(sys.argv) > 1:
        only = [int(x) for x in sys.argv[1:]]

    OUT_DIR.mkdir(exist_ok=True)
    jobs = parse_file()
    print("共解析到 %d 个位置" % len(jobs))
    if only:
        jobs = [j for j in jobs if j[0] in only]

    for pos, t in jobs:
        out = OUT_DIR / ("位置%d.jpg" % pos)
        if out.exists():
            print("[跳过] 位置%d 已存在" % pos)
            continue
        cmd = [FFMPEG, "-y", "-ss", "%.2f" % t, "-i", str(OSV),
               "-filter_complex",
               "[0:v:0][0:v:1]hstack=2,v360=dfisheye:equirect:ih_fov=195:iv_fov=195",
               "-frames:v", "1", "-q:v", "4", str(out)]
        print("[提取] 位置%d @ %.2fs ..." % (pos, t))
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and out.exists() and out.stat().st_size > 100000:
            print("   完成 -> %s (%d KB)" % (out.name, out.stat().st_size // 1024))
        else:
            print("   失败 位置%d" % pos)
    print("全部完成")


if __name__ == "__main__":
    main()