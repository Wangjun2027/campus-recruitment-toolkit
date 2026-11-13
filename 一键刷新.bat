@echo off
cd /d "%~dp0"
title 湖北高校宣讲会爬虫
chcp 936 >nul
echo ==========================================
echo   湖北高校宣讲会 / 双选会 一键刷新
echo ==========================================
echo.

set PY=
where python >nul 2>nul && set PY=python
if not defined PY (
    where py >nul 2>nul && set PY=py
)
if not defined PY (
    echo [错误] 未找到 Python。请安装 Python 并勾选 "Add Python to PATH" 后重试。
    pause
    exit /b 1
)

echo [1/2] 检查运行依赖 ...
%PY% -c "import playwright" >nul 2>nul
if errorlevel 1 (
    echo       未检测到 playwright，正在安装 ...
    %PY% -m pip install playwright
    if errorlevel 1 (
        echo [错误] playwright 安装失败，请手动执行: pip install playwright
        pause
        exit /b 1
    )
)
echo       依赖就绪。

echo [2/2] 开始抓取（约 1-2 分钟，请勿关闭窗口）...
echo.
%PY% crawler.py
if errorlevel 1 (
    echo.
    echo [错误] 抓取过程出错，请查看上方提示与 run.log。
    pause
    exit /b 1
)

echo.
echo ==========================================
echo   完成！正在打开 index.html ...
echo ==========================================
if exist "index.html" start "" "index.html"
timeout /t 3 >nul
