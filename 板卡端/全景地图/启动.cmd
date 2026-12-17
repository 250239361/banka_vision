@echo off
chcp 65001 >nul
title 大疆 360 实景地图
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
    py -3 server.py
    goto :end
)

where python >nul 2>nul
if not errorlevel 1 (
    python server.py
    goto :end
)

where python3 >nul 2>nul
if not errorlevel 1 (
    python3 server.py
    goto :end
)

echo [ERROR] Python not found.
echo.
echo Please install Python 3, then double-click this file again.
echo Download: https://www.python.org/downloads/
echo.

:end
pause