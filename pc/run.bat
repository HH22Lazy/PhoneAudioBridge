@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul || where python >nul 2>nul || (
        echo Chua cai Python. Tai Python 3.11+ tai https://www.python.org/downloads/
        echo Khi cai nho tick "Add python.exe to PATH", roi chay lai file nay.
        pause
        exit /b 1
    )
    echo Lan dau chay: dang tao moi truong Python va cai thu vien...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
".venv\Scripts\python.exe" phone_audio_bridge.py %*
pause
