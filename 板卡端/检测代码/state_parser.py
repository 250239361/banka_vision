# -*- coding: utf-8 -*-
"""文件名 -> 结构化状态解析。

“状态位置视图”文件夹中每张图片的文件名是对开关柜/断路器面板状态的自然语言描述。
本模块把这些描述解析成结构化的“状态字典”，作为后续检测的标准状态标签（状态描述文件）。

约定：每个字段若在描述中未出现，则取值为 None（表示“未知/未标注”）。
"""
import os
import re
import json

# 规范字段定义：(字段名, 可选取值列表)。取值为 None 表示数值型字段。
INDICATORS = [
    ("断路器",        ["合位", "分位", "状态指示灯灭"]),
    ("小车",          ["工作位置", "试验位置"]),
    ("地刀",          ["合位", "分位"]),
    ("开关柜状态",    ["工作状态", "热备状态", "冷备状态", "未知"]),
    ("温度",          None),
    ("湿度",          None),
    ("高压带电显示",  ["亮", "灭"]),
    ("储能",          ["已储能", "未储能"]),
    ("闭锁",          ["闭锁", "开锁"]),
    ("除湿指示I",     ["亮", "灭"]),
    ("除湿指示II",    ["亮", "灭"]),
    ("加热指示I",     ["亮", "灭"]),
    ("加热指示II",    ["亮", "灭"]),
    ("传感器报警I",   ["亮", "灭"]),
    ("传感器报警II",  ["亮", "灭"]),
    ("负载报警I",     ["亮", "灭"]),
    ("负载报警II",    ["亮", "灭"]),
]

FIELD_NAMES = [k for k, _ in INDICATORS]

# 成对指示组：组关键字 -> (字段I, 字段II)
PAIRED_GROUPS = [
    ("除湿指示",   "除湿指示I",   "除湿指示II"),
    ("加热指示",   "加热指示I",   "加热指示II"),
    ("传感器报警", "传感器报警I", "传感器报警II"),
    ("负载报警",   "负载报警I",   "负载报警II"),
]


def _strip_ext(name: str) -> str:
    return re.sub(r"\.(jpg|jpeg|png|bmp|webp)$", "", name, flags=re.I)


def _parse_paired(text: str, key: str, f1: str, f2: str, state: dict):
    """解析形如 “除湿指示I、II灭” 或 “加热指示I灭、II亮” 的成对指示。

    注意：通道名 “I / II” 中 “II” 必须以整体优先匹配，否则会被拆成两个 “I”。
    """
    m = re.search(re.escape(key) + r"(II|I)(亮|灭)?[、，]?(II|I)?(亮|灭)?", text)
    if not m:
        return
    ch1, s1, ch2, s2 = m.group(1), m.group(2), m.group(3), m.group(4)
    if ch1 is None:
        return
    # 形如 “I、II灭”：只有一个共享状态 s2，两个通道同值
    if s1 is None and s2 is not None:
        state[f1] = s2
        state[f2] = s2
        return
    # 形如 “I灭、II亮” 或只有单个通道
    if ch1 == "I":
        state[f1] = s1
    else:
        state[f2] = s1
    if ch2 is not None and s2 is not None:
        if ch2 == "I":
            state[f1] = s2
        else:
            state[f2] = s2


def parse_filename(name: str) -> dict:
    """把单个文件名解析为状态字典。"""
    text = _strip_ext(name)
    state = {k: None for k in FIELD_NAMES}

    # 断路器
    if "断路器合位" in text:
        state["断路器"] = "合位"
    elif "断路器分位" in text:
        state["断路器"] = "分位"
    elif "断路器状态指示灯灭" in text:
        state["断路器"] = "状态指示灯灭"

    # 小车
    if "小车在工作位置" in text:
        state["小车"] = "工作位置"
    elif "小车在试验位置" in text:
        state["小车"] = "试验位置"

    # 地刀
    if "地刀在合位" in text:
        state["地刀"] = "合位"
    elif "地刀在分位" in text:
        state["地刀"] = "分位"

    # 开关柜状态（“未知”须优先于“工作状态”判断）
    if "未知" in text:
        state["开关柜状态"] = "未知"
    elif "工作状态" in text:
        state["开关柜状态"] = "工作状态"
    elif "热备状态" in text:
        state["开关柜状态"] = "热备状态"
    elif "冷备状态" in text:
        state["开关柜状态"] = "冷备状态"

    # 温度 / 湿度
    m = re.search(r"温度\s*(\d+)", text)
    state["温度"] = int(m.group(1)) if m else None
    m = re.search(r"湿度\s*(\d+)", text)
    state["湿度"] = int(m.group(1)) if m else None

    # 高压带电显示
    if "高压带电显示亮" in text:
        state["高压带电显示"] = "亮"
    elif "高压带电显示灭" in text:
        state["高压带电显示"] = "灭"

    # 储能
    if "已储能" in text:
        state["储能"] = "已储能"

    # 闭锁 / 开锁
    if "开锁" in text:
        state["闭锁"] = "开锁"
    elif "闭锁" in text:
        state["闭锁"] = "闭锁"

    # 成对指示组
    for key, f1, f2 in PAIRED_GROUPS:
        _parse_paired(text, key, f1, f2, state)

    return state


def parse_directory(folder: str) -> list:
    """解析目录下所有图片文件名，返回 [{file, label_text, ...state}, ...]。"""
    items = []
    for fn in sorted(os.listdir(folder)):
        if not re.search(r"\.(jpg|jpeg|png|bmp|webp)$", fn, flags=re.I):
            continue
        st = parse_filename(fn)
        items.append({"file": fn, "label_text": _strip_ext(fn), **st})
    return items


def summarize(state: dict) -> str:
    """把状态字典压缩成一行中文摘要。"""
    parts = []
    if state.get("断路器"):
        parts.append("断路器" + state["断路器"])
    if state.get("小车"):
        parts.append("小车" + state["小车"])
    if state.get("地刀"):
        parts.append("地刀" + state["地刀"])
    if state.get("开关柜状态"):
        parts.append("开关柜" + state["开关柜状态"])
    if state.get("高压带电显示"):
        parts.append("带电显示" + state["高压带电显示"])
    if state.get("储能"):
        parts.append(state["储能"])
    if state.get("闭锁"):
        parts.append(state["闭锁"])
    return "，".join(parts) if parts else "未知状态"


if __name__ == "__main__":
    import sys
    folder = sys.argv[1] if len(sys.argv) > 1 else r"..\状态位置视图"
    items = parse_directory(folder)
    for it in items:
        print(json.dumps(it, ensure_ascii=False))