#!/usr/bin/env bash
# Адаптер запуска OpenCode (Git Bash / WSL). Запускать ИЗ каталога проекта.
command -v opencode >/dev/null 2>&1 || { echo "[AI Hub] opencode CLI не найден. Установка: tools/adapters/README.md"; exit 1; }
echo "[AI Hub] Запуск OpenCode в $PWD (контекст: AGENTS.md)"
exec opencode "$@"
