@echo off
REM DeepSeek balance check (AI-Hub). ASCII-only per project rule.
setlocal
set "HUB=%~dp0.."
python -I "%HUB%\scripts\balance.py"
pause
