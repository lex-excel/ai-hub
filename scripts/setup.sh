#!/usr/bin/env bash
# Local AI Hub — установка/проверка окружения (Git Bash / WSL / Linux).
# Использование: bash scripts/setup.sh
set -e
HUB="$(cd "$(dirname "$0")/.." && pwd)"
echo "AI Hub setup: $HUB"

command -v python >/dev/null 2>&1 && echo "  OK  Python: $(python --version)" \
  || echo "  !!  Python не найден (нужен 3.10+): https://www.python.org"
command -v git >/dev/null 2>&1 && echo "  OK  Git: $(git --version)" \
  || echo "  !!  Git не найден: https://git-scm.com"

for d in agents config docs knowledge plans projects security skills storage tasks tools backups; do
  mkdir -p "$HUB/$d"
done
echo "  OK  Структура каталогов на месте"

if [ ! -f "$HUB/.env" ]; then
  cp "$HUB/.env.example" "$HUB/.env"
  echo "  OK  Создан .env — впишите ключи поставщиков"
else
  echo "  OK  .env уже существует"
fi

if [ ! -d "$HUB/.git" ]; then
  git -C "$HUB" init -b main
  echo "  OK  Git-репозиторий инициализирован"
else
  echo "  OK  Git-репозиторий уже инициализирован"
fi

python "$HUB/tools/hub.py" doctor --core

# Мастер первой настройки (T-0174): знакомство и подключение проектов.
# Без терминала принимает значения по умолчанию; повторный запуск ничего не меняет.
if [ -f "$HUB/tools/onboard.py" ]; then
  python "$HUB/tools/onboard.py" || echo "  ~   мастер первой настройки не завершён — повторите: python tools/onboard.py"
fi

echo ""
echo "Core ready: API keys and external AI clients are optional."
