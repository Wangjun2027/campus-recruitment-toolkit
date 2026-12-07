@echo off
cd /d "%~dp0"
title Campus Talk Crawler - Jiangxi
chcp 65001 >nul

set "PY="
set "VENV=%~dp0..\..\简历工作台\.venv\Scripts\python.exe"
if exist "%VENV%" set "PY=%VENV%"
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    where py >nul 2>nul
    if not errorlevel 1 set "PY=py"
)
if not defined PY (
    echo [ERROR] Python was not found in PATH.
    pause
    exit /b 1
)

echo ==========================================
echo   Campus Talk / Job Fair Events Crawler
echo ==========================================
echo.

"%PY%" crawler.py
if errorlevel 1 (
    echo.
    echo [ERROR] The crawler exited with an error. Check run.log.
    pause
    exit /b 1
)

echo.
echo Done. Opening index.html ...
if exist "index.html" start "" "index.html"
timeout /t 3 >nul
