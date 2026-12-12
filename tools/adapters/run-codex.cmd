@echo off
rem AI Hub adapter: run Codex CLI. Launch FROM the project directory (context = AGENTS.md).
rem ASCII-only on purpose: cmd misparses UTF-8 Cyrillic in batch files.
where codex >nul 2>nul
if errorlevel 1 (
  echo AI Hub: codex CLI not found. See tools\adapters\README.md
  exit /b 1
)
echo AI Hub: starting Codex in %CD% - context: AGENTS.md
codex %*
