@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
if "%~1"=="" (
    "%PYTHON%" quickstart.py
) else (
    "%PYTHON%" quickstart.py "%~1"
)
pause
