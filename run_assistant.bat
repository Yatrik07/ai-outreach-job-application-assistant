@echo off
title AI Job Application Assistant
echo ===================================================
echo Starting the AI Job Assistant Server...
echo Please leave this window open while using the app.
echo Close this window to stop the application.
echo ===================================================

cd /d "%~dp0"

if not exist "venv\Scripts\activate.bat" (
    echo.
    echo ERROR: No virtual environment found at venv\
    echo.
    echo Create one first:
    echo     python -m venv venv
    echo     venv\Scripts\activate
    echo     pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

streamlit run streamlit_app.py

if errorlevel 1 (
    echo.
    echo The app exited with an error. The message above has the details.
)

pause
