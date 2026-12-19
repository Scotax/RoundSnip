@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto missing
if not exist ".runtime\aditor.exe" if not exist "upstream\Aditor\engine\target\release\aditor.exe" if not defined ADITOR_ENGINE goto missing
".venv\Scripts\python.exe" -c "import PySide6.QtMultimedia,cv2,clipper;clipper._engine()" || goto missing
start "" ".venv\Scripts\pythonw.exe" "roundsnip.py" %*
exit /b 0
:missing
echo RoundSnip could not find the studio components. See README.md for setup.
pause
exit /b 1
