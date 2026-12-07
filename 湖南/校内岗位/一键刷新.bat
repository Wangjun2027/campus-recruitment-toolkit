@echo off
chcp 65001 >nul
cd /d "%~dp0"
python crawler.py --pages 8 --csu-pages 5 --days 365
echo.
echo 完成。按任意键关闭。
pause
