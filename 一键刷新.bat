@echo off
cd /d "%~dp0"
title Campus Talk Crawler
echo ==========================================
echo   Campus Talk Crawler - Running...
echo ==========================================
echo.

where python >nul 2>nul
if %errorlevel%==0 (
    python crawler.py
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        py crawler.py
    ) else (
        echo [ERROR] Python was not found in PATH.
        echo Please install Python and tick "Add Python to PATH", then run this file again.
        pause
        exit /b 1
    )
)

if errorlevel 1 (
    echo.
    echo [ERROR] The crawler exited with an error. Check the messages above and run.log.
    pause
    exit /b 1
)

echo.
echo ==========================================
echo   Done! Opening index.html ...
echo ==========================================
start "" "index.html"
