@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 历史数据查看器

set "PY=D:\Users\jing\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if exist "%PY%" (
    "%PY%" "%~dp0历史查看器.py" %*
    goto :end
)

where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%~dp0历史查看器.py" %*
    goto :end
)

where python >nul 2>nul
if not errorlevel 1 (
    python "%~dp0历史查看器.py" %*
    goto :end
)

echo [ERROR] 未找到 Python
echo.

:end
pause
