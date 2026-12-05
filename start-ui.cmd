@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Create the Python environment first. See README.md for setup commands.
    pause
    exit /b 1
)
echo Starting Quant Trade. Open the address printed below in your browser.
echo Keep this window open. Press Ctrl+C to stop the app.
".venv\Scripts\python.exe" -m quanttrade serve --open-browser %*
if errorlevel 1 pause
