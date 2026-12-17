#!/bin/bash
# 摄像头 HTTP 服务（板卡端）：从串口读 OV5640 JPEG 帧
# 用法：./启动相机.sh [串口设备] [波特率] [端口]
#   例：./启动相机.sh /dev/ttyS3 115200 8002
cd "$(dirname "$0")"
DEV="${1:-/dev/ttyS3}"
BAUD="${2:-115200}"
PORT="${3:-8002}"
echo "串口: $DEV  波特率: $BAUD  端口: $PORT"
exec python3 camera_server.py "$DEV" "$BAUD" "$PORT"
