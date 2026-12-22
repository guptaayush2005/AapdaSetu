@echo off
title AapdaSetu - Always-On Backend Daemon
cls
echo ====================================================================
echo             AapdaSetu - 24x7 Always-On Watchdog Service
echo ====================================================================
echo.

cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

set "LOG_FILE=%~dp0backend_server.log"

:: Exit cleanly if another instance is already listening on port 8000
netstat -ano | findstr ":8000 " | findstr "LISTENING" >nul
if not errorlevel 1 (
    echo [%DATE% %TIME%] Port 8000 is already running. Exiting duplicate launcher.>> "%LOG_FILE%"
    exit /b 0
)

:LOOP
echo [%DATE% %TIME%] Starting AapdaSetu backend + frontend on port 8000...>> "%LOG_FILE%"
echo [%DATE% %TIME%] Starting AapdaSetu backend on port 8000...
"%PYTHON_EXE%" -u -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 >> "%LOG_FILE%" 2>&1

echo.
echo [%DATE% %TIME%] [WARNING] AapdaSetu backend process terminated. Auto-restarting in 3 seconds...>> "%LOG_FILE%"
echo [WARNING] AapdaSetu backend process terminated. Auto-restarting in 3 seconds...
timeout /t 3 /nobreak >nul
goto LOOP
