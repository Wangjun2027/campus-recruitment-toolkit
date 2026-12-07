@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -Command "$p=8765; if(Test-Path 'data\port.txt'){ $raw=(Get-Content 'data\port.txt' -Raw).Trim(); if($raw){ $p=[int]$raw } }; $c=Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if(-not $c){Write-Host ('Backend is not running on port ' + $p + '.'); exit 0}; $proc=Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue; if(-not $proc){Write-Host ('Port ' + $p + ' is busy, process not found.'); exit 1}; if($proc.ProcessName -notmatch 'python'){Write-Host ('Port ' + $p + ' is used by ' + $proc.ProcessName + ', nothing stopped.'); exit 1}; Stop-Process -Id $proc.Id -Force; Write-Host ('Backend stopped on port ' + $p + '. PID ' + $proc.Id)"
echo.
pause
