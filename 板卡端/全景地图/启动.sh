#!/bin/bash
# 大疆 360 实景地图服务器（板卡端）
# 启动全景查看 + 台账 + 检测 服务（端口 8000）
cd "$(dirname "$0")"
exec python3 server.py
