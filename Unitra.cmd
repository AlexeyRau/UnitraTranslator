@echo off
setlocal
cd /d "%~dp0"
if not exist "Unitra.exe" (
  "%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x64 /codepage:65001 /out:Unitra.exe Launcher.cs
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
start "" "%~dp0Unitra.exe"
