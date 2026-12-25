@echo off
setlocal
cd /d "%~dp0"
set "BIN=runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 13.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 12.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 10.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 9.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 8.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 7.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 6.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 4.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=outputs\Windows\RoundSnip 3.0.0\runtime"
if not exist "%BIN%\pythonw.exe" set "BIN=.venv\Scripts"
if not exist "%BIN%\pythonw.exe" goto missing
if /I "%~1"=="--check" (
    "%BIN%\python.exe" -B dev_boot.py --check
    exit /b
)
start "" "%BIN%\pythonw.exe" -B "%~dp0dev_boot.py" %*
exit /b 0
:missing
echo RoundSnip could not find its runtime. See START-HERE.txt.
pause
exit /b 1
