# -*- coding: utf-8 -*-
"""模板库构建：加载“标准面板”与“状态位置视图”，生成可用于匹配的模板集合。"""
import os
import numpy as np

import core
import state_parser as sp


def is_full_panel(label: dict) -> bool:
    """粗略判断是否为整柜面板图（而非断路器局部特写）。

    整柜面板图通常包含“开关柜状态/温度/湿度/各指示灯”等描述；
    局部特写（如“断路器分位.jpg”“断路器合位.jpg”）只有断路器一项。
    """
    return bool(label.get("开关柜状态") or label.get("温度") is not None
                or label.get("湿度") is not None or label.get("高压带电显示"))


def build_templates(sta_dir, std_dir, work_dim=384, small_dim=192):
    """加载模板。

    返回 dict:
      templates: list[dict]  每个含 file/path/label/summary/gray_work/gray_small/dh/is_full_panel
      std_panel: dict 或 None  标准面板（含 path/gray_work）
    """
    templates = []
    for fn in sorted(os.listdir(sta_dir)):
        if not fn.lower().endswith(core.SUPPORTED_EXT):
            continue
        path = os.path.join(sta_dir, fn)
        label = sp.parse_filename(fn)
        gray_work = core.load_gray(path, max_dim=work_dim)
        gray_small = core.load_gray(path, max_dim=small_dim)
        dh = core.dhash(gray_small)
        templates.append({
            "file": fn,
            "path": path,
            "label": label,
            "summary": sp.summarize(label),
            "gray_work": gray_work,
            "gray_small": gray_small,
            "dh": dh,
            "is_full_panel": is_full_panel(label),
        })

    std_panel = None
    if std_dir and os.path.isdir(std_dir):
        for fn in sorted(os.listdir(std_dir)):
            if fn.lower().endswith(core.SUPPORTED_EXT):
                path = os.path.join(std_dir, fn)
                std_panel = {
                    "file": fn,
                    "path": path,
                    "gray_work": core.load_gray(path, max_dim=work_dim),
                }
                break

    return {"templates": templates, "std_panel": std_panel}


def pick_reference(templates):
    """挑选整柜面板参考图：优先选字段最完整的一张（用于对齐/标定）。"""
    full = [t for t in templates if t["is_full_panel"]]
    if not full:
        full = templates
    def completeness(t):
        lb = t["label"]
        return sum(1 for k in sp.FIELD_NAMES if lb.get(k) is not None)
    return max(full, key=completeness)