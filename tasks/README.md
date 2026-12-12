# Задачи

`tasks/` — личный слой: карточки задач этого экземпляра. В общем репозитории
остаётся только шаблон `_TEMPLATE.md`; сами карточки `T-XXXX-*.md` в Git не
попадают (`.gitignore`, T-0175) и хранятся на устройстве.

## Создать задачу

```powershell
python tools\hub.py task new "Название" --project <slug>
python tools\hub.py task approve T-0001 --ref <ссылка>
python tools\hub.py task start T-0001 --ref <ссылка>
```

Номера стабильны и не переиспользуются. Формат карточки — `_TEMPLATE.md`,
правила работы — [../docs/AGENT_PROTOCOL.md](../docs/AGENT_PROTOCOL.md),
общий порядок — [../AGENTS.md](../AGENTS.md).
