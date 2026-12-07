@echo off
chcp 65001 >nul
cd /d "%~dp0"
python crawler.py --whu-pages 4 --days 365
echo.
echo 完成。按任意键关闭。
pause
