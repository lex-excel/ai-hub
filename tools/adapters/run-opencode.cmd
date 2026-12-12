@echo off
rem AI Hub adapter: run OpenCode. Launch FROM the project directory (context = AGENTS.md).
rem ASCII-only on purpose: cmd misparses UTF-8 Cyrillic in batch files.
where opencode >nul 2>nul
if errorlevel 1 (
  echo AI Hub: opencode CLI not found. See tools\adapters\README.md
  exit /b 1
)
echo AI Hub: starting OpenCode in %CD% - context: AGENTS.md
opencode %*
