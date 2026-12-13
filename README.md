# AI-Hub

AI-хаб: единое место, где живут правила для ИИ-агентов, карточки задач, планы,
знания, конфигурация и инструменты. Поверх хаба работают три части: рабочая панель
DeepSeek Harness, ИИ-офис и сами настройки Harness. Вместе это один продукт.

Репозиторий содержит общий слой продукта: код, правила, шаблоны и документацию.
Личный слой — задачи, планы, знания, паспорта проектов, настройки устройства и
журналы — остаётся на ПК владельца экземпляра и в Git не входит. В общем слое нет
секретов, ключей и личных файлов.

## Что внутри

| Часть | Каталог | Что это |
|-------|---------|---------|
| Хаб | корень репозитория | стандарт для агентов, задачи, планы, знания, конфигурация, `tools/`, `tests/` |
| Рабочая панель | `plugins/` | плагины DeepSeek Harness: балансы, задачи, правая панель, контекст, продолжение чата |
| ИИ-офис | `integrations/habblaud/` | наблюдение: роли, задачи, планы и события хаба; задачи ведут в Harness |
| Профиль Harness | `harness/desktop/` | настройки профиля `desktop` для DeepSeek Harness |
| Бренд | `config/branding.example.json` | название продукта: по умолчанию AI-Hub, установщик `-Brand` фиксирует имя экземпляра в личном `config/branding.json` |
| Первый запуск | `bootstrap/`, `docs/INSTALL.md` | пошаговая установка и готовый промт первому агенту |
| Обновление | `bootstrap/PROMPT-UPDATE.md`, `docs/UPDATE.md` | как получить новую версию |
| Резервные копии | `docs/BACKUP-AND-RESTORE.md`, `tools/backup.py` | копия всех четырёх частей |

Границы частей и схема доверия — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), правила работы
с задачами — [docs/AGENT_PROTOCOL.md](docs/AGENT_PROTOCOL.md).

## Быстрый старт

```powershell
git clone https://github.com/lex-excel/ai-hub.git ai-hub
cd ai-hub
powershell -ExecutionPolicy Bypass -File scripts\setup-home.ps1
notepad .env                                  # ключи поставщиков — только у себя
python tools\hub.py doctor                    # самопроверка
python -m unittest discover -s tests -t tests # тесты
```

Дальше — [bootstrap/START-HERE.md](bootstrap/START-HERE.md): там же готовый промт для
первого запуска с агентом (баланс DeepSeek, установка Harness, путь бэкапов, `doctor`).

## Требования

- Windows 10/11 (хаб работает и на Linux/macOS, установщик — PowerShell).
- Python 3.10+ в `PATH`.
- Git.
- Node.js 22.12+ — для ИИ-офиса (сборка и запуск).
- DeepSeek Harness — рабочая панель и профиль `desktop`.

## Безопасность

- `.env`, `storage/`, `backups/`, `node_modules/` в Git не попадают (`.gitignore`).
- Секреты вводятся на месте, в чат и в задачи не переносятся.
- Уровни данных и правила внешней передачи — [security/DATA_CLASSIFICATION.md](security/DATA_CLASSIFICATION.md)
  и [docs/SECURITY.md](docs/SECURITY.md).
- Перед публикацией изменений проверьте, что в индекс не попали личные файлы:
  `git status --short`.

## Версия и обновления

- Текущая версия — файл [VERSION](VERSION), правила — [docs/VERSIONING.md](docs/VERSIONING.md).
- История выпуска — [CHANGELOG.md](CHANGELOG.md).
- Проверка обновлений: `python tools\version.py check` (результат пишется в
  `storage/version.json`, его читает рабочая панель и показывает метку обновления).
- Репозиторий обновлений задан в `config/version.json`.

## Документация

- [bootstrap/START-HERE.md](bootstrap/START-HERE.md) — с чего начать.
- [docs/INSTALL.md](docs/INSTALL.md) — установка и первичная настройка.
- [docs/UPDATE.md](docs/UPDATE.md) — обновление экземпляра.
- [docs/BACKUP-AND-RESTORE.md](docs/BACKUP-AND-RESTORE.md) — резервные копии и восстановление.
- [docs/WORKFLOW.md](docs/WORKFLOW.md) — цикл работы кондуктора.
- [Приёмка и закрытие задач](docs/DELEGATION.md#гейт-закрытия): проверка результата,
  доказательства для инфраструктуры и отдельное ревью важных изменений.
- [docs/AGENT_PROTOCOL.md](docs/AGENT_PROTOCOL.md) — протокол задач и статусы.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — текущие схемы, границы доверия и отложенные возможности.
- [Рабочая панель Harness](plugins/balances-panel/docs/DETAIL.md) — вкладки, данные и диагностика.
- [Креативное производство](docs/CREATIVE_PRODUCTION.md) — Креатор и медианавыки.
- [Проверка документации и регулярный контроль](docs/DOCUMENTATION-CHECKS.md) — как сверить её с кодом.
- [tools/adapters/README.md](tools/adapters/README.md) — подключение клиентов-агентов.

## Лицензия

Проект распространяется по лицензии MIT — полный текст в [LICENSE](LICENSE).
Copyright (c) 2026 AI-Hub contributors. Код можно использовать, изменять и
передавать, сохраняя текст лицензии; гарантий не предоставляется.
