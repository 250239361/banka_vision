# -*- coding: utf-8 -*-
"""摄像头 HTTP 服务：从串口接收 OV5640 的 JPEG 帧，提供 HTTP 接口给 360 视图。

用法：
  python camera_server.py [COM口] [波特率] [端口]
  例：python camera_server.py COM3 115200 8002
  不填 COM 口时自动探测第一个可用串口。

HTTP 接口：
  GET /photo        → 把当前最新帧保存到 拍照/<日期>/<时间>.jpg，返回 JSON
  GET /latest.jpg   → 返回最新一帧 JPEG 图片
  GET /status       → 返回相机连接状态 JSON

帧协议（下位机 main.c）：
  [0xAA][0x55][len_hi][len_lo][ JPEG 数据(len 字节) ][checksum]
  checksum = JPEG 数据所有字节之和的低 8 位
"""
import sys
import os
import time
import json
import threading
import urllib.parse
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SYNC1 = 0xAA
SYNC2 = 0x55

# 板卡部署：所有路径相对脚本位置（上位机板卡端 目录）
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 拍照保存根目录：按 年/月/日 分子目录、按时间命名
PHOTO_BASE = os.path.join(_BASE, "拍照")
# 定时拍照间隔（秒）：每 10 分钟自动拍一张
PHOTO_INTERVAL = 600

# CNN 检测依赖（板卡用系统 python3）
DETECT_VENV_PY = "python3"
DETECT_CNN_SCRIPT = os.path.join(_BASE, "检测代码", "detect_cnn.py")

# 全局状态
LATEST = None        # 最新一帧的 JPEG 字节（已修复）
LATEST_T = 0.0       # 最近一帧到达时间
FRAMES = 0           # 已接收帧数
FRAME_TIMES = []     # 最近若干帧的到达时间（用于算帧率）
SER = None           # 串口对象
STATUS_MSG = "正在启动……"
LOCK = threading.Lock()


def list_ports():
    try:
        import serial.tools.list_ports as lp
        return [p.device for p in lp.comports()]
    except Exception:
        return []


def find_sync(buf):
    for i in range(len(buf) - 1):
        if buf[i] == SYNC1 and buf[i + 1] == SYNC2:
            return i
    return -1


def repair_jpeg(frame):
    """OV5640 JPEG 修复（两处补丁，见交接说明第七节）。"""
    # 1. SOF 段丢了 C0 字节：FF 00 11 08 -> FF C0 00 11 08
    frame = frame.replace(b"\xff\x00\x11\x08", b"\xff\xc0\x00\x11\x08")
    # 2. 熵数据里 FF 后缺 00 字节填充，补插 00
    sos = frame.find(b"\xff\xda")
    if sos >= 0 and sos + 3 < len(frame):
        seg_len = (frame[sos + 2] << 8) | frame[sos + 3]
        ent = sos + 2 + seg_len
        if 0 < ent < len(frame):
            out = bytearray(frame[:ent])
            i = ent
            n = len(frame)
            while i < n:
                b = frame[i]
                out.append(b)
                if b == 0xFF and i + 1 < n:
                    nxt = frame[i + 1]
                    if nxt != 0x00 and nxt < 0xD0:
                        out.append(0x00)
                i += 1
            frame = bytes(out)
    return frame


def save_photo(custom=None):
    """保存当前帧到 拍照/年/月/日/时间.jpg，返回文件路径或 None。"""
    with LOCK:
        frame = LATEST
    if frame is None:
        return None
    now = time.localtime()
    year = time.strftime("%Y", now)
    month = time.strftime("%m", now)
    day = time.strftime("%d", now)
    hm = time.strftime("%H%M%S", now)
    folder = os.path.join(PHOTO_BASE, year, month, day)
    os.makedirs(folder, exist_ok=True)
    if custom:
        name = custom + ".jpg"
        fp = os.path.join(folder, name)
    else:
        n = 1
        while True:
            name = hm + (".jpg" if n == 1 else "_%d.jpg" % n)
            fp = os.path.join(folder, name)
            if not os.path.exists(fp):
                break
            n += 1
    with open(fp, "wb") as f:
        f.write(frame)
    return fp


def auto_photo_loop(interval):
    """定时拍照：每隔 interval 秒自动拍一张。"""
    while True:
        time.sleep(interval)
        try:
            fp = save_photo()
            if fp:
                print("定时拍照：%s" % fp)
        except Exception as e:
            print("定时拍照失败：%s" % e)


def serial_reader(port, baud):
    global LATEST, LATEST_T, FRAMES, SER, STATUS_MSG
    import serial
    try:
        ser = serial.Serial(port, baud, timeout=0.5)
    except Exception as e:
        STATUS_MSG = "串口打开失败: %s" % e
        print(STATUS_MSG)
        return
    with LOCK:
        SER = ser
    STATUS_MSG = "已连接 %s @ %d" % (port, baud)
    print(STATUS_MSG)

    buf = bytearray()
    while True:
        try:
            data = ser.read(8192)
        except Exception:
            time.sleep(0.1)
            continue
        if not data:
            continue
        buf += data
        while True:
            i = find_sync(buf)
            if i < 0:
                break
            if i > 0:
                del buf[:i]
            if len(buf) < 4:
                break
            length = (buf[2] << 8) | buf[3]
            if length == 0 or length > 200 * 1024:
                del buf[:1]
                continue
            total = 4 + length + 1
            if len(buf) < total:
                break
            frame = bytes(buf[4:4 + length])
            cks = buf[4 + length]
            del buf[:total]
            if (sum(frame) & 0xFF) == cks:
                frame = repair_jpeg(frame)
                with LOCK:
                    LATEST = frame
                    LATEST_T = time.time()
                    FRAMES += 1
                    FRAME_TIMES.append(LATEST_T)
                    if len(FRAME_TIMES) > 20:
                        FRAME_TIMES.pop(0)


class Handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)

        if path == "/status":
            with LOCK:
                fps = 0.0
                interval = 0.0
                if len(FRAME_TIMES) >= 2:
                    dt = FRAME_TIMES[-1] - FRAME_TIMES[0]
                    if dt > 0:
                        fps = (len(FRAME_TIMES) - 1) / dt
                        interval = dt / (len(FRAME_TIMES) - 1)
                self._json({
                    "ok": True,
                    "connected": SER is not None,
                    "frames": FRAMES,
                    "fps": round(fps, 2),
                    "interval": round(interval, 3),
                    "last_time": round(LATEST_T, 3) if LATEST_T else 0,
                    "has_frame": LATEST is not None,
                    "message": STATUS_MSG,
                })
            return

        if path == "/latest.jpg":
            with LOCK:
                frame = LATEST
            if frame is None:
                self._json({"ok": False, "error": "暂无画面（相机未连接或未出图）"}, 404)
                return
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(frame)))
            self.end_headers()
            self.wfile.write(frame)
            return

        if path == "/detect":
            with LOCK:
                frame = LATEST
            if frame is None:
                self._json({"ok": False, "error": "暂无画面，无法检测"}, 404)
                return
            # 把最新帧写入临时文件，交给 CNN 检测脚本识别分合闸
            tmp = os.path.join(PHOTO_BASE, "_detect_tmp.jpg")
            try:
                os.makedirs(PHOTO_BASE, exist_ok=True)
                with open(tmp, "wb") as f:
                    f.write(frame)
                r = subprocess.run(
                    [DETECT_VENV_PY, DETECT_CNN_SCRIPT, tmp],
                    capture_output=True, timeout=90,
                )
                out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
                data = json.loads(out) if out else {}
            except Exception as e:
                self._json({"ok": False, "error": "检测失败: %s" % e}, 500)
                return
            res = data.get("results") or []
            if res:
                r0 = res[0]
                self._json({"ok": True, "state": r0.get("state"),
                            "合位匹配": r0.get("合位匹配"),
                            "分位匹配": r0.get("分位匹配")})
            else:
                self._json({"ok": False, "error": "无检测结果", "detail": data})
            return

        if path == "/photo":
            # 支持自定义文件名（如 /photo?name=151duanluqi），用于按设备命名
            custom = urllib.parse.parse_qs(parsed.query).get("name", [""])[0].strip()
            fp = save_photo(custom)
            if fp is None:
                self._json({"ok": False, "error": "暂无画面，无法拍照"}, 404)
                return
            now = time.localtime()
            day = time.strftime("%Y/%m/%d", now)
            self._json({"ok": True, "saved": fp, "name": os.path.basename(fp), "day": day})
            return

        self._json({"ok": False, "error": "接口不存在"}, 404)


def main():
    port = sys.argv[1] if len(sys.argv) >= 2 else ""
    baud = int(sys.argv[2]) if len(sys.argv) >= 3 else 115200
    http_port = int(sys.argv[3]) if len(sys.argv) >= 4 else 8002

    if not port:
        ports = list_ports()
        if not ports:
            print("未找到串口。请指定：python camera_server.py COM3 115200 8002")
        else:
            port = ports[0]
            print("自动选择串口：", ports)

    if port:
        t = threading.Thread(target=serial_reader, args=(port, baud), daemon=True)
        t.start()

    # 定时拍照线程（每 10 分钟自动拍一张）
    threading.Thread(target=auto_photo_loop, args=(PHOTO_INTERVAL,), daemon=True).start()

    srv = ThreadingHTTPServer(("0.0.0.0", http_port), Handler)
    print("摄像头服务已启动：http://127.0.0.1:%d" % http_port)
    print("拍照目录：%s" % PHOTO_BASE)
    srv.serve_forever()


if __name__ == "__main__":
    main()
