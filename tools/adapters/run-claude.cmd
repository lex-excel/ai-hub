@echo off
rem AI Hub adapter: run Claude Code. Launch FROM the project directory (context = CLAUDE.md -> AGENTS.md).
rem ASCII-only on purpose: cmd misparses UTF-8 Cyrillic in batch files.
where claude >nul 2>nul
if errorlevel 1 (
  echo AI Hub: claude CLI not found. See tools\adapters\README.md
  exit /b 1
)
echo AI Hub: starting Claude Code in %CD% - context: CLAUDE.md
claude %*
