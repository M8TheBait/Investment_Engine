@echo off
REM ============================================================
REM  run.bat — Launch Scion Finance on Windows without an IDE.
REM  Double-click this file, or run it from cmd / PowerShell.
REM
REM  First run: creates .venv and installs requirements (~1 min).
REM  Every run after: just launches the Streamlit app.
REM ============================================================

setlocal
cd /d "%~dp0"

REM --- First-time setup: create venv and install dependencies ---
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo First-time setup. Creating virtual environment...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo.
        echo [ERROR] Could not create virtual environment.
        echo Install Python 3.10 or newer from https://www.python.org/downloads/
        echo During install, tick "Add python.exe to PATH".
        echo.
        pause
        exit /b 1
    )

    echo.
    echo Installing dependencies. This downloads about 150 MB and takes ~1 minute...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [ERROR] Dependency install failed. Check the messages above.
        pause
        exit /b 1
    )
    echo.
    echo Setup complete.
    echo.
)

REM --- Launch the app ---
echo Starting Scion Finance. A browser tab should open shortly.
echo Close this window (or press Ctrl+C) to stop the server.
echo.
".venv\Scripts\streamlit.exe" run ui\Stock_Analysis.py

pause
