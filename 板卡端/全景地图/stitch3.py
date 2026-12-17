# -*- coding: utf-8 -*-
"""拼接三段视频的全部位置帧（45帧）到 图片_无缝。"""
import re
import subprocess
from pathlib import Path

FFMPEG = r"D:\Program Files\Softdeluxe\Free Download Manager\ffmpeg.exe"
OUT = Path(r"F:\大疆全景实现\图片_无缝")
TIME_FILE = Path(r"F:\大疆全景实现\位置示意图\位置对应视频时间.txt")


def parse_t(s):
    s = s.replace('：', ':').strip()
    parts = [p for p in s.split(':') if p.strip() != '']
    if len(parts) == 2:
        return int(parts[0]) + int(parts[1]) / 100.0
    return float(s)


def parse_jobs():
    jobs = []
    vid = None
    vid_id = '0000'
    for line in TIME_FILE.read_text(encoding='utf-8').splitlines():
        m = re.search(r'(.+?\.OSV)', line, re.I)
        if m:
            vid = re.sub(r'^.*视频[：:]\s*', '', m.group(1)).strip()
            mm = re.search(r'_(\d{4})_D\.OSV', vid)
            vid_id = mm.group(1) if mm else '0000'
            continue
        m = re.search(r'位置\s*(\d+)\s*(\d*)\s*[——\-\—]*\s*(\d+[:：]\d+)', line)
        if m and vid:
            pos = int(m.group(1) + m.group(2))
            t = parse_t(m.group(3))
            jobs.append((vid, vid_id, pos, t))
    return jobs


def main():
    OUT.mkdir(exist_ok=True)
    jobs = parse_jobs()
    print("共解析到 %d 个位置" % len(jobs))
    done = 0
    for vid, vid_id, pos, t in jobs:
        name = "%s_位置%d.jpg" % (vid_id, pos)
        out = OUT / name
        if out.exists():
            print("[跳过] %s" % name)
            done += 1
            continue
        cmd = [FFMPEG, "-y", "-ss", "%.2f" % t, "-i", vid,
               "-filter_complex",
               "[0:v:0][0:v:1]hstack=2,v360=dfisheye:equirect:ih_fov=195:iv_fov=195",
               "-frames:v", "1", "-q:v", "4", str(out)]
        print("[%d/%d] %s @ %.2fs ..." % (done + 1, len(jobs), name, t))
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and out.exists() and out.stat().st_size > 100000:
            done += 1
        else:
            print("   失败 %s" % name)
    print("完成 %d/%d" % (done, len(jobs)))


if __name__ == "__main__":
    main()