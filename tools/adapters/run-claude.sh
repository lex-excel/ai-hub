#!/usr/bin/env bash
# Адаптер запуска Claude Code (Git Bash / WSL). Запускать ИЗ каталога проекта.
command -v claude >/dev/null 2>&1 || { echo "[AI Hub] claude CLI не найден. Установка: tools/adapters/README.md"; exit 1; }
echo "[AI Hub] Запуск Claude Code в $PWD (контекст: CLAUDE.md -> AGENTS.md)"
exec claude "$@"
