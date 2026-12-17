# -*- coding: utf-8 -*-
"""解析 djmd 元数据，提取每个位置的 GPS 坐标和朝向，生成归一化俯视布局。"""
import struct
import json
import math
from pathlib import Path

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


def parse_gps(sub):
    """GPS 消息：f1=纬度, f2=经度"""
    i = 0; n = len(sub); lat = None; lon = None
    while i < n:
        tag, i = read_varint(sub, i)
        fn = tag >> 3; wt = tag & 7
        if wt == 5:
            v = struct.unpack('<f', sub[i:i + 4])[0]; i += 4
            if fn == 1: lat = v
            elif fn == 2: lon = v
        else:
            i = skip_field(sub, i, wt)
    return lat, lon


def parse_record(payload):
    i = 0; n = len(payload); ts = None; quat = None; lat = None; lon = None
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
                        elif f2 == 15:
                            la, lo = parse_gps(s2)
                            if la: lat = la
                            if lo: lon = lo
                    else:
                        j = skip_field(sub, j, w2)
        else:
            i = skip_field(payload, i, wt)
    return ts, quat, lat, lon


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
                ts, quat, lat, lon = parse_record(payload)
                if ts is not None and quat is not None:
                    results.append((ts, quat[0], quat[1], quat[2], quat[3], lat, lon))
        else:
            i = skip_field(b, i, wt)
    return results


def yaw_from_quat(w, x, y, z):
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def main():
    b = DJMD.read_bytes()
    recs = parse_stream(b)
    print("解析到 %d 条记录" % len(recs))
    # 有 GPS 的记录
    gps_recs = [r for r in recs if r[5] is not None and r[6] is not None]
    print("有 GPS 的记录 %d 条" % len(gps_recs))
    if gps_recs:
        print("GPS 范围: lat %.6f~%.6f  lon %.6f~%.6f" % (
            min(r[5] for r in gps_recs), max(r[5] for r in gps_recs),
            min(r[6] for r in gps_recs), max(r[6] for r in gps_recs)))

    t0 = recs[0][0]
    times = {1: 4.20, 2: 11.00, 3: 16.11, 4: 22.05, 5: 28.16, 6: 36.23, 7: 42.12,
             8: 52.08, 9: 62.20, 10: 72.20, 11: 77.22, 12: 80.03, 13: 83.10,
             14: 93.00, 15: 95.27, 16: 108.22, 17: 111.18}

    def nearest(recs, target, need_gps=False):
        pool = [r for r in recs if (not need_gps) or (r[5] is not None)]
        if not pool:
            pool = recs
        lo, hi = 0, len(pool) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if pool[mid][0] < target:
                lo = mid + 1
            else:
                hi = mid
        idx = min(lo, len(pool) - 1)
        if idx > 0 and abs(pool[idx - 1][0] - target) < abs(pool[idx][0] - target):
            idx -= 1
        return pool[idx]

    out = {}
    gps_pts = []
    for pos, t in sorted(times.items()):
        target = t0 + int(t * 1e6)
        r = nearest(recs, target)
        rg = nearest(gps_recs, target, need_gps=True)
        yaw = yaw_from_quat(r[1], r[2], r[3], r[4])
        out[pos] = {"yaw": yaw, "lat": rg[5], "lon": rg[6]}
        gps_pts.append((pos, rg[5], rg[6], yaw))
        print("位置%2d: lat=%.6f lon=%.6f yaw=%.2f°" % (pos, rg[5], rg[6], math.degrees(yaw)))

    # 计算局部平面坐标（米）
    lat0 = gps_pts[0][1]; lon0 = gps_pts[0][2]
    kx = 111320 * math.cos(math.radians(lat0))
    ky = 110540
    pts = []
    for pos, lat, lon, yaw in gps_pts:
        east = (lon - lon0) * kx
        north = (lat - lat0) * ky
        pts.append((pos, east, north, yaw))
    # 归一化到 [0,1]，y 向下（南）
    east_min = min(p[1] for p in pts); east_max = max(p[1] for p in pts)
    north_min = min(p[2] for p in pts); north_max = max(p[2] for p in pts)
    er = east_max - east_min or 1.0
    nr = north_max - north_min or 1.0
    pad = 0.08
    layout = {}
    for pos, east, north, yaw in pts:
        ex = pad + (1 - 2 * pad) * (east - east_min) / er
        ny = pad + (1 - 2 * pad) * (north - north_min) / nr
        layout[pos] = {"x": round(ex, 6), "y": round(1 - ny, 6)}  # y 向下=南
    # 输出
    result = {"headings": {str(p[0]): p[3] for p in pts},
              "layout": {str(pos): layout[pos] for pos in layout}}
    outpath = Path(r"F:\大疆全景实现\全景地图\gps_layout.json")
    outpath.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n已保存:", outpath)


if __name__ == "__main__":
    main()