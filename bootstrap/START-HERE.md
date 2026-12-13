# С чего начать

Этот каталог — первая точка входа для того, кто получил доступ к репозиторию и разворачивает
AI-Hub на своём ПК. Ниже — короткий порядок; подробности в [docs/INSTALL.md](../docs/INSTALL.md).

Дальше по шагам понадобится агент: готовые промты лежат рядом, в
[PROMPT-FIRST-RUN.md](PROMPT-FIRST-RUN.md) и [PROMPT-UPDATE.md](PROMPT-UPDATE.md).

## 1. Установить Git, Python и Node.js

```powershell
winget install -e --id Git.Git
winget install -e --id Python.Python.3.12
winget install -e --id OpenJS.NodeJS.LTS
```

Python и Git должны быть в `PATH`. Node.js нужен для ИИ-офиса.

## 2. Получить репозиторий

```powershell
git clone https://github.com/lex-excel/ai-hub.git ai-hub
cd ai-hub
```

При первом обращении к закрытому репозиторию Git попросит вход в GitHub — войдите своей
учётной записью, которой владелец репозитория выдал доступ. Пароль в чат и в файлы не
пишите, вход выполняет сам Git. У публичного репозитория этот шаг не нужен.

На другом ПК используйте новый клон и собственные настройки. GitHub не переносит
карточки, планы, журналы, ключи или историю работы другого экземпляра.
См. [порядок отдельной установки](../docs/INSTALL.md#отдельный-пк-отдельная-история).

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
