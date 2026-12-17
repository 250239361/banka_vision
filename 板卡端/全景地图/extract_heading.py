# -*- coding: utf-8 -*-
"""从 DJI OSV 的 djmd 元数据流提取每帧四元数姿态，计算 yaw，输出各位置 heading。"""
import struct
import subprocess
import json
import math
from pathlib import Path

FFMPEG = r"D:\Program Files\Softdeluxe\Free Download Manager\ffmpeg.exe"
OSV = r"F:\大疆全景实现\视频\CAM_20261030072530_0001_D.OSV"
TMP = Path(r"F:\大疆全景实现\全景地图\tmp")
DJMD = TMP / "djmd_full.bin"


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


def parse_ts(sub):
    i = 0; n = len(sub); ts = None
    while i < n:
        tag, i = read_varint(sub, i)
        fn = tag >> 3; wt = tag & 7
        if wt == 0:
            v, i = read_varint(sub, i)
            if fn == 2: ts = v
        else:
            i = skip_field(sub, i, wt)
    return ts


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
    i = 0; n = len(payload); ts = None; quat = None
    while i < n:
        tag, i = read_varint(payload, i)
        fn = tag >> 3; wt = tag & 7
        if wt == 2:
            L, i = read_varint(payload, i)
            sub = payload[i:i + L]; i += L
            if fn == 1:
                ts = parse_ts(sub)
            elif fn == 2:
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
    return ts, quat


def parse_stream(b):
    results = []
    i = 0; n = len(b)
    while i < n:
        tag, i = read_varint(b, i)
        fn = tag >> 3; wt = tag & 7
        if wt == 2:
            L, i = read_varint(b, i)
            payload = b[i:i + L]; i += L
            if fn == 3:
                ts, quat = parse_record(payload)
                if ts is not None and quat is not None:
                    results.append((ts, quat[0], quat[1], quat[2], quat[3]))
        else:
            i = skip_field(b, i, wt)
    return results


def yaw_from_quat(w, x, y, z):
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def main():
    if not DJMD.exists():
        print("提取完整 djmd 元数据流 ...")
        subprocess.run([FFMPEG, "-y", "-i", OSV, "-map", "0:3", "-c", "copy",
                        "-f", "data", str(DJMD)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    print("djmd 流大小:", DJMD.stat().st_size, "字节")
    b = DJMD.read_bytes()
    recs = parse_stream(b)
    print("解析到 %d 条姿态记录" % len(recs))
    if not recs:
        return
    t0 = recs[0][0]
    print("首条时间戳:", t0, "末条时间戳:", recs[-1][0], "跨度(秒): %.2f" % ((recs[-1][0] - t0) / 1e6))

    times = {1: 4.20, 2: 11.00, 3: 16.11, 4: 22.05, 5: 28.16, 6: 36.23, 7: 42.12,
             8: 52.08, 9: 62.20, 10: 72.20, 11: 77.22, 12: 80.03, 13: 83.10,
             14: 93.00, 15: 95.27, 16: 108.22, 17: 111.18}
    headings = {}
    print("\n位置 -> yaw(度):")
    for pos, t in sorted(times.items()):
        target = t0 + int(t * 1e6)
        lo, hi = 0, len(recs) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if recs[mid][0] < target:
                lo = mid + 1
            else:
                hi = mid
        idx = min(lo, len(recs) - 1)
        if idx > 0 and abs(recs[idx - 1][0] - target) < abs(recs[idx][0] - target):
            idx = idx - 1
        w, x, y, z = recs[idx][1], recs[idx][2], recs[idx][3], recs[idx][4]
        yaw = yaw_from_quat(w, x, y, z)
        headings[str(pos)] = yaw
        print("  位置%2d (t=%.2fs) 实际ts=%.3fs yaw=%.3f° (%.4f rad)" %
              (pos, t, (recs[idx][0] - t0) / 1e6, math.degrees(yaw), yaw))

    out = Path(r"F:\大疆全景实现\全景地图\headings.json")
    out.write_text(json.dumps(headings, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n已保存到:", out)


if __name__ == "__main__":
    main()