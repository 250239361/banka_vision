# -*- coding: utf-8 -*-
"""状态推断与异常判定规则引擎。

把检测出的结构化状态字典，推断为更宏观的“状态类别”：
  工作状态 / 热备状态 / 冷备状态 / 异常状态 / 未知状态，
并给出告警与异常原因。

思路：
  - 正常的“工作/热备/冷备”可直接从“开关柜状态”字段得到；
  - “异常”通过规则判定：报警灯亮、联锁冲突、带电显示与柜态矛盾、断路器位置未知等；
  - “未知”表示既不是已知正常态、也不满足异常规则（通常是低置信度或新状态）。

规则集中写在本文件，便于按现场经验修改；每条规则会导出到 data/state_rules.json。
"""

# 报警类指示灯（亮 = 告警）
ALARM_KEYS = ["传感器报警I", "传感器报警II", "负载报警I", "负载报警II"]

# 已知正常状态
NORMAL_STATES = ("工作状态", "热备状态", "冷备状态")

# 规则说明（导出到 state_rules.json）
RULES = [
    {"规则": "断路器合位 且 地刀合位", "判定": "异常（联锁冲突，合闸接地短路风险）"},
    {"规则": "断路器 = 状态指示灯灭", "判定": "异常/未知（断路器位置无法确认）"},
    {"规则": "传感器报警I/II 或 负载报警I/II 任一为亮", "判定": "告警（存在报警信号）"},
    {"规则": "冷备状态 且 高压带电显示=亮", "判定": "异常（冷备应无电）"},
    {"规则": "工作状态 且 高压带电显示=灭", "判定": "异常（工作状态应带电）"},
    {"规则": "匹配不到任何已知状态（置信度/置信度差不足）", "判定": "未知（可能为异常或新状态）"},
]


def infer_state(state):
    """由状态字典推断 (类别, 异常原因列表, 告警灯列表)。

    state 为 state_parser.parse_filename 产出的字典。
    """
    alarms = [k for k in ALARM_KEYS if state.get(k) == "亮"]
    reasons = []
    breaker = state.get("断路器")
    earth = state.get("地刀")
    live = state.get("高压带电显示")
    cabinet = state.get("开关柜状态")

    # 1) 联锁冲突
    if breaker == "合位" and earth == "合位":
        reasons.append("断路器合位且地刀合位（联锁冲突）")
    # 2) 断路器位置未知
    if breaker == "状态指示灯灭":
        reasons.append("断路器位置指示灯灭，位置无法确认")
    # 3) 报警灯亮
    if alarms:
        reasons.append("报警灯亮：" + "、".join(alarms))
    # 4) 带电显示与柜态矛盾
    if cabinet == "冷备状态" and live == "亮":
        reasons.append("冷备状态下高压带电显示亮（应无电）")
    if cabinet == "工作状态" and live == "灭":
        reasons.append("工作状态下高压带电显示灭（应带电）")

    if reasons:
        category = "异常状态"
    elif cabinet in NORMAL_STATES:
        category = cabinet
    else:
        category = "未知状态"
    return category, reasons, alarms


def enrich_frame(frame_result):
    """给逐帧检测结果补充 状态类别 / 是否告警 / 异常原因。"""
    st = frame_result.get("state") or {}
    cat, reasons, alarms = infer_state(st)
    if not frame_result.get("recognized", False):
        # 置信度不足：即使匹配到了某个模板，也降级为“未知”，并注明可能为异常/新状态
        if "低置信度（与已知状态不符，可能为异常或新状态）" not in reasons:
            reasons.append("低置信度（与已知状态不符，可能为异常或新状态）")
        cat = "未知状态"
    frame_result["状态类别"] = cat
    frame_result["是否告警"] = bool(alarms) or (cat == "异常状态")
    frame_result["异常原因"] = "；".join(reasons)
    return frame_result


def summarize_extra(frame_results):
    """汇总异常/告警/未知占比。"""
    n = len(frame_results)
    abnormal = sum(1 for r in frame_results if r.get("状态类别") == "异常状态")
    alarm = sum(1 for r in frame_results if r.get("是否告警"))
    unknown = sum(1 for r in frame_results if r.get("状态类别") == "未知状态")
    return {
        "异常帧占比": round(abnormal / n, 3) if n else 0.0,
        "告警帧占比": round(alarm / n, 3) if n else 0.0,
        "未知帧占比": round(unknown / n, 3) if n else 0.0,
        "异常帧数": abnormal,
        "告警帧数": alarm,
        "未知帧数": unknown,
    }


def build_rules_report(state_labels):
    """生成状态规则说明 + 每张标注图的推断结果（用于 data/state_rules.json）。"""
    items = []
    for it in state_labels:
        cat, reasons, alarms = infer_state(it)
        items.append({
            "文件": it.get("file", ""),
            "标注的开关柜状态": it.get("开关柜状态"),
            "推断类别": cat,
            "告警灯": alarms,
            "异常原因": "；".join(reasons) if reasons else "",
        })
    return {"规则": RULES, "正常状态": list(NORMAL_STATES), "标注图推断": items}