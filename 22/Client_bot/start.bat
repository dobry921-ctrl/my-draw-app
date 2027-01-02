@echo off
setlocal
title APEX Telegram Bot
cd /d "%~dp0"

if exist "venv\Scripts\python.exe" goto check_env

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m venv venv
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo ERROR: Python 3.11 or newer was not found.
        echo Install Python and enable Add Python to PATH.
        pause
        exit /b 1
    )
    python -m venv venv
)
if errorlevel 1 (
    echo ERROR: Could not create virtual environment.
    pause
    exit /b 1
)

:check_env
if not exist ".env" (
    echo ERROR: .env file is missing.
    echo Copy .env.example to .env and fill in BOT_TOKEN and ADMIN_CHAT_ID.
    pause
    exit /b 1
)

if not exist "data" mkdir data
if not exist "backups" mkdir backups
if not exist "logs" mkdir logs

echo Installing requirements...
"venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo ERROR: pip upgrade failed.
    pause
    exit /b 1
)

"venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: requirements installation failed.
    pause
    exit /b 1
)

echo Starting APEX...
"venv\Scripts\python.exe" main.py
if errorlevel 1 echo Bot exited with an error. Check logs\bot.log.
pause
