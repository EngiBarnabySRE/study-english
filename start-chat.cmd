@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto :done
)
if not exist ".venv\study-ready" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :done
    echo installed > ".venv\study-ready"
)
".venv\Scripts\python.exe" -X utf8 -m service.local
:done
pause
endlocal
