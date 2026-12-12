#!/usr/bin/env bash
# Адаптер запуска Codex CLI (Git Bash / WSL). Запускать ИЗ каталога проекта.
command -v codex >/dev/null 2>&1 || { echo "[AI Hub] codex CLI не найден. Установка: tools/adapters/README.md"; exit 1; }
echo "[AI Hub] Запуск Codex в $PWD (контекст: AGENTS.md)"
exec codex "$@"
