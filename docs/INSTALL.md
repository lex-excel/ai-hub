# Установка AI-Hub

Подробный порядок развёртывания экземпляра на своём ПК. Короткая версия —
[bootstrap/START-HERE.md](../bootstrap/START-HERE.md); промт для агента —
[bootstrap/PROMPT-FIRST-RUN.md](../bootstrap/PROMPT-FIRST-RUN.md); мастер знакомства —
[ONBOARDING.md](ONBOARDING.md).

## Что нужно

| Компонент | Зачем | Версия |
|-----------|-------|--------|
| Windows 10/11 | установщик и планировщик задач на PowerShell | — |
| Python | CLI хаба, тесты, проверка версии | 3.10+ в `PATH` |
| Git | получение версии и история экземпляра | любая актуальная |
| Node.js | ИИ-офис (сборка и запуск) | 22.12+ |
| DeepSeek Harness | рабочая панель и профиль `desktop` | актуальная версия приложения |

Хаб работает и на Linux/macOS (`scripts/setup.sh`), но профиль Harness и офис в этой
поставке рассчитаны на Windows.

## 1. Получить репозиторий

```powershell
git clone https://github.com/lex-excel/ai-hub.git ai-hub
cd ai-hub
```

У публичного репозитория доступ не нужен. Если репозиторий закрыт, доступ выдаёт его
владелец; вход в GitHub выполняет Git при первом обращении. Пароль и токен не вводите в
чат, не записывайте в задачи и не коммитьте.

## 2. Установщик

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-home.ps1
```

Скрипт идемпотентен, ничего не перезаписывает без нужды и делает по порядку:

1. проверяет Python, Git, Node.js и наличие ключевых каталогов хаба;
2. создаёт `.env` из `.env.example`, если файла ещё нет (ключи вписывает владелец);
3. записывает название бренда в `config/branding.json` — по умолчанию `AI-Hub`, своё имя
   задаётся ключом `-Brand` (см. ниже);
4. приводит пользовательские файлы инструкций установленных клиентов к стандарту хаба
   (`python tools\client_instructions.py --apply`, D-036): в них появляется блок, который
   направляет агента к `AGENTS.md` хаба;
5. готовит служебные каталоги (они вне Git); рабочие копии задаются отдельно в `config/backup.json`;
6. если найден DeepSeek Harness — устанавливает профиль `desktop` и плагины панели
   (см. шаг 4);
7. передаёт `-BackupRoot` мастеру первой настройки, если мастер включён; это
   не замена настройке штатных снимков через `tools/backup.py setup`;
8. запускает мастер первой настройки `tools\onboard.py` (см. шаг 2.1);
9. запускает `python tools\hub.py doctor` — самопроверку.

Шаги можно запускать по отдельности: мастер — `-NoOnboard`, профиль — `-InstallProfile`,
самопроверка — `-NoDoctor`. Другой профиль DSH — `-Profile <имя>`; остальные
найденные профили скрипт показывает, но не трогает.

## 2.1. Мастер первой настройки

Мастер спрашивает имя, язык, детализацию ответов, название пространства, каталоги
с проектами и каталог копий, находит проекты и заводит им паспорта
`projects/<slug>/PROJECT.md`. Все ответы сохраняются только в личном слое
(`storage/onboarding.json`, `knowledge/facts/owner-profile.md`,
`config/branding.json`). Полное описание — [ONBOARDING.md](ONBOARDING.md).

```powershell
python tools\onboard.py            # диалог
python tools\onboard.py --yes      # значения по умолчанию
python tools\onboard.py --check    # проверить, что уже настроено
```

Повторный запуск ничего не меняет; паспорта с правками пользователя не
перезаписываются. Секреты мастер не читает: из `.env` ему нужны только имена.

**Бренд экземпляра.** Название продукта хранится в `config/branding.json`: оно попадает в
шапку офиса, панели «Задачи»/«Планы», мета-описание страницы и раздел «О программе». Имя
задаётся один раз при установке (без интерактива, ключом) — по умолчанию `AI-Hub`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-home.ps1 -Brand "Моя компания"
```

Повторный запуск без `-Brand` сохраняет уже заданное имя. Офис читает файл при выдаче
страницы через `HABBLAUD_AI_HUB`, поэтому после смены имени достаточно обновить вкладку
офиса; при необходимости перезапустите его по
[README-united.md](../integrations/habblaud/README-united.md).

Полезные ключи:

```powershell
-File scripts\setup-home.ps1 -InstallProfile      # только профиль Harness и плагины
-File scripts\setup-home.ps1 -NoDoctor            # без самопроверки
-File scripts\setup-home.ps1 -BackupRoot "<путь>" # сразу задать каталог копий
-File scripts\setup-home.ps1 -Brand "<название>"  # имя бренда экземпляра (по умолчанию AI-Hub)
```

## 3. Ключи в `.env`

```powershell
notepad .env
```

Минимум для работы чата и проверки баланса — ключ DeepSeek; остальные поставщики
подключаются по необходимости. Имена переменных описаны в `.env.example`,
порядок маршрутизации моделей — в [config/routing.yaml](../config/routing.yaml) и
[MODEL_ROUTING.md](MODEL_ROUTING.md).

Проверка баланса:

```powershell
py -3 -B scripts\balance.py
```

Если баланс нулевой, платные шаги не запускайте: сначала пополните счёт в кабинете
поставщика.

## 4. Профиль DeepSeek Harness и панель

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-home.ps1 -InstallProfile
```

Что делает шаг:

1. копирует `plugins/<плагин>` в `%USERPROFILE%\.dsh\local-plugins\<плагин>`;
2. копирует `harness/desktop/{package.json,cordis.yml,cordis.patch.yml,pnpm-workspace.yaml}`
   в `%USERPROFILE%\.dsh\profiles\desktop`;
3. если нашлась утилита `pnpm` (в `PATH` или внутри установленного Harness) — выполняет
   установку зависимостей профиля; если не нашлась, печатает, что сделать вручную.

Ссылки на плагины в `package.json` профиля относительные
(`link:../../local-plugins/<плагин>`), поэтому профиль переносится на другой ПК без правки
путей.

После перезапуска Harness выберите рабочую папку с хабом. В шапке появится версия
продукта, в панели — задачи, планы, балансы и метка обновления. Если панели нет,
проверьте:

```powershell
python tools\hub.py doctor
Get-Content "$env:USERPROFILE\.dsh\profiles\desktop\package.json"
```

## 5. ИИ-офис

Офис лежит в `integrations/habblaud`. Данные офиса создаются на месте и в репозиторий
не входят. Офис показывает состояние и историю. Для постановки и ведения задач используйте рабочую панель Harness; терминала и запуска сессий в офисе нет.

```powershell
Push-Location integrations\habblaud\app
npm ci
npm run build
Pop-Location
powershell -File integrations\habblaud\start.ps1
```

Если сборка не нужна, офис можно не запускать: хаб, панель и задачи работают без него.
Подробности запуска — `integrations/habblaud/README-united.md`.

## 6. Резервные копии

Настройте отдельный доверенный локальный диск один раз:

```powershell
python tools\backup.py setup --dest "<каталог копий вне проекта>"
python tools\backup.py run
python tools\backup.py check --deep
```

Если `config/backup.json` уже есть, не перезаписывайте его при обновлении.
Для ежедневного расписания используйте `scripts\install-backup-task.ps1`.
Личный ZIP и отдельный ZIP ключей берут назначение из той же настройки.
Полный путь восстановления и отличие от публичного пакета:
[BACKUP-AND-RESTORE.md](BACKUP-AND-RESTORE.md).

## 7. Проверка обновлений

```powershell
python tools\version.py check
```

Результат пишется в `storage/version.json`, его читает панель. Для регулярной проверки
раз в 6 часов:

```powershell
powershell -File scripts\setup-home.ps1 -ScheduleVersionCheck
```

## 8. Итоговые проверки

```powershell
python tools\hub.py doctor
python tools\hub.py doctor --deep
python tools\onboard.py --check
python -m unittest discover -s tests -t tests
python tools\version.py show
```

Ожидаемо: `doctor` без ошибок, первая настройка — «ok», тесты зелёные, версия
совпадает с `VERSION` и видна в панели.

## Если что-то не работает

- **`python` не найден** — установите Python 3.12 и перезапустите терминал; проверьте
  `py -3 -V` и `python -V`.
- **`doctor` ругается на `.env`** — файла нет или он пуст: скопируйте `.env.example`
  в `.env` и впишите ключи.
- **Панели нет в Harness** — профиль не установлен или не установлены зависимости:
  повторите `-InstallProfile`, перезапустите Harness, посмотрите `package.json` профиля.
- **Офис не собирается** — проверьте Node.js 22.12+ и выполните `npm ci` в
  `integrations/habblaud/app`.
- **`version.py check` пишет «не удалось проверить»** — нет доступа к репозиторию или
  не настроен вход Git; метка обновления в панели появится после успешной проверки.
- **Личные файлы попали в индекс Git** — уберите их из индекса и проверьте `.gitignore`;
  подробности в разделе «Безопасность» [README.md](../README.md).

## 9. Личные настройки устройства

Часть конфигов описывает именно это устройство и этого владельца, поэтому в Git их нет,
а в репозитории лежат только образцы `*.example.*`. Рабочие файлы создаются на месте:

| Файл | Как появляется | Образец |
|---|---|---|
| `config/branding.json` | установщик `setup-home.ps1` (ключ `-Brand`) | `config/branding.example.json` |
| `config/backup.json` | `python tools\backup.py setup --dest "<каталог копий>"` | `config/backup.example.json` |
| `config/subscriptions.yaml` | вручную: свои оплаченные подписки | `config/subscriptions.example.yaml` |
| `config/budget.yaml` | вручную или не создавать — тогда лимит 1000 ₽ по умолчанию | `config/budget.example.yaml` |
| `.env` | установщик копирует из `.env.example` | `.env.example` |

Эти файлы перечислены в `.gitignore`: правка личных значений не делает рабочее дерево
грязным и не попадёт в коммит. Проверить, что в общем слое не осталось личных путей и
секретов: `python scripts\check-layers.py`.

## Чего в поставке нет

Секретов (`.env`), рабочего состояния (`storage/`, `backups/`), задач, планов, знаний и
проектов другого экземпляра, журналов и личных настроек устройства (см. раздел 9). Всё
это создаётся на месте и остаётся у владельца экземпляра.
