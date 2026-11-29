@echo off
rem Start Phone Audio Bridge automatically when you sign in to Windows (minimized to the taskbar).
rem   autostart.bat       turn autostart on
rem   autostart.bat off   turn autostart off
cd /d "%~dp0"
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Phone Audio Bridge.lnk"
set "TARGET=%~dp0run.bat"
set "WORKDIR=%~dp0"

if /i "%~1"=="off" (
    if exist "%LNK%" del "%LNK%"
    echo Autostart is OFF. Phone Audio Bridge will no longer start with Windows.
    pause
    exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);" ^
  "$s.TargetPath = $env:TARGET; $s.WorkingDirectory = $env:WORKDIR;" ^
  "$s.WindowStyle = 7; $s.Description = 'Phone Audio Bridge'; $s.Save()"
if not exist "%LNK%" (
    echo Could not create the startup shortcut.
    pause
    exit /b 1
)
echo Autostart is ON. Phone Audio Bridge will start minimized every time you sign in to Windows.
echo Plug in the phone at any time and it connects by itself.
echo To turn it off, run:  autostart.bat off
pause
