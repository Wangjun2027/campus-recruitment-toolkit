@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PY=%~dp0..\简历工作台\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
echo 正在刷新非校内招聘信息库...
"%PY%" "crawler\crawl.py" %*
if errorlevel 1 echo.
if errorlevel 1 echo [失败] 上面是错误信息。
echo.
echo 正在刷新江西 10 校在线职位...
"%PY%" "crawler\crawl_online_jx.py"
if errorlevel 1 echo [提示] 在线职位抓取失败，index 与工作台其余来源不受影响。
echo.
echo 正在做岗位级去重并重建 index...
"%PY%" "crawler\dedupe_files.py"
if errorlevel 1 echo [提示] 去重失败，数据保持抓取后的原样。
echo.
echo 跑完可以双击 index.html 查看。
pause