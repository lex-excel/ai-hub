# Установка AI-Hub

Подробный порядок развёртывания экземпляра на своём ПК. Короткая версия —
[bootstrap/START-HERE.md](../bootstrap/START-HERE.md); промт для агента —
[bootstrap/PROMPT-FIRST-RUN.md](../bootstrap/PROMPT-FIRST-RUN.md).

## Что нужно

| Компонент | Зачем | Версия |
|-----------|-------|--------|
| Windows 10/11 | установщик и планировщик задач на PowerShell | — |
| Python | CLI хаба, тесты, проверка версии | 3.10+ (`python` или `py -3`) |
| Git | получение версии и история экземпляра | любая актуальная |
| Node.js и npm (только Office) | ИИ-офис (сборка и запуск) | 22.12+ |
| ИИ-клиент (опционально) | исполнение ИИ-задач | выбранный доступный клиент |

Core включает Python CLI и независимую веб-панель: API-ключи, Codex, Harness и Node.js не требуются.

Хаб работает и на Linux/macOS (`scripts/setup.sh`), но профиль Harness и офис в этой
поставке рассчитаны на Windows.

## 1. Получить репозиторий

```powershell
git clone https://github.com/lex-excel/ai-hub.git ai-hub
cd ai-hub
```

Доступ выдаёт владелец репозитория. Вход в GitHub выполняет Git при первом обращении;
пароль и токен не вводите в чат, не записывайте в задачи и не коммитьте.

## 2. Установщик

```powershell
powershell -File scripts\setup-home.ps1 -SkipHarness
```

Скрипт идемпотентен, ничего не перезаписывает без нужды и делает по порядку:

1. проверяет Python, Git и наличие ключевых каталогов хаба (Node.js только для Office);
2. создаёт `.env` из `.env.example`, если файла ещё нет (ключи вписывает владелец);
3. записывает название бренда в `config/branding.json` — по умолчанию `AI-Hub`, своё имя
   задаётся ключом `-Brand` (см. ниже);
4. проверяет пользовательские инструкции без записи (`python tools/client_instructions.py --check`);
   изменить глобальную привязку можно только явно для выбранного клиента;
5. создаёт каталоги `storage/`, `backups/` (в Git не попадают);
6. оставляет профиль Harness без изменений, если не выбран `-InstallProfile`;
7. запоминает путь резервных копий по умолчанию в `storage/backup-home.json`;
8. запускает `python tools/hub.py doctor --core` — самопроверку Core (при `-InstallProfile` стандартный doctor).

### Независимая веб-панель Core

```powershell
python -B integrations/web-panel/server.py --root . --port 8765
```

Откройте http://127.0.0.1:8765/; остановка Ctrl+C. Не нужно устанавливать
Node.js или клиент, если используется готовая сборка панели из репозитория.
См. [README панели](../integrations/web-panel/README.md).

### Глобальная привязка выбранного клиента

```powershell
python tools/client_instructions.py --check
powershell -File scripts/setup-home.ps1 -SkipHarness -LinkClient codex
```

Допустимые id: `dsh`, `codex`, `claude`, `opencode`, `cursor`.
Установка Core не перезаписывает клиентские инструкции. Для привязки другого хаба
обычный `-LinkClient` завершится отказом; только после явного решения владельца
можно добавить `-RebindClient` к одному выбранному клиенту.
Повреждённые или дублированные маркеры не исправляются автоматически даже при переназначении.

**Бренд экземпляра.** Название продукта хранится в `config/branding.json`: оно попадает в
шапку офиса, панели «Задачи»/«Планы», мета-описание страницы и раздел «О программе». Имя
задаётся один раз при установке (без интерактива, ключом) — по умолчанию `AI-Hub`:

```powershell
powershell -File scripts\setup-home.ps1 -Brand "Моя компания"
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

Для CLI и панели ключи не нужны. Платные API подключаются по необходимости. Имена переменных описаны в `.env.example`,
порядок маршрутизации моделей — в [config/routing.yaml](../config/routing.yaml) и
[MODEL_ROUTING.md](MODEL_ROUTING.md).

Проверка баланса:

```powershell
py -3 -B scripts\balance.py
```

Если баланс нулевой, платные шаги не запускайте: сначала пополните счёт в кабинете
поставщика.

## 4. Профиль DeepSeek Harness и панель (опционально)

```powershell
powershell -File scripts\setup-home.ps1 -InstallProfile
```

Что делает шаг:

1. копирует `plugins/<плагин>` в `%USERPROFILE%\.dsh\local-plugins\<плагин>`;
2. копирует `harness/desktop/{package.json,cordis.yml,cordis.patch.yml,pnpm-workspace.yaml}`
   в `%USERPROFILE%\.dsh\profiles\desktop` (существующие файлы не перезаписывает);
3. дополняет живой `package.json` недостающими зависимостями и бандлами из
   `harness/desktop/package.json` (`tools/harness_profile.py merge`): существующие и
   личные записи сохраняются, перед изменением создаётся резервная копия, без
   недостающих записей файл не переписывается;
4. если нашлась утилита `pnpm` (в `PATH` или внутри установленного Harness) — выполняет
   установку зависимостей профиля, затем проверяет состав профиля и каталоги
   `node_modules/@local` (`tools/harness_profile.py verify`); если `pnpm` не нашлась,
   печатает, что сделать вручную.

Ссылки на плагины в `package.json` профиля относительные
(`link:../../local-plugins/<плагин>`), поэтому профиль переносится на другой ПК без правки
путей. Личные настройки (`cordis.patch.yml`) и плагины, которых нет в эталоне,
сохраняются; автоматически подключаются только записи эталона.

После перезапуска Harness выберите рабочую папку с хабом. В шапке появится версия
продукта, в панели — задачи, планы, балансы и метка обновления. Если панели нет,
проверьте:

```powershell
python tools\hub.py doctor
python tools\harness_profile.py check
Get-Content "$env:USERPROFILE\.dsh\profiles\desktop\package.json"
```

`check` показывает недостающие зависимости/бандлы и расхождения файлов подключённых
локальных плагинов (без `node_modules` и локального `cordis.patch.yml`).

## 5. ИИ-офис

Офис лежит в `integrations/habblaud`. Данные офиса создаются на месте и в репозиторий
не входят.

```powershell
cd integrations\habblaud\app
npm ci
npm run build
cd ..\..
powershell -File integrations\habblaud\start.ps1
```

Если сборка не нужна, офис можно не запускать: хаб, панель и задачи работают без него.
Подробности запуска — `integrations/habblaud/README-united.md`.

## 6. Резервные копии

```powershell
powershell -File scripts\backup-home.ps1 -Root "<каталог копий>"
```

Копия включает все четыре части продукта, хранится десять последних снимков, старые
удаляются только после успешной новой. Регламент и восстановление —
[BACKUP-AND-RESTORE.md](BACKUP-AND-RESTORE.md).

Чтобы копия делалась ежедневно, поставьте задание Планировщика:

```powershell
powershell -File scripts\backup-home.ps1 -Root "<каталог копий>" -InstallTask
```

## 7. Проверка обновлений

```powershell
python tools\version.py check
```

Результат пишется в `storage/version.json`, его читает панель. Для регулярной проверки
раз в 6 часов после согласия владельца (сначала план без регистрации):

```powershell
powershell -File scripts/install-version-check-task.ps1 -PlanOnly
powershell -File scripts/setup-home.ps1 -SkipHarness -NoOnboard -ScheduleVersionCheck
```

## 8. Итоговые проверки

```powershell
python tools/hub.py doctor --core
python tools/hub.py doctor --deep
python -m unittest discover -s tests -t tests
python tools\version.py show
```

Ожидаемо: `doctor --core` без ошибок, тесты зелёные, версия совпадает с `VERSION` и видна
в панели. Полный `doctor --deep` дополнительно проверяет глобальные инструкции,
профиль Harness, данные и документацию; необязательные клиентские привязки проверяйте отдельно.

## Если что-то не работает

- **`python` не найден** — установите Python 3.12 и перезапустите терминал; проверьте
  `py -3 -V` и `python -V`. Установщик сам использует `py -3`, если `python` нет в `PATH`.
- **`doctor` ругается на `.env`** — если файл отсутствует, скопируйте `.env.example`
  в `.env`. Пустые значения ключей допустимы для Core.
- **Инструкции клиента не совпадают** — проверьте `--check`; не привязывайте
  другой активный экземпляр без согласия владельца.
- **Панели нет в Harness** — профиль не установлен или не установлены зависимости:
  повторите `-InstallProfile`, перезапустите Harness, посмотрите `package.json` профиля.
- **Офис не собирается** — проверьте Node.js 22.12+ и выполните `npm ci` в
  `integrations/habblaud/app`.
- **`version.py check` пишет «не удалось проверить»** — нет доступа к репозиторию или
  не настроен вход Git; метка обновления в панели появится после успешной проверки.
- **Личные файлы попали в индекс Git** — уберите их из индекса и проверьте `.gitignore`;
  подробности в разделе «Безопасность» [README.md](../README.md).

## Чего в поставке нет

Секретов (`.env`), рабочего состояния (`storage/`, `backups/`), задач и проектов другого
экземпляра, журналов и личных файлов. Всё это создаётся на месте и остаётся у владельца
экземпляра.
