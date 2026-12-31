@echo off
chcp 65001 >nul
setlocal
title APEX Telegram Bot
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
    where python >nul 2>nul
    if errorlevel 1 (
        echo [ОШИБКА] Python не найден. Установите Python 3.11+ и включите Add Python to PATH.
        pause
        exit /b 1
    )
    set "PYTHON=python"
) else (
    set "PYTHON=py -3"
)

if not exist "venv\Scripts\python.exe" (
    echo Создаю виртуальное окружение...
    %PYTHON% -m venv venv
    if errorlevel 1 (
        echo [ОШИБКА] Не удалось создать venv.
        pause
        exit /b 1
    )
)

if not exist ".env" (
    echo [ОШИБКА] Файл .env не найден.
    echo Скопируйте .env.example в .env и заполните BOT_TOKEN и ADMIN_CHAT_ID.
    pause
    exit /b 1
)

if not exist "data" mkdir data
if not exist "backups" mkdir backups
if not exist "logs" mkdir logs

echo Проверяю и устанавливаю зависимости...
venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 (
    echo [ОШИБКА] Не удалось обновить pip.
    pause
    exit /b 1
)
venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ОШИБКА] Не удалось установить зависимости.
    pause
    exit /b 1
)

echo Запускаю APEX...
venv\Scripts\python.exe main.py
if errorlevel 1 echo Бот завершился с ошибкой. Проверьте logs\bot.log.
pause
