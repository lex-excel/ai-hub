@echo off
REM AI Hub: LiteLLM gateway launcher (Stage 4 Lite, D-012).
REM IMPORTANT: keep this file ASCII-only - cmd misparses Cyrillic batch files.
REM
REM Usage (from anywhere):
REM   <path-to-hub>\scripts\gateway-start.cmd
REM
REM What it does:
REM   1. loads KEY=VALUE lines from %HUB%\.env into the environment
REM   2. starts LiteLLM Proxy on http://127.0.0.1:4000 (localhost only!)
REM   3. clients connect to http://127.0.0.1:4000/v1 with master key
REM      from .env variable LITELLM_MASTER_KEY (OpenAI-compatible API)

setlocal EnableExtensions

set "HUB=%~dp0.."

if not exist "%HUB%\.env" (
  echo [AI Hub] ERROR: .env not found in "%HUB%".
  echo [AI Hub] Copy .env.example to .env and add provider keys.
  exit /b 1
)

REM Load KEY=VALUE lines from .env (skips comments via eol=#, empty lines are ignored)
for /f "usebackq eol=# tokens=1,* delims==" %%a in ("%HUB%\.env") do set "%%a=%%b"

if "%LITELLM_MASTER_KEY%"=="" (
  echo [AI Hub] ERROR: LITELLM_MASTER_KEY is empty in .env.
  echo [AI Hub] Generate one: python -c "import secrets; print('sk-hub-' + secrets.token_hex(32))"
  exit /b 1
)

REM Defaults for local models if not set in .env

REM Route cloud APIs through the local VPN client proxy if it is running (Happ
REM listens on 127.0.0.1:10809). Xray splits traffic by domain: only domains in
REM the profile proxy rule (e.g. googleapis.com for Gemini) exit via VPN, all
REM other providers stay direct. With the VPN off the gateway runs fully direct
REM (geo-restricted models like Gemini return location errors then).
REM Loopback endpoints are excluded via NO_PROXY. Checked at gateway start:
REM if the VPN client is closed later, restart this script (proxy state is read once).
netstat -an | findstr /C:":10809 " | findstr /C:"LISTEN" >nul
if not errorlevel 1 (
  set "HTTPS_PROXY=http://127.0.0.1:10809"
  set "HTTP_PROXY=http://127.0.0.1:10809"
  set "NO_PROXY=127.0.0.1,localhost"
  echo [AI Hub] Proxy   : ON  - cloud APIs via local VPN client ^(127.0.0.1:10809^)
) else (
  echo [AI Hub] Proxy   : OFF - direct connections only
)

REM Keep NO_PROXY simple. httpx inside LiteLLM does not understand bracketed
REM IPv6 entries such as [::1] and crashes at startup with
REM "httpx.InvalidURL: Invalid port: ':1]'". On this PC the environment can
REM carry NO_PROXY and no_proxy as two separate entries (DSH sets both), and
REM cmd cannot reliably replace both, so the sanitising is done inside Python
REM before LiteLLM is imported (see the launch line at the bottom).

REM Locate Python. The pip console-script litellm.exe is blocked by Windows
REM Smart App Control on this PC, so start the proxy through the Python module.
set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"

REM Launch-time fixes live in tools/gateway/boot.py (see its docstring):
REM   * alias Prisma._Prisma__engine, which LiteLLM 1.108.20 expects but
REM     prisma-client-py 0.15.0 exposes only as the _engine property;
REM   * keep the Prisma query-engine console window hidden (no window flashes);
REM   * log the signal that starts a graceful shutdown.
REM All are applied before litellm.proxy.proxy_cli is imported.
REM PYTHONPATH lets the proxy import tools.gateway.dlp_hook (DLP guardrail)
cd /d "%HUB%"
set "PYTHONPATH=%HUB%"
set "PYTHONUTF8=1"

echo [AI Hub] Gateway : http://127.0.0.1:4000/v1  (OpenAI-compatible)
echo [AI Hub] Auth    : master key from .env (LITELLM_MASTER_KEY)
echo [AI Hub] DLP     : actual state in guardrail banner below (dictionary may be PAUSED)
echo [AI Hub] Stop    : Ctrl+C
"%PYTHON%" -u -c "import os,runpy; os.environ['NO_PROXY']='127.0.0.1,localhost'; os.environ['no_proxy']='127.0.0.1,localhost'; from tools.gateway import boot; boot.main(); runpy.run_module('litellm.proxy.proxy_cli', run_name='__main__')" --config "%HUB%\config\models.yaml" --host 127.0.0.1 --port 4000
