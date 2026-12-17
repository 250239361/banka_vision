# -*- coding: utf-8 -*-
"""从三段视频各提取一个恒定朝向（四元数 yaw 的圆周平均）。"""
import struct
import subprocess
import math
from pathlib import Path

FFMPEG = r"D:\Program Files\Softdeluxe\Free Download Manager\ffmpeg.exe"
TMP = Path(r"F:\大疆全景实现\全景地图\tmp")
VIDEOS = [
    ("002", r"F:\大疆全景实现\视频\CAM_20261030145721_0002_D.OSV"),
    ("003", r"F:\大疆全景实现\视频\CAM_20261030145826_0003_D.OSV"),
    ("004", r"F:\大疆全景实现\视频\CAM_20261030145933_0004_D.OSV"),
]


def read_varint(b, i):
    r = 0; shift = 0
    while True:
        c = b[i]; i += 1
        r |= (c & 0x7F) << shift
        if not (c & 0x80): break
        shift += 7
    return r, i


def skip_field(b, i, wt):
    if wt == 0:
        _, i = read_varint(b, i)
    elif wt == 1:
        i += 8
    elif wt == 2:
        L, i = read_varint(b, i); i += L
    elif wt == 5:
        i += 4
    return i


def parse_quat(sub):
    vals = [0.0, 0.0, 0.0, 0.0]
    i = 0; n = len(sub)
    while i < n:
        tag, i = read_varint(sub, i)
        fn = tag >> 3; wt = tag & 7
        if wt == 5 and 1 <= fn <= 4:
            vals[fn - 1] = struct.unpack('<f', sub[i:i + 4])[0]; i += 4
        else:
            i = skip_field(sub, i, wt)
    return vals


def parse_record(payload):
    i = 0; n = len(payload); quat = None
    while i < n:
        tag, i = read_varint(payload, i)
        fn = tag >> 3; wt = tag & 7
        if wt == 2:
            L, i = read_varint(payload, i)
            sub = payload[i:i + L]; i += L
            if fn == 2:
                j = 0; m = len(sub)
                while j < m:
                    t2, j = read_varint(sub, j)
                    f2 = t2 >> 3; w2 = t2 & 7
                    if w2 == 2:
                        L2, j = read_varint(sub, j)
                        s2 = sub[j:j + L2]; j += L2
                        if f2 == 9:
                            quat = parse_quat(s2)
                    else:
                        j = skip_field(sub, j, w2)
        else:
            i = skip_field(payload, i, wt)
    return quat


def parse_stream(b):
    quats = []
    i = 0; n = len(b)
    while i < n:
        tag, i = read_varint(b, i)
        fn = tag >> 3; wt = tag & 7
        if wt == 2:
            L, i = read_varint(b, i)
            payload = b[i:i + L]; i += L
            if fn == 3:
                q = parse_record(payload)
                if q is not None:
                    quats.append(q)
        else:
            i = skip_field(b, i, wt)
    return quats


def yaw(q):
    w, x, y, z = q[0], q[1], q[2], q[3]
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


for name, vid in VIDEOS:
    binpath = TMP / ("djmd_%s.bin" % name)
    if not binpath.exists():
        subprocess.run([FFMPEG, "-y", "-i", vid, "-map", "0:3", "-c", "copy", "-f", "data", str(binpath)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    b = binpath.read_bytes()
    quats = parse_stream(b)
    if not quats:
        print(name, "无数据"); continue
    # 圆周平均 yaw
    ss = sc = 0
    for q in quats:
        a = yaw(q)
        ss += math.sin(a); sc += math.cos(a)
    avg = math.atan2(ss, sc)
    # 标准差（衡量恒定程度）
    n = len(quats)
    var = sum(min((yaw(q) - avg) % (2*math.pi), (avg - yaw(q)) % (2*math.pi))**2 for q in quats) / n
    std = math.sqrt(var)
    print("%s: 平均yaw=%.2f° (%.4f rad)  样本=%d  标准差=%.2f°" % (name, math.degrees(avg), avg, n, math.degrees(std)))