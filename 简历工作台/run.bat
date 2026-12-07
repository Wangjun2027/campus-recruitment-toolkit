@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [1/2] Creating venv and installing dependencies...
  python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
)
echo [2/2] Starting Resume Workbench... (port is chosen by scripts\run_server.pyw, see data\port.txt)
rem Remove the stale port file first, otherwise the browser may open the previous port.
if exist "data\port.txt" del /q "data\port.txt"
rem Wait until /api/health actually answers, not just until port.txt appears:
rem the file used to be written before uvicorn was listening, so the browser hit a refused port.
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 240;$i++){Start-Sleep -Milliseconds 250; if(Test-Path 'data\port.txt'){ $p=(Get-Content 'data\port.txt' -Raw).Trim(); if($p){ try{ $r=Invoke-WebRequest ('http://127.0.0.1:'+$p+'/api/health') -UseBasicParsing -TimeoutSec 2; if($r.Content -match 'resume-workbench'){ Start-Process ('http://127.0.0.1:'+$p); break } }catch{} } }}"
".venv\Scripts\python.exe" "scripts\run_server.pyw"
pause
