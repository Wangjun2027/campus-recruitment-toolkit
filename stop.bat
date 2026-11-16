@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -Command "$c=Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if(-not $c){Write-Host 'Backend is not running on port 8765.'; exit 0}; $p=Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue; if(-not $p){Write-Host 'Port 8765 is busy, process not found.'; exit 1}; if($p.ProcessName -notmatch 'python'){Write-Host ('Port 8765 is used by ' + $p.ProcessName + ', nothing stopped.'); exit 1}; Stop-Process -Id $p.Id -Force; Write-Host ('Backend stopped. PID ' + $p.Id)"
echo.
pause