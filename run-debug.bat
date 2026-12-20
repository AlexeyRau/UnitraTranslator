@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
".runtime\python.exe" "%~dp0app.py"
pause
