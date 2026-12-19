@echo off
setlocal
cd /d "%~dp0"

echo ================================================================
echo   SOIL SENSE - Smart Soil Monitoring System
echo   Checking Python environment...
echo ================================================================

where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python was not found in your PATH.
    echo Please install Python 3.9+ and ensure "Add Python to PATH" is checked.
    pause
    exit /b 1
)

python -c "import flask, serial" >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [SETUP] Installing Flask and PySerial via python -m pip...
    python -m pip install -r requirements.txt
    if %ERRORLEVEL% neq 0 (
        echo [ERROR] Failed to install dependencies from requirements.txt.
        pause
        exit /b 1
    )
)

echo [START] Launching Soil Sense Dashboard at http://127.0.0.1:5000 ...
python launch.py
pause
