@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if "%~1"=="" (
  echo Drag ONE photo onto this file to compare the 4 presets.
  pause
  exit /b 1
)
"%PY%" ins.py sheet "%~1" -o "out\sheet_%~n1.jpg"
if exist "out\sheet_%~n1.jpg" start "" "out\sheet_%~n1.jpg"
