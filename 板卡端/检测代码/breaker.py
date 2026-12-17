# -*- coding: utf-8 -*-
"""户外断路器分合闸指示装置检测：读“分/合”。

原理（由用户标注确定）：
  - 装置上有“分”(上)、“合”(下) 两个汉字，指针是一根金属箭头；
  - 箭头朝上 = 合位，箭头朝下 = 分位（摄像头平移不影响上下方向）。

实现：
  1) 从初始装置框（绿框）开始，用装置参考图在上一位置附近逐帧跟踪装置；
  2) 在装置框内用“箭头模板”找金属箭头，取箭头中心的纵向位置；
  3) 箭头在上半部(<0.5)=合位，下半部(>=0.5)=分位。
"""
import numpy as np
import core

try:
    from skimage.feature import match_template
    HAVE_SKIMAGE = True
except Exception:
    HAVE_SKIMAGE = False


class BreakerDetector:
    def __init__(self, fen_path, he_path, ptr_path, scales=(0.8, 1.0, 1.2, 1.5)):
        self.fen = core.load_gray(fen_path)   # 分位装置参考
        self.he = core.load_gray(he_path)     # 合位装置参考
        self.ptr = core.load_gray(ptr_path)   # 金属箭头模板（合位=朝上）
        self.ptr_down = self.ptr[::-1, :]     # 分位箭头（朝下，上下翻转）
        self.scales = scales

    def _best(self, region, ref, scales):
        best = (-1.0, None)
        rh, rw = region.shape
        for s in scales:
            th = int(round(ref.shape[0] * s)); tw = int(round(ref.shape[1] * s))
            if th < 15 or tw < 15 or th > rh or tw > rw:
                continue
            tpl = core.resize_gray(ref, (th, tw))
            c = match_template(region, tpl, pad_input=True)
            y, x = np.unravel_index(np.argmax(c), c.shape)
            sc = float(c.max())
            if sc > best[0]:
                best = (sc, (y - th // 2, x - tw // 2, th, tw))
        return best

    def track(self, frames, init_box, search=70):
        """跟踪装置，返回每帧 [(t, box, arrow_pos)]。"""
        res = []
        box = list(init_box)  # [y0,x0,y1,x1]
        for t, idx, g in frames:
            fh, fw = g.shape
            y0, x0, y1, x1 = box
            ys = max(0, y0 - search); xs = max(0, x0 - search)
            ye = min(fh, y1 + search); xe = min(fw, x1 + search)
            region = g[ys:ye, xs:xe]
            if region.shape[0] < 20 or region.shape[1] < 20:
                res.append((t, None, None)); continue
            # 用两个装置参考各找一次，取分高的作为跟踪框
            b1 = self._best(region, self.fen, self.scales)
            b2 = self._best(region, self.he, self.scales)
            sc, (dy, dx, th, tw) = b1 if b1[0] >= b2[0] else b2
            if sc < 0:
                res.append((t, None, None)); continue
            box = [ys + dy, xs + dx, ys + dy + th, xs + dx + tw]
            # 在装置框内找箭头
            dev = g[box[0]:box[2], box[1]:box[3]]
            apos = self._arrow_pos(dev)
            res.append((t, box, apos))
        return res

    def _arrow_pos(self, dev):
        """返回箭头中心纵向位置比例(0=顶,1=底)。"""
        if dev.size == 0:
            return None
        best = (-1.0, 0.5)
        dh, dw = dev.shape
        for s in (0.4, 0.6, 0.8, 1.0):
            th = int(round(self.ptr.shape[0] * s)); tw = int(round(self.ptr.shape[1] * s))
            if th < 8 or tw < 8 or th > dh or tw > dw:
                continue
            for nm, t0 in (("up", self.ptr), ("down", self.ptr_down)):
                tpl = core.resize_gray(t0, (th, tw))
                c = match_template(dev, tpl, pad_input=True)
                y, x = np.unravel_index(np.argmax(c), c.shape)
                sc = float(c.max())
                if sc > best[0]:
                    best = (sc, (y - th // 2 + th / 2) / dh)
        return best[1]

    def summarize(self, tracked):
        pos = [p for _, _, p in tracked if p is not None]
        if not pos:
            return {"帧数": 0, "判定": "未知", "平均箭头位置": None}
        up = sum(1 for p in pos if p < 0.5)
        down = len(pos) - up
        return {
            "帧数": len(pos),
            "箭头朝上帧": up, "箭头朝下帧": down,
            "判定": "合位" if up > down else ("分位" if down > up else "未知"),
            "平均箭头位置": round(float(np.mean(pos)), 4),
        }