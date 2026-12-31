@echo off
rem Double-click to start A.R.C. The first start also installs what it needs.
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto check
echo Setting up A.R.C. for the first time. This can take a few minutes.
py -m venv .venv
if errorlevel 1 goto failed

:check
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets, PySide6.QtMultimediaWidgets, httpx, psutil, numpy, sherpa_onnx, sounddevice" >nul 2>nul
if not errorlevel 1 goto run
echo Installing what A.R.C. needs. This can take a few minutes.
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:run
start "" ".venv\Scripts\pythonw.exe" main.py
exit /b 0

:failed
echo.
echo A.R.C. could not be set up. The message above says why.
echo If Python is missing, install it from https://www.python.org/downloads/
pause
exit /b 1
