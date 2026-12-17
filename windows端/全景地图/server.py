# -*- coding: utf-8 -*-
"""
大疆 360 实景地图服务器
伺服 F:\大疆全景实现\图片 目录下的全景图，按"位置号"排序。
用法：python server.py [端口]   启动后自动打开浏览器。
"""
import json
import re
import sys
import threading
import urllib.parse
import subprocess
import datetime
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # F:\大疆全景实现
HTML = Path(__file__).resolve().parent / "viewer.html"  # 查看器页面
IMG_DIR = ROOT / "图片_无缝"
IMG_EXT = {".jpg", ".jpeg", ".jpe", ".png", ".mpo"}
_CFG_PATH = Path(__file__).resolve().parent / "路径配置.json"
_CFG = json.load(open(_CFG_PATH, encoding="utf-8")) if _CFG_PATH.is_file() else {}
XLSX_PATH = Path(_CFG.get("Excel路径", str(Path(__file__).resolve().parent / "检测数据.xlsx")))
# 图像文件名（不含扩展名）→ (设备名称, 检测项目)
# 拍照时以设备名命名图像，检测结果自动写入对应设备的检测项目
DEVICE_MAP = {
    "151duanluqi": ("151断路器", "位置"),
    # 其他断路器可在此扩展，例如：
    # "35kvduanluqi": ("35kV断路器", "位置"),
}
INFO_HTML = Path(__file__).resolve().parent / "info.html"
VENV_PY = _CFG.get("检测Python", "")
DETECT_SCRIPT = Path(__file__).resolve().parent / "detect_breaker.py"
DETECT_FOLDER_SCRIPT = Path(__file__).resolve().parent / "detect_folder.py"
DETECT_PANEL_SCRIPT = Path(r"F:\大疆全景实现\检测代码\detect_panel.py")
BACKUP_DIR = Path(__file__).resolve().parent / "备份"
# 导航里只保留这些位置：(视频号, 位置号)
KEEP = {("0002", 1), ("0003", 6), ("0003", 15), ("0004", 1), ("0004", 16)}
REGIONS = {
    "151间隔": {"dir": "图片_无缝", "keep": KEEP},
    "35kV区域": {"dir": "图片_无缝/35kV区域", "keep": None},
}

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jpe": "image/jpeg",
    ".mpo": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def position_of(name):
    m = re.search(r"位置\s*(\d+)", name)
    if m:
        return int(m.group(1))
    m = re.search(r"-(\d+)\s*$", name)
    if m:
        return int(m.group(1)) + 1
    m = re.search(r"(\d+)\s*$", name)
    return int(m.group(1)) if m else 0


def video_of(name):
    m = re.search(r"(\d{3,4})[-_]", name)
    if m:
        return ("0000" + m.group(1))[-4:]
    return "0000"


class Handler(BaseHTTPRequestHandler):
    server_version = "PanoMap/1.0"

    def log_message(self, *args):
        pass

    def _send(self, code, body=b"", ctype="application/octet-stream"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json(self, obj):
        self._send(200, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _send_file(self, path):
        p = Path(path)
        try:
            p = p.resolve()
            p.relative_to(ROOT.resolve())
        except (ValueError, OSError):
            return self._send(403, b"forbidden")
        if not p.is_file():
            return self._send(404, b"not found")
        self._send(200, p.read_bytes(), MIME.get(p.suffix.lower(), "application/octet-stream"))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        self.region = urllib.parse.parse_qs(parsed.query).get("region", ["151间隔"])[0]
        if path in ("/", "/index.html", "/viewer.html"):
            return self._send_file(HTML)
        if path == "/api/regions":
            return self._send_json({"regions": list(REGIONS.keys())})
        if path == "/api/list":
            return self._send_json(self._list_images())
        if path == "/api/data":
            return self._send_json(self._read_data())
        if path == "/api/detect_today":
            return self._send_json(self._detect_today())
        if path == "/api/detect_folder":
            folder = urllib.parse.parse_qs(parsed.query).get("folder", [""])[0]
            return self._send_json(self._detect_folder(folder))
        if path == "/api/detect_panel":
            folder = urllib.parse.parse_qs(parsed.query).get("folder", [""])[0]
            return self._send_json(self._detect_panel(folder))
        if path == "/api/detect_and_record":
            folder = urllib.parse.parse_qs(parsed.query).get("folder", [""])[0]
            return self._send_json(self._detect_and_record(folder))
        if path == "/api/latest_backup":
            return self._send_json(self._latest_backup())
        if path == "/info.html":
            return self._send_file(INFO_HTML)
        if path.startswith("/files/"):
            return self._send_file(ROOT / path[len("/files/"):])
        self._send(404, b"not found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path == "/api/save_backup":
            try:
                length = int(self.headers.get("Content-Length", 0) or 0)
                body = self.rfile.read(length) if length else b""
                data = json.loads(body.decode("utf-8"))
                region = data.get("region", "151间隔")
                BACKUP_DIR.mkdir(exist_ok=True)
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                fp = BACKUP_DIR / ("%s_备份_%s.json" % (region, ts))
                fp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                return self._send_json({"ok": True, "name": fp.name, "saved": str(fp)})
            except Exception as e:
                return self._send_json({"ok": False, "error": str(e)})
        self._send(404, b"not found")

    def _list_images(self):
        region = getattr(self, "region", "151间隔")
        cfg = REGIONS.get(region, REGIONS["151间隔"])
        img_dir = ROOT / cfg["dir"]
        keep = cfg["keep"]
        rel = cfg["dir"]
        images = []
        for f in sorted(img_dir.iterdir()):
            if not f.is_file() or f.suffix.lower() not in IMG_EXT:
                continue
            if region == "35kV区域":
                m = re.search(r"(\d+)\s*$", f.stem)
                v = "35"
                p = int(m.group(1)) if m else 0
            else:
                v = video_of(f.stem)
                p = position_of(f.stem)
            if keep is not None and (v, p) not in keep:
                continue
            images.append({
                "name": f.stem,
                "video": v,
                "pos": p,
                "url": "/files/" + rel + "/" + f.name,
                "size": f.stat().st_size,
            })
        images.sort(key=lambda x: (x["video"], x["pos"]))
        return {"images": images}

    def _read_data(self):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(XLSX_PATH, data_only=True)
            ws = wb.active
            rows = list(ws.iter_rows(min_row=2, values_only=True))
        except Exception:
            return {"dates": [], "targets": [], "thresholds": {}}

        dates = set()
        targets = {}

        def fmt(value, unit):
            if value is None:
                return ""
            s = str(value)
            if unit:
                s = s + str(unit)
            return s

        for row in rows:
            if not row or row[0] is None:
                continue
            date = str(row[0]).strip()
            target = str(row[1]).strip() if row[1] is not None else ""
            item = str(row[2]).strip() if row[2] is not None else ""
            if not date or not target or not item:
                continue
            dates.add(date)
            targets.setdefault(target, {}).setdefault(item, {})[date] = fmt(row[3], row[4])

        target_list = []
        for tname in targets:
            items = []
            for iname in targets[tname]:
                vals = targets[tname][iname]
                items.append({"name": iname, "values": [[d, vals[d]] for d in sorted(vals.keys())]})
            target_list.append({"name": tname, "items": items})

        thresholds = {}
        try:
            if "阈值设置" in wb.sheetnames:
                tws = wb["阈值设置"]
                for trow in tws.iter_rows(min_row=2, values_only=True):
                    if not trow or trow[0] is None:
                        continue
                    tname = str(trow[0]).strip()
                    iname = str(trow[1]).strip() if trow[1] is not None else ""
                    if not tname or not iname:
                        continue
                    thresholds[tname + "|" + iname] = {
                        "lower": trow[2],
                        "upper": trow[3],
                        "normal": str(trow[4]).strip() if trow[4] is not None else "",
                    }
        except Exception:
            pass

        return {"dates": sorted(dates), "targets": target_list, "thresholds": thresholds}

    def _detect_today(self):
        try:
            r = subprocess.run(
                [VENV_PY, str(DETECT_SCRIPT)],
                capture_output=True, timeout=180,
            )
            out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
            data = json.loads(out) if out else {}
        except Exception as e:
            return {"ok": False, "error": "检测失败: %s" % e}
        state = data.get("state", "未知")
        if state not in ("合位", "分位"):
            return {"ok": False, "error": "无法判定分合状态", "detail": data}
        today = datetime.date.today().strftime("%m.%d")
        try:
            import openpyxl
            wb = openpyxl.load_workbook(XLSX_PATH)
            ws = wb.active
            target = None
            for row in ws.iter_rows(min_row=2):
                if (str(row[0].value) == today and row[1].value == "151断路器"
                        and row[2].value == "位置"):
                    target = row
                    break
            if target is not None:
                target[3].value = state
            else:
                ws.append([today, "151断路器", "位置", state, ""])
            wb.save(XLSX_PATH)
        except Exception as e:
            return {"ok": False, "error": "写入 Excel 失败: %s" % e, "state": state}
        return {"ok": True, "state": state, "date": today,
                "合位参考": data.get("合位参考平均匹配"),
                "分位参考": data.get("分位参考平均匹配")}

    def _detect_folder(self, folder):
        if not folder:
            return {"ok": False, "error": "请提供文件夹路径 folder"}
        try:
            r = subprocess.run(
                [VENV_PY, str(DETECT_FOLDER_SCRIPT), folder],
                capture_output=True, timeout=300,
            )
            out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
            if out:
                data = json.loads(out)
            else:
                data = {"ok": False, "error": "检测脚本无输出"}
        except Exception as e:
            return {"ok": False, "error": "批量检测失败: %s" % e}
        return data

    def _detect_panel(self, folder):
        if not folder:
            return {"ok": False, "error": "请提供文件夹路径 folder"}
        try:
            r = subprocess.run(
                [VENV_PY, str(DETECT_PANEL_SCRIPT), folder],
                capture_output=True, timeout=300,
            )
            out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
            if out:
                data = json.loads(out)
            else:
                data = {"ok": False, "error": "检测脚本无输出"}
        except Exception as e:
            return {"ok": False, "error": "面板检测失败: %s" % e}
        return data

    def _detect_and_record(self, folder):
        """检测指定文件夹（默认今天的拍照文件夹），按图像文件名映射设备，
        将分合闸结果写入检测数据表格的对应设备「位置」项。"""
        if not folder:
            folder = str(Path(r"F:\大疆全景实现\拍照") / datetime.date.today().strftime("%Y%m%d"))
        data = self._detect_folder(folder)
        if not data.get("ok"):
            return data
        today = datetime.date.today().strftime("%m.%d")
        written = []
        skipped = []
        try:
            import openpyxl
            wb = openpyxl.load_workbook(XLSX_PATH)
            ws = wb.active
            for r in data.get("results", []):
                stem = Path(r.get("file", "")).stem
                dev = DEVICE_MAP.get(stem)
                if not dev:
                    skipped.append(r.get("file"))
                    continue
                device, item = dev
                state = r.get("state", "")
                if state not in ("合位", "分位"):
                    skipped.append(r.get("file"))
                    continue
                target = None
                for row in ws.iter_rows(min_row=2):
                    if (str(row[0].value) == today and row[1].value == device
                            and row[2].value == item):
                        target = row
                        break
                if target is not None:
                    target[3].value = state
                else:
                    ws.append([today, device, item, state, ""])
                written.append({"file": r["file"], "device": device, "state": state})
            wb.save(XLSX_PATH)
        except Exception as e:
            return {"ok": False, "error": "写入 Excel 失败: %s" % e, "detect": data}
        return {"ok": True, "date": today, "folder": folder, "written": written,
                "skipped": skipped, "total": data.get("total")}

    def _latest_backup(self):
        region = getattr(self, "region", "151间隔")
        if not BACKUP_DIR.is_dir():
            return {"ok": False, "error": "无备份"}
        files = sorted(BACKUP_DIR.glob("%s_备份_*.json" % region), reverse=True)
        if not files:
            return {"ok": False, "error": "无备份"}
        try:
            data = json.load(open(files[0], encoding="utf-8"))
            return {"ok": True, "name": files[0].name, "data": data}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def main():
    host = "127.0.0.1"
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    for p in range(port, port + 50):
        try:
            httpd = ThreadingHTTPServer((host, p), Handler)
            port = p
            break
        except OSError:
            continue
    else:
        print("错误：无法绑定端口"); sys.exit(1)

    url = "http://%s:%d/" % (host, port)
    print("=" * 52)
    print("  大疆 360 实景地图已启动")
    print("  请在浏览器打开： %s" % url)
    print("  图片目录： %s" % IMG_DIR)
    print("  拖拽 = 转动视角   滚轮 = 缩放")
    print("  点击箭头 = 移动到对应位置")
    print("  按 Ctrl+C 停止")
    print("=" * 52)

    def _open():
        try:
            webbrowser.open(url)
        except Exception:
            pass
    threading.Timer(0.6, _open).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()