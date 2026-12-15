@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
where uv >nul 2>nul
if not errorlevel 1 goto use_uv
where py >nul 2>nul
if not errorlevel 1 (py -3 -m venv .venv) else (python -m venv .venv)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
goto done
:use_uv
uv venv --quiet
uv pip install -r requirements.txt
:done
echo.
echo Done. Now you can use the one-click .cmd files.
pause
