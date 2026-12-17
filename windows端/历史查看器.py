# -*- coding: utf-8 -*-
"""历史数据查看器
用法：双击运行（或拖一个文件夹到本脚本上），选择备份文件夹后，
自动生成「历史查看.html」并在浏览器打开，查看拍照照片 + 检测台账。
"""
import os
import sys
import json
import datetime
import webbrowser
import urllib.parse
from pathlib import Path


def pick_folder():
    """弹出文件夹选择对话框。"""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(title="选择备份文件夹（含 拍照/ 和 检测数据.xlsx）")
        root.destroy()
        return folder
    except Exception:
        return None


def read_xlsx(xlsx_path):
    """读取检测数据.xlsx，返回 {dates:[...], targets:{设备:{项目:{日期:值}}}}。"""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(min_row=2, values_only=True))
    except Exception:
        return {"dates": [], "targets": {}}

    dates = set()
    targets = {}
    for row in rows:
        if not row or row[0] is None:
            continue
        date = str(row[0]).strip()
        target = str(row[1]).strip() if row[1] is not None else ""
        item = str(row[2]).strip() if row[2] is not None else ""
        if not date or not target or not item:
            continue
        val = row[3]
        unit = row[4]
        s = str(val) if val is not None else ""
        if unit:
            s = s + str(unit)
        dates.add(date)
        targets.setdefault(target, {}).setdefault(item, {})[date] = s
    return {"dates": sorted(dates), "targets": targets}


def merge_xlsx(folder):
    """合并文件夹（含子目录）里所有 检测数据.xlsx：按 日期+设备+项目 去重，后读的覆盖先读的。"""
    try:
        import openpyxl
    except Exception:
        return {"dates": [], "targets": {}}
    merged = {}
    files = sorted(folder.rglob("检测数据.xlsx"))
    for fp in files:
        try:
            wb = openpyxl.load_workbook(fp, data_only=True)
            ws = wb.active
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row or row[0] is None:
                    continue
                date = str(row[0]).strip()
                target = str(row[1]).strip() if row[1] is not None else ""
                item = str(row[2]).strip() if row[2] is not None else ""
                if not date or not target or not item:
                    continue
                val = row[3]
                unit = row[4]
                s = str(val) if val is not None else ""
                if unit:
                    s = s + str(unit)
                merged[(date, target, item)] = s
        except Exception:
            continue
    dates = set()
    targets = {}
    for (date, target, item), val in merged.items():
        dates.add(date)
        targets.setdefault(target, {}).setdefault(item, {})[date] = val
    return {"dates": sorted(dates), "targets": targets}


def scan_photos(folder):
    """扫描所有 *.jpg，在路径中识别 年/月/日（4位年+2位月+2位日）分组。"""
    groups = {}
    for f in sorted(folder.rglob("*.jpg")):
        if "_detect_tmp" in f.name:
            continue
        rel = f.relative_to(folder)
        parts = rel.parts
        date = None
        for i in range(len(parts) - 2):
            if (len(parts[i]) == 4 and parts[i].isdigit()
                    and len(parts[i + 1]) == 2 and parts[i + 1].isdigit()
                    and len(parts[i + 2]) == 2 and parts[i + 2].isdigit()):
                date = "%s-%s-%s" % (parts[i], parts[i + 1], parts[i + 2])
                break
        if not date:
            date = "其他"
        groups.setdefault(date, []).append(rel)
    # 按日期降序（最新的在前）
    return sorted(groups.items(), key=lambda x: x[0], reverse=True)


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def img_src(rel):
    # 相对路径转 URL，正斜杠 + 编码（处理中文）
    p = str(rel).replace("\\", "/")
    return urllib.parse.quote(p, safe="/")


def build_html(folder_name, data, photos):
    dates = data.get("dates", [])
    targets = data.get("targets", {})

    # ---------- 台账表格 ----------
    if dates:
        head = "".join("<th>%s</th>" % esc(d) for d in dates)
        body_rows = []
        for tname in targets:
            items = targets[tname]
            for iname in items:
                cells = []
                for d in dates:
                    cells.append("<td>%s</td>" % esc(items[iname].get(d, "")))
                body_rows.append("<tr><td>%s</td><td>%s</td>%s</tr>"
                                % (esc(tname), esc(iname), "".join(cells)))
        table_html = (
            "<table><thead><tr><th>设备</th><th>项目</th>%s</tr></thead>"
            "<tbody>%s</tbody></table>" % (head, "".join(body_rows))
        )
    else:
        table_html = "<p class='empty'>未找到检测数据.xlsx，或台账为空</p>"

    # ---------- 照片墙 ----------
    if photos:
        secs = []
        for date, rels in photos:
            cards = "".join(
                "<figure><img src='%s' loading='lazy'><figcaption>%s</figcaption></figure>"
                % (img_src(r), esc(Path(r).stem))
                for r in rels
            )
            secs.append("<section><h2>%s <span>(%d 张)</span></h2>"
                        "<div class='grid'>%s</div></section>" % (esc(date), len(rels), cards))
        photo_html = "".join(secs)
    else:
        photo_html = "<p class='empty'>未找到拍照照片</p>"

    html = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>历史数据查看 - %(name)s</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;font-family:"Microsoft YaHei",sans-serif;background:#111318;color:#cdd2dc}
header{padding:18px 24px;background:#181b22;border-bottom:1px solid rgba(255,255,255,.08);
  position:sticky;top:0;z-index:5}
header h1{margin:0;font-size:20px}
header .sub{color:#8a8f99;font-size:13px;margin-top:4px}
.wrap{max-width:1200px;margin:0 auto;padding:20px}
section{margin-bottom:30px}
h2{font-size:16px;border-left:4px solid #2b6cff;padding-left:10px;margin:0 0 14px}
h2 span{color:#8a8f99;font-weight:normal;font-size:13px}
table{width:100%%;border-collapse:collapse;font-size:13px;background:#181b22}
th,td{border:1px solid rgba(255,255,255,.1);padding:8px 10px;text-align:left}
th{background:#1f2430;color:#e8ebf2;position:sticky;top:64px}
td{color:#cdd2dc}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:14px}
figure{margin:0;background:#181b22;border:1px solid rgba(255,255,255,.08);
  border-radius:8px;overflow:hidden}
figure img{width:100%%;height:140px;object-fit:cover;display:block;background:#000}
figcaption{font-size:12px;color:#9aa1ad;padding:6px 10px;text-align:center}
.empty{color:#8a8f99;padding:20px;text-align:center;background:#181b22;border-radius:8px}
</style></head><body>
<header><div class="wrap"><h1>历史数据查看 · %(name)s</h1>
<div class="sub">生成时间：%(gen)s　|　照片 %(pcount)s 张　|　台账 %(dcount)s 天</div></div></header>
<div class="wrap">
<section><h2>检测台账</h2>%(table)s</section>
<section><h2>拍照记录</h2>%(photos)s</section>
</div></body></html>""" % {
        "name": esc(folder_name),
        "gen": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pcount": sum(len(r) for _, r in photos),
        "dcount": len(dates),
        "table": table_html,
        "photos": photo_html,
    }
    return html


def main():
    folder = None
    if len(sys.argv) >= 2:
        folder = sys.argv[1]
    if not folder:
        folder = pick_folder()
    if not folder:
        print("未选择文件夹，退出。")
        return
    folder = Path(folder).resolve()
    if not folder.is_dir():
        print("文件夹不存在：", folder)
        return

    data = merge_xlsx(folder)
    photos = scan_photos(folder)
    html = build_html(folder.name, data, photos)

    out = folder / "历史查看.html"
    out.write_text(html, encoding="utf-8")
    print("已生成：", out)
    try:
        webbrowser.open(out.as_uri())
    except Exception:
        pass


if __name__ == "__main__":
    main()
