# С чего начать

Этот каталог — первая точка входа для того, кто получил доступ к репозиторию и разворачивает
AI-Hub на своём ПК. Ниже — короткий порядок; подробности в [docs/INSTALL.md](../docs/INSTALL.md).

Дальше по шагам понадобится агент: готовые промты лежат рядом, в
[PROMPT-FIRST-RUN.md](PROMPT-FIRST-RUN.md) и [PROMPT-UPDATE.md](PROMPT-UPDATE.md).

## 1. Выбрать комплектацию и агента

- **Core:** хаб, Codex, рабочая панель Harness и локальные задания. Офис не собирается и не запускается.
- **Office:** то же плюс локальный ИИ-офис для наблюдения. Для сборки нужны Node.js 22.12+ и npm.

Если агент с доступом к новому ПК уже открыт, скопируйте
[промпт первого запуска](PROMPT-FIRST-RUN.md): он проведёт по обоим режимам.
Если агента нет, установите один клиент: [Codex для Windows](https://github.com/openai/codex)
или [официальный DeepSeek Harness Desktop](https://github.com/deepseek-ai/deepseek-harness/releases).
Codex CLI поддерживает [вход через ChatGPT](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan);
при необходимости войдите в открывшемся окне браузера. Ключ для этого входа не нужен.
Для ручной установки продолжайте со следующего шага.

## 2. Получить опубликованную версию

    git clone https://github.com/lex-excel/ai-hub.git ai-hub
    cd ai-hub

Используйте [опубликованный тег](https://github.com/lex-excel/ai-hub/tags), если нужна
точная версия. Для приватного репозитория Git сам запросит доступ. GitHub
не переносит ключи, задачи, планы и историю работы другого ПК. Подробнее:
[отдельный экземпляр](../docs/INSTALL.md#отдельный-пк-отдельная-история).

Просмотреть шаги без установки (из новой папки):

    powershell -NoProfile -File scripts/first-run-plan.ps1 -Mode Core
    powershell -NoProfile -File scripts/first-run-plan.ps1 -Mode Office

На Windows PowerShell используйте разрешённый в вашей организации способ запуска
проверенного скрипта. Если локальные правила разрешают, параметр ExecutionPolicy
можно задать только для этого процесса, не изменяя общую политику Windows.

## 3. Прогнать установщик

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-home.ps1
```

Установщик идемпотентен: проверяет окружение, создаёт `.env` из `.env.example`, готовит
профиль DeepSeek Harness и каталог бэкапов, запускает мастер первой настройки и
самопроверку `doctor`. Повторный запуск ничего не ломает. Название офиса и продукта
задаётся ключом `-Brand "Название"` и хранится в личном `config/branding.json` (образец —
`config/branding.example.json`); по умолчанию — AI-Hub.

## 3.1. Мастер знакомства

Внутри установщика (или отдельно `python tools\onboard.py`) мастер спрашивает имя,
язык, чем вы занимаетесь, каталоги с проектами и куда складывать копии. Он находит
проекты и заводит им паспорта в `projects/`, чтобы задачи сразу привязывались к
проекту. Ответы сохраняются только на этом ПК, в личном слое; секреты мастер не
читает. Подробности и неинтерактивный режим — [docs/ONBOARDING.md](../docs/ONBOARDING.md).

## 4. Заполнить `.env` своими ключами

```powershell
notepad .env
```

Нужен как минимум ключ DeepSeek — от него зависит чат и проверка баланса. Остальные
поставщики подключайте по необходимости. Значения ключей никуда не пересылайте: ни в чат,
ни в задачи, ни в коммиты.

## 5. Установить DeepSeek Harness и включить панель

Установите DeepSeek Harness, затем перенесите профиль `desktop` и плагины панели:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-home.ps1 -InstallProfile
```

Перезапустите Harness, выберите рабочую папку с хабом — в шапке появится версия продукта,
а в панели — задачи, балансы и метка доступного обновления.

## 6. Задать путь резервных копий

Скажите агенту, куда складывать копии, либо сделайте это сами:

```powershell
python tools\backup.py setup --dest "<локальный каталог вне проекта>"
python tools\backup.py run
python tools\backup.py check --deep
```

Если настроенный `config/backup.json` уже есть, не перезаписывайте его.
Копия включает настроенные части продукта. Регламент и восстановление —
[docs/BACKUP-AND-RESTORE.md](../docs/BACKUP-AND-RESTORE.md).

## 7. Отдать агенту первый промт

Откройте [PROMPT-FIRST-RUN.md](PROMPT-FIRST-RUN.md), скопируйте блок целиком и отправьте
первым сообщением агенту в DeepSeek Harness. Агент сам пройдёт проверки: баланс DeepSeek,
Harness, путь бэкапов, `doctor`.

## Проверка, что всё на месте

```powershell
python tools\hub.py doctor
python -m unittest discover -s tests -t tests
python tools\version.py check
```

`doctor` не должен показывать ошибок, тесты — падать, `version.py check` — находить
текущий выпуск в репозитории обновлений.
