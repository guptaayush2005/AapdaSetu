@echo off
title AapdaSetu - Stop Always-On Server
echo Stopping AapdaSetu always-on watchdog and backend server...

:: Stop the cmd watchdog running start_backend_always_on.bat
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -eq 'cmd.exe' -and $_.CommandLine -like '*start_backend_always_on.bat*') -or ($_.CommandLine -like '*uvicorn*backend.main:app*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

:: Also free port 8000 if still bound
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000 " ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)

echo Done. AapdaSetu server has been stopped.
pause
