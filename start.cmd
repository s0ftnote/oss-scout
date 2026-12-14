@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
    py -3 -m venv .venv || goto fail
)
.venv\Scripts\python.exe -m pip show oss-scout >nul 2>&1
if errorlevel 1 (
    .venv\Scripts\python.exe -m pip install -e . || goto fail
)
.venv\Scripts\python.exe -m scout.setup || goto fail
.venv\Scripts\python.exe -m nanobot --home .nanobot webui --port 18795 --yes --detach %* || goto fail
exit /b 0
:fail
pause
exit /b 1