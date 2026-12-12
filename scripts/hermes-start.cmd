@echo off
REM AI Hub: one-click Hermes launcher (T-0031). ASCII-only per project rule.
REM Starts whatever is missing, then opens the web dashboard:
REM   1. LiteLLM gateway  on 127.0.0.1:4000 (model traffic, DLP guardrail)
REM   2. Hermes daemon                    (delegation, sessions)
REM   3. Web dashboard    on 127.0.0.1:9119 (owner's chat UI)
REM Safe to re-run any time: running components are detected and left alone.
title AI-Hub Hermes
setlocal EnableExtensions
set "HUB=%~dp0.."
set "HERMES_PY=%LOCALAPPDATA%\hermes\pilot-venv\Scripts\python.exe"

if not exist "%HERMES_PY%" (
    echo [ERROR] Hermes venv not found: %HERMES_PY%
    echo Hermes is not installed on this machine.
    pause
    exit /b 1
)

REM --- 1. LiteLLM gateway (:4000) --------------------------------------------
netstat -an | findstr /C:":4000 " | findstr /C:"LISTEN" >nul
if not errorlevel 1 goto :gw_ok
echo [AI-Hub] Gateway :4000 is down - starting background window...
start "AI-Hub gateway" /min cmd /c "%HUB%\scripts\gateway-start.cmd"
set /a TRIES=0
:waitgw
%WINDIR%\System32\timeout.exe /t 3 /nobreak >nul
netstat -an | findstr /C:":4000 " | findstr /C:"LISTEN" >nul
if not errorlevel 1 goto :gw_ok
set /a TRIES+=1
if %TRIES% lss 20 goto :waitgw
echo [ERROR] Gateway did not come up in 60s. Its window closed early, so it
echo likely crashed. Run scripts\gateway-start.cmd in a visible window to see
echo the error, and check logs at hermes\logs.
pause
exit /b 1
:gw_ok
echo [AI-Hub] Gateway :4000 is up.

REM --- 2. Hermes daemon -------------------------------------------------------
"%HERMES_PY%" -m hermes_cli.main gateway status 2>nul | findstr /C:"Gateway is running" >nul
if not errorlevel 1 goto :daemon_ok
echo [AI-Hub] Hermes daemon is down - starting it...
start "Hermes daemon" /min cmd /c ""%HERMES_PY%" -m hermes_cli.main gateway run --quiet"
%WINDIR%\System32\timeout.exe /t 5 /nobreak >nul
:daemon_ok
echo [AI-Hub] Hermes daemon is up.

REM --- 3. Web dashboard (:9119) ------------------------------------------------
netstat -an | findstr /C:":9119 " | findstr /C:"LISTEN" >nul
if not errorlevel 1 goto :dash_up
echo [AI-Hub] Dashboard :9119 is down - starting it...
start "Hermes dashboard" /min cmd /c ""%HERMES_PY%" -m hermes_cli.main dashboard --skip-build --no-open"
set /a TRIES=0
:waitdash
%WINDIR%\System32\timeout.exe /t 3 /nobreak >nul
netstat -an | findstr /C:":9119 " | findstr /C:"LISTEN" >nul
if not errorlevel 1 goto :dash_up
set /a TRIES+=1
if %TRIES% lss 20 goto :waitdash
echo [ERROR] Dashboard did not come up in 60s. Check the "Hermes dashboard"
echo window for errors.
pause
exit /b 1
:dash_up
echo [AI-Hub] Dashboard :9119 is up - opening browser...
start "" http://127.0.0.1:9119
echo [AI-Hub] All set. Gateway and dashboard live in minimized windows - do not
echo close those. Re-running this shortcut is always safe.
%WINDIR%\System32\timeout.exe /t 5 /nobreak >nul
exit /b 0
