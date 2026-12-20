@echo off
cd /d "%~dp0"
if not exist ".runtime\pythonw.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
start "" ".runtime\pythonw.exe" "%~dp0app.py"
