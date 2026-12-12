# Проекты

`projects/` — личный слой: паспорта проектов, которые агент ведёт на этом
устройстве. В общем репозитории остаётся только шаблон `_TEMPLATE/`; каталоги
`projects/<имя>/` в Git не попадают (`.gitignore`, T-0175).

## Подключить проект

```powershell
python tools\hub.py setup                    # автопоиск и паспорта
python tools\hub.py project new myproj       # вручную из шаблона
python tools\hub.py project list             # что уже подключено
```

`project new` копирует `_TEMPLATE/` и подставляет имя. Рабочая папка указывается
в `PROJECT.md` в обратных кавычках — её читает панель и проверяет
`python tools\hub.py doctor --deep`.
