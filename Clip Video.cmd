@echo off
setlocal
cd /d "%~dp0"
set "BIN=runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 13.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 12.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 10.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 9.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 8.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 7.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 6.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 4.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=outputs\Windows\RoundSnip 3.0.0\runtime"
if not exist "%BIN%\python.exe" set "BIN=.venv\Scripts"
"%BIN%\python.exe" -B dev_boot.py --quickstart %*
pause
