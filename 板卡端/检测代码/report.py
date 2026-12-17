# -*- coding: utf-8 -*-
"""结果输出：生成 JSON / CSV / Excel / Word 文档。"""
import os
import csv
import json
import datetime

import state_parser as sp

# 关键字段（用于表格展示）
KEY_FIELDS = ["断路器", "小车", "地刀", "开关柜状态", "温度", "湿度",
              "高压带电显示", "储能", "闭锁"]


def _fmt(v):
    if v is None:
        return "—"
    return str(v)


def _label_summary(label):
    """把状态字典的成对指示灯部分压缩成短摘要。"""
    parts = []
    for k in ["除湿指示I", "除湿指示II", "加热指示I", "加热指示II",
              "传感器报警I", "传感器报警II", "负载报警I", "负载报警II"]:
        if label.get(k):
            parts.append(k.replace("指示", "").replace("报警", "") + ":" + label[k])
    return "，".join(parts) if parts else "—"


def write_json(results, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)


def write_csv(results, path):
    """把所有视频的逐帧结果写成扁平 CSV。"""
    rows = []
    for v in results.get("videos", []):
        for fr in v.get("frames", []):
            rows.append({
                "视频": v["video"],
                "时间秒": fr["t"],
                "帧序号": fr["idx"],
                "置信度": fr["confidence"],
                "置信度差": fr.get("margin", ""),
                "状态类别": fr.get("状态类别", ""),
                "是否告警": "是" if fr.get("是否告警") else "否",
                "异常原因": fr.get("异常原因", ""),
                "是否识别": "是" if fr["recognized"] else "否",
                "状态摘要": fr["summary"],
                "匹配模板": fr["best_file"] or "",
            })
    if not rows:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            f.write("")
        return
    keys = ["视频", "时间秒", "帧序号", "置信度", "置信度差", "状态类别", "是否告警", "异常原因", "是否识别", "状态摘要", "匹配模板"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def write_excel(results, path):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
    except Exception:
        return False
    wb = Workbook()

    # 汇总表
    ws = wb.active
    ws.title = "汇总"
    headers = ["视频", "类型", "断路器状态", "柜子计数", "帧数", "柜子数", "主状态", "状态段数", "低置信度占比", "异常帧占比", "告警帧占比", "平均置信度", "平均置信度差"]
    ws.append(headers)
    for v in results.get("videos", []):
        s = v.get("summary", {})
        ws.append([v["video"], v.get("类型", ""), v.get("断路器状态", ""),
                   v.get("柜子计数", ""), v.get("n_frames", 0), v.get("n_cabinets", 0),
                   s.get("主状态", ""), s.get("段数", 0),
                   s.get("低置信度占比", 0), s.get("异常帧占比", 0), s.get("告警帧占比", 0),
                   s.get("平均置信度", ""), s.get("平均置信度差", "")])
    _style_header(ws)

    # 柜子状态表
    wsc = wb.create_sheet("柜子状态")
    wsc.append(["视频", "柜子", "主状态", "帧数", "异常帧数", "告警帧数", "平均置信度", "位置(左,上)"])
    for v in results.get("videos", []):
        for cab in v.get("cabinets", []):
            cs = cab.get("summary", {})
            wsc.append([v["video"], cab["id"], cs.get("主状态", ""), cs.get("帧数", 0),
                        cs.get("异常帧数", 0), cs.get("告警帧数", 0), cs.get("平均置信度", ""),
                        "%d,%d" % (cab.get("cx", 0), cab.get("cy", 0))])
    _style_header(wsc)

    # 柜子状态(平移)表
    wsp = wb.create_sheet("柜子状态(平移)")
    wsp.append(["视频", "柜子", "状态", "置信度"])
    for v in results.get("videos", []):
        for st in v.get("summary", {}).get("柜子状态列表", []):
            wsp.append([v["video"], st["id"], st["state"], st["score"]])
    _style_header(wsp)

    # 时间线表
    ws2 = wb.create_sheet("时间线")
    ws2.append(["视频", "开始秒", "结束秒", "状态类别", "是否告警", "状态摘要", "置信度", "置信度差", "是否识别"])
    for v in results.get("videos", []):
        for seg in v.get("timeline", []):
            ws2.append([v["video"], seg["start_t"], seg["end_t"],
                        seg.get("状态类别", ""), "是" if seg.get("是否告警") else "否",
                        seg["summary"], seg["confidence"], seg.get("margin", ""),
                        "是" if seg["recognized"] else "否"])
    _style_header(ws2)

    # 模板清单表
    ws3 = wb.create_sheet("状态模板清单")
    ws3.append(["文件名"] + KEY_FIELDS + ["指示灯/报警摘要"])
    for it in results.get("state_labels", []):
        row = [it["file"]]
        for k in KEY_FIELDS:
            row.append(_fmt(it.get(k)))
        row.append(_label_summary(it))
        ws3.append(row)
    _style_header(ws3)

    wb.save(path)
    return True


def _style_header(ws):
    try:
        from openpyxl.styles import Font, PatternFill
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="D9E1F2")
    except Exception:
        pass


def write_docx(results, path, config=None):
    try:
        import docx
        from docx.shared import Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn
    except Exception:
        return False

    doc = docx.Document()
    _set_doc_font(doc)

    # 标题
    h = doc.add_heading("开关柜 / 断路器状态检测报告", level=0)
    doc.add_paragraph("生成时间：" + datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    doc.add_paragraph("")

    # 概述
    doc.add_heading("一、检测概述", level=1)
    cfg = config or {}
    overview = [
        ("状态模板数量", str(len(results.get("state_labels", [])))),
        ("检测视频数量", str(len(results.get("videos", [])))),
        ("采样间隔（秒）", str(cfg.get("采样间隔秒", 0.5))),
        ("置信度阈值", str(cfg.get("检测置信度阈值", 0.30))),
        ("工作分辨率", str(cfg.get("工作分辨率", 384))),
    ]
    t = doc.add_table(rows=len(overview) + 1, cols=2)
    t.style = "Light Grid Accent 1"
    t.cell(0, 0).text = "项目"
    t.cell(0, 1).text = "取值"
    for i, (k, v) in enumerate(overview, start=1):
        t.cell(i, 0).text = k
        t.cell(i, 1).text = v

    # 状态模板清单
    doc.add_heading("二、状态模板清单（由“状态位置视图”文件名解析）", level=1)
    doc.add_paragraph("下表为 19 张标注图的解析结果；完整结构化数据见 data/state_labels.json。")
    t2 = doc.add_table(rows=1, cols=len(KEY_FIELDS) + 1)
    t2.style = "Light Grid Accent 1"
    hdr = ["文件名（简）"] + KEY_FIELDS
    for j, name in enumerate(hdr):
        t2.cell(0, j).text = name
    for it in results.get("state_labels", []):
        cells = t2.add_row().cells
        cells[0].text = it["file"][:16]
        for j, k in enumerate(KEY_FIELDS, start=1):
            cells[j].text = _fmt(it.get(k))
    _shrink_table(t2)

    # 各视频结果
    doc.add_heading("三、各视频检测结果", level=1)
    for v in results.get("videos", []):
        doc.add_heading("视频：" + v["video"], level=2)
        s = v.get("summary", {})
        if v.get("类型") == "断路器":
            doc.add_paragraph("断路器状态：%s（箭头朝上帧=%s，箭头朝下帧=%s，平均箭头位置=%.2f）"
                              % (v.get("断路器状态", "—"), v.get("箭头朝上帧", 0),
                                 v.get("箭头朝下帧", 0), float(v.get("平均箭头位置") or 0)))
        else:
            doc.add_paragraph("柜子计数：%s；柜子数(固定框)：%s；主状态：%s；帧数：%s；异常帧：%s；告警帧：%s；状态段数：%s；低置信度占比：%s；平均置信度：%s；平均置信度差：%s"
                          % (v.get("柜子计数", "—"), v.get("n_cabinets", 0), s.get("主状态", "—"), s.get("帧数", 0),
                             s.get("异常帧数", 0), s.get("告警帧数", 0),
                             s.get("段数", 0), s.get("低置信度占比", 0),
                             s.get("平均置信度", "—"), s.get("平均置信度差", "—")))
        if s.get("柜子状态列表"):
            doc.add_paragraph("逐柜状态（镜头平移，按出现顺序）：")
            ts = doc.add_table(rows=1, cols=3)
            ts.style = "Light Grid Accent 1"
            for j, name in enumerate(["柜子", "状态", "置信度"]):
                ts.cell(0, j).text = name
            for st in s["柜子状态列表"]:
                cells = ts.add_row().cells
                cells[0].text = st["id"]
                cells[1].text = st["state"][:30]
                cells[2].text = str(st["score"])
            _shrink_table(ts)
        if v.get("cabinets"):
            tc = doc.add_table(rows=1, cols=5)
            tc.style = "Light Grid Accent 1"
            for j, name in enumerate(["柜子", "主状态", "异常帧", "告警帧", "平均置信度"]):
                tc.cell(0, j).text = name
            for cab in v["cabinets"]:
                cs = cab.get("summary", {})
                cells = tc.add_row().cells
                cells[0].text = cab["id"]
                cells[1].text = cs.get("主状态", "—")
                cells[2].text = str(cs.get("异常帧数", 0))
                cells[3].text = str(cs.get("告警帧数", 0))
                cells[4].text = str(cs.get("平均置信度", "—"))
            _shrink_table(tc)
        if v.get("timeline"):
            t3 = doc.add_table(rows=1, cols=5)
            t3.style = "Light Grid Accent 1"
            for j, name in enumerate(["开始秒", "结束秒", "状态类别", "状态摘要", "置信度"]):
                t3.cell(0, j).text = name
            for seg in v["timeline"]:
                cells = t3.add_row().cells
                cells[0].text = str(seg["start_t"])
                cells[1].text = str(seg["end_t"])
                cells[2].text = seg.get("状态类别", "") + ("（告警）" if seg.get("是否告警") else "")
                cells[3].text = seg["summary"] + ("（未识别）" if not seg["recognized"] else "")
                cells[4].text = str(seg["confidence"])
            _shrink_table(t3)

    # 方法说明
    doc.add_heading("四、方法说明与注意事项", level=1)
    notes = [
        "1. 检测采用“整图模板匹配”：将视频帧与状态模板做结构相似度/互相关比较，取最接近的模板作为当前状态。",
        "2. 只有“置信度 ≥ 阈值（默认 %.2f）且 与第二名差距 ≥ 最小置信度差（默认 %.2f）”才判为识别；其余帧如实标记为“无法识别/低区分度”。" % (
            float(cfg.get("检测置信度阈值", 0.30)), float(cfg.get("最小置信度差", 0.02))),
        "3. 视频画面若与模板照片取景/角度/光照差异较大，置信度会偏低，建议补充与视频同机位的标注图。",
        "4. 已内置图像增强预处理（去噪/对比度/锐化，见 config.json 的“图像增强”）；实测当前数据增强后并无改善（瓶颈是取景差异而非清晰度），故默认关闭。",
        "5. 温度/湿度为数码管读数，本版本以“最近模板”近似；如需精确读数，可接入 OCR（详见《思路说明.md》）。",
        "6. 状态类别由规则引擎推断（工作/热备/冷备/异常/未知）：报警灯亮、断路器合位+地刀合位、带电显示与柜态矛盾等判为异常，见 data/state_rules.json。",
        "7. 柜子检测用“标准面板”做柜面模板做多尺度匹配，按从左到右编号（柜1、柜2…）；若画面与柜面模板差异大，可能检不到或漏检，请查看 output/柜子定位预览/ 核对。",
        "8. 完整逐帧数据见 output/ 目录下的 JSON、CSV、Excel 文件。",
    ]
    for n in notes:
        doc.add_paragraph(n)

    doc.save(path)
    return True


def _set_doc_font(doc):
    from docx.oxml.ns import qn
    from docx.shared import Pt
    style = doc.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.font.size = Pt(10.5)
    style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")


def _shrink_table(t, size=8):
    try:
        from docx.shared import Pt
        for row in t.rows:
            for c in row.cells:
                for p in c.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(size)
    except Exception:
        pass


def generate_all(results, out_dir, config=None):
    """生成 JSON/CSV/Excel/Word 全部报告。返回文件路径列表。"""
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    paths = []
    p = os.path.join(out_dir, "检测结果_" + stamp + ".json")
    write_json(results, p); paths.append(p)
    p = os.path.join(out_dir, "检测结果_" + stamp + ".csv")
    write_csv(results, p); paths.append(p)
    p = os.path.join(out_dir, "检测结果_" + stamp + ".xlsx")
    if write_excel(results, p):
        paths.append(p)
    else:
        os.path.exists(p) and os.remove(p)
    p = os.path.join(out_dir, "检测报告_" + stamp + ".docx")
    if write_docx(results, p, config):
        paths.append(p)
    else:
        os.path.exists(p) and os.remove(p)
    return paths

def regenerate(json_path, out_dir):
    """从检测结果 JSON 重新生成 Excel / Word 文档（供缺依赖时补生成）。"""
    import json as _json
    with open(json_path, "r", encoding="utf-8") as f:
        results = _json.load(f)
    cfg = results.get("config", {})
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(json_path))[0]
    made = []
    p = os.path.join(out_dir, base + ".xlsx")
    if write_excel(results, p):
        made.append(p)
    p = os.path.join(out_dir, base.replace("结果", "报告") + ".docx")
    if write_docx(results, p, cfg):
        made.append(p)
    return made


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法：python report.py <检测结果.json> [输出目录]")
        sys.exit(1)
    jp = sys.argv[1]
    od = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(jp)
    for p in regenerate(jp, od):
        print("已生成：", p)