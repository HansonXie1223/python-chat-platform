@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo 找不到 Python。请先安装 Python，并把 python 加入 PATH。
    pause
    exit /b 1
)

python app.py
pause
