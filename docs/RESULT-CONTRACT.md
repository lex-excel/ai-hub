# RESULT-CONTRACT.md — контракт результата исполнителя

Исполнитель возвращает не прозу, а JSON-файл. Это позволяет принять работу
детерминированно: `tools/accept.py` проверяет поля, тесты, diff и границы.

## Схема

```json
{
  "task": "T-0040",
  "executor": "codex",
  "base_rev": "3bf2887",
  "diff": "changes.diff",
  "files_changed": ["tools/example.py", "tests/test_task_intake.py"],
  "tests": [
    {"cmd": "python -m unittest discover -s tests -t tests -p test_task_intake.py", "exit": 0, "log": "tests.log"}
  ],
  "unverified": [],
  "cost": {"money": 0.42, "currency": "USD", "codex_window": 12}
}
```

## Поля

| Поле | Тип | Проверка |
|------|-----|----------|
| `task` | строка `T-XXXX` | формат |
| `executor` | непустая строка | кто выполнял |
| `base_rev` | строка | от какой версии diff; пусто — предупреждение |
| `diff` | путь к unified diff | существует, непуст, меняет ровно `files_changed` |
| `files_changed` | непустой список | совпадает с файлами в diff; входит в согласованный `--scope` |
| `tests` | непустой список | у каждого `cmd`, целый `exit` (должен быть 0), существующий `log` |
| `unverified` | список | пуст или явно принят `--accept-unverified` |
| `cost` | объект | `money` число, `currency` строка, `codex_window` для подписки |

Пути в `diff`, `files_changed` и `log` — относительно каталога контракта или
абсолютные. Для `--rerun` нужна чистая копия: `--workspace <путь>`.

## Приёмка

```bash
python tools/accept.py artifacts/T-0040/result.json --scope tools/ tests/
python tools/accept.py artifacts/T-0040/result.json --rerun --workspace <чистая копия>
```

Код 0 — принято, 3 — отклонено. Отклонение печатает причины; предупреждения не
блокируют, но должны быть в «Результате» карточки.

## Правила

1. Один контракт — одна подзадача. Не смешивать несколько несвязанных работ.
2. `unverified` честный: лучше признать непроверенное, чем выдать желаемое.
3. `cost` заполняется даже для подписки (`money: 0`, `codex_window` — проценты).
4. Секреты и содержимое промптов в контракт не попадают.
5. Контракт хранится рядом с артефактами задачи: `artifacts/<T-XXXX>/...`.
   Каталог `artifacts/` — runtime и в Git не входит, если не решено иначе.
