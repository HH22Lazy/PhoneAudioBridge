@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul || where python >nul 2>nul || (
        echo Python is not installed. Download Python 3.11+ from https://www.python.org/downloads/
        echo During setup, check "Add python.exe to PATH", then run this file again.
        pause
        exit /b 1
    )
    echo First run: creating a Python environment and installing libraries...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
".venv\Scripts\python.exe" phone_audio_bridge.py %*
pause
