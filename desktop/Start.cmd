@echo off
setlocal
cd /d "%~dp0"
if exist "dist\Xixu\Xixu.exe" (
 start "" "dist\Xixu\Xixu.exe" %*
 exit /b 0
)
if not exist ".venv\Scripts\python.exe" (
 py -3.12 -m venv .venv || goto failed
)
.venv\Scripts\python.exe -c "import PySide6.QtWidgets" >nul 2>&1
if errorlevel 1 .venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
.venv\Scripts\python.exe -m xixu %*
if errorlevel 1 goto failed
exit /b 0
:failed
echo Launch failed. Install Python 3.12 x64 or open the offline Windows edition.
pause
exit /b 1
