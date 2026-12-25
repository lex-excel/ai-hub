# Обновление экземпляра AI-Hub

Коротко: сделать копию, получить новую версию, обновить профиль Harness, прогнать
`doctor`, перезапустить клиент. Промт для агента —
[bootstrap/PROMPT-UPDATE.md](../bootstrap/PROMPT-UPDATE.md).

## Когда обновляться

- В рабочей панели появилась метка обновления (жёлтый номер версии).
- `python tools\version.py check` показал более новую версию.
- Владелец репозитория сообщил о выпуске.

Версия и правила — [VERSIONING.md](VERSIONING.md), история — [CHANGELOG.md](../CHANGELOG.md).

## Порядок

### 1. Копия перед обновлением

```powershell
powershell -File scripts\backup-home.ps1
```

Без успешной копии не обновляйтесь: восстановление из копии — единственный быстрый путь
назад, если что-то пойдёт не так.

### 2. Проверить состояние

```powershell
git status --short
python tools\version.py show
git tag --list "v*" --sort=-v:refname | Select-Object -First 5
```

Локальные правки в отслеживаемых файлах мешают `git pull`. Если правки свои и нужные —
закоммитьте их в локальную ветку; если это мусор — уберите.

### 3. Получить новую версию

```powershell
git fetch --tags
git pull --ff-only
```

`--ff-only` не создаёт лишних слияний и падает, если истории разошлись: тогда разберитесь
с расхождением вручную.

### 4. Обновить профиль и панель

```powershell
powershell -File scripts\update-home.ps1
```

Скрипт повторяет шаги установщика для меняющихся частей: копирует `plugins/` в
`%USERPROFILE%\.dsh\local-plugins`, обновляет недостающие файлы профиля `desktop`,
дополняет живой `package.json` недостающими зависимостями и бандлами эталона
`harness/desktop/package.json` (личные записи сохраняются), при возможности
переустанавливает зависимости профиля и проверяет `node_modules/@local`, затем
запускает `doctor`.

Отдельно, если нужно:

```powershell
powershell -File scripts\setup-home.ps1 -InstallProfile
```

### 5. Проверить

```powershell
python tools\hub.py doctor
python -m unittest discover -s tests -t tests
python tools\version.py check
```

Перезапустите DeepSeek Harness и офис. В панели версия должна совпасть с `VERSION`,
метка обновления — исчезнуть.

### 6. Если обновление не удалось

```powershell
git reset --hard <предыдущий-тег>
powershell -File scripts\setup-home.ps1 -InstallProfile
```

Затем восстановите данные из копии по [BACKUP-AND-RESTORE.md](BACKUP-AND-RESTORE.md) и
опишите причину: агент зафиксирует её в карточке задачи.

## Что важно знать

- Обновляются файлы хаба и профиль Harness. Ваши задачи, планы, знания и `.env` не
  перезаписываются: они либо в `.gitignore`, либо в вашей ветке.
- Новый плагин из эталона подключается сам: установщик дополняет `package.json`
  зависимостью и бандлом, сохраняя личные записи и плагины вне эталона. Пропущенные
  подключения и расхождения плагинов показывает `python tools\harness_profile.py check`
  и `doctor`; экспорт профиля — `scripts\export-harness-profile.ps1`.
- Если в новой версии изменилась структура данных (мажорное обновление, см.
  [VERSIONING.md](VERSIONING.md)), в `CHANGELOG.md` будет раздел «Обновление» с шагами
  ручного переноса.
- ИИ-офис обновляется вместе с репозиторием; после обновления его нужно пересобрать:
  `npm ci && npm run build` в `integrations/habblaud/app`.
- Название бренда экземпляра живёт в `config/branding.json`. Если вы давали своё имя
  (`setup-home.ps1 -Brand`), `git pull` может отказаться из-за локальной правки этого файла:
  запомните имя, выполните `git checkout -- config/branding.json`, обновитесь и снова
  запустите `setup-home.ps1 -Brand "<имя>"`. Без правок имя остаётся `AI-Hub`.
