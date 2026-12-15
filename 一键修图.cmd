@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" (
  echo [ERROR] venv missing. Run the install-deps .cmd first.
  pause
  exit /b 1
)
if "%~1"=="" (
  if not exist "inbox" mkdir "inbox"
  "%PY%" ins.py run inbox -o out --compare
) else (
  "%PY%" ins.py run %* -o out --compare
)
echo.
echo Final:   %cd%\out\final
echo Compare: %cd%\out\compare
echo Tip: run "ins.py sheet <one photo>" to compare the 4 presets.
pause
