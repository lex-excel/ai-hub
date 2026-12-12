@echo off
REM Hermes chat launcher v2 (AI-Hub, T-0017). ASCII-only per project rule.
REM - starts the LiteLLM gateway automatically if it is not running
REM - starts the Hermes gateway daemon if it is not running (needed for delegation)
REM - starts chat from the hub directory so AGENTS.md (hub rules) is loaded
setlocal
set "HUB=%~dp0.."
set "HERMES_PY=%LOCALAPPDATA%\hermes\pilot-venv\Scripts\python.exe"

if not exist "%HERMES_PY%" (
    echo [ERROR] Hermes venv not found: %HERMES_PY%
    echo Hermes is not installed on this machine.
    pause
    exit /b 1
)

netstat -an | findstr /C:":4000 " | findstr /C:"LISTEN" >nul
if errorlevel 1 (
    echo [AI-Hub] Gateway not running - starting it in a background window...
    start "AI-Hub gateway" /min cmd /c "%HUB%\scripts\gateway-start.cmd"
    call :waitgw
    if errorlevel 1 (
        echo [WARN] Gateway did not come up in 60s - chat will fail to reach models.
        echo Check the gateway window or run scripts\gateway-start.cmd manually.
        pause
    ) else (
        echo [AI-Hub] Gateway is up.
    )
)

"%HERMES_PY%" -m hermes_cli.main gateway status 2>nul | findstr /C:"Gateway is running" >nul
if errorlevel 1 (
    echo [AI-Hub] Starting Hermes gateway daemon...
    start "Hermes gateway" /min cmd /c ""%HERMES_PY%" -m hermes_cli.main gateway run --quiet"
    timeout /t 5 /nobreak >nul
)

cd /d "%HUB%"
"%HERMES_PY%" -m hermes_cli.main chat
exit /b

:waitgw
set /a TRIES=0
:waitgw_loop
timeout /t 3 /nobreak >nul
netstat -an | findstr /C:":4000 " | findstr /C:"LISTEN" >nul
if not errorlevel 1 exit /b 0
set /a TRIES+=1
if %TRIES% lss 20 goto waitgw_loop
exit /b 1
