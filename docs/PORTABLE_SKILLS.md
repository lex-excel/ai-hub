# Переносимые навыки: что взяли из Codex и Claude Code

Единственный редактируемый источник — каталог AI-Hub `skills/`. Из клиентских
кэшей, системных каталогов и плагинов ничего не копируем. На другом клиенте
агент находит пакет через `python tools/skills.py find "..." --limit 3`, затем
читает найденный `SKILL.md` с относительными ссылками. Если клиент не умеет
искать автоматически, укажи ему путь к тому же файлу; отдельная копия не нужна.

| Практика | Что есть в AI-Hub |
|---|---|
| Короткое описание и подробности по необходимости | В реестре метаданные, в SKILL.md — порядок и границы, длинные материалы в примерах. Не загружать весь каталог в контекст. |
| Сначала доказательство и тест | У каждого нового навыка синтетическая проба; приёмка остаётся в `verification-loop`, а не в самоотчёте. |
| Одинаковые задачи с навыком и без него | Методика в `skill-authoring`: одинаковый исполнитель и входы, раздельные сессии, критерии до запуска, замер срабатывания и качества отдельно. |
| Планирование и отдельный контекст исполнителя | Используем существующие `task-intake`, `delegation-brief` и `context-handoff`; второй слой оркестрации не нужен. |
| Код-ревью ограниченного diff | В `verification-loop` конкретные доказуемые замечания, не автоматическая правка и не дублирующий навык. |
| Hooks, MCP, управление интерфейсом, память клиента | Не переносили: копия инструкции не создаёт инструмент или доступ. Детерминированные проверки добавляем в локальную точку приёмки, а память держим в карточках; не ставим глобальные hooks и коннекторы. |

## Стартовый набор

- [Excel / Power Query](../skills/excel-power-query/SKILL.md), пример на M.
- [SQL Server 2016 / PBIRS](../skills/sql-server-2016-pbirs/SKILL.md), пример T-SQL.
- [Локальный PDF-отчёт](../skills/pdf-report/SKILL.md), проверочный HTML.
- [Веб-дизайн](../skills/web-design-studio/SKILL.md) и
  [приёмка веб-интерфейса](../skills/web-ui-audit/SKILL.md), общий HTML-пример.
  Выбраны как связка: [Anthropic Frontend Design](https://github.com/anthropics/skills/tree/main/skills/frontend-design)
  для визуального характера, [OpenAI Frontend App Builder](https://github.com/openai/plugins/tree/main/plugins/build-web-apps/skills/frontend-app-builder)
  для сравнения концепции с рендером,
  [Vercel Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines)
  и [W3C WCAG 2.2](https://www.w3.org/TR/WCAG22/) для качества интерфейса.
  Не включали установщики, правила с подкачкой из сети и клиентские плагины.

- [Дизайнер и медианавыки](CREATIVE_PRODUCTION.md):
  сценарий и монтаж видео, презентации, фото и креативы, переиспользование
  навыков веб-дизайна.

Локальные проверки: `python tools/skills.py check` и
`python -m unittest discover -s tests -p "test*skills*.py"`.
Для каждого целевого движка отдельно запусти пример из навыка там, где есть
разрешённая среда. Проверка реестра не выполняет M или SQL и не измеряет
качество модели. Для сравнения исполнителей использовать только L0-примеры
и существующие правила бюджета, не запускать платные сравнения автоматически.

## Источники дизайна

- [Claude Code: Skills](https://code.claude.com/docs/en/skills) и
  [Best practices](https://code.claude.com/docs/en/best-practices).
- [Anthropic Skill Creator: сравнение с базовой версией](https://github.com/anthropics/skills/tree/main/skills/skill-creator).
- [Codex: Build skills](https://learn.chatgpt.com/docs/build-skills) и
  [пример OpenAI для печатных отчётов](https://github.com/openai/plugins/blob/main/plugins/build-web-data-visualization/skills/reports-pdfs-and-slide-automation/SKILL.md).

Тексты и примеры написаны для хаба, чужие скрипты и лицензируемые
пакеты не включены. Если берём чужой код позже, сначала проверить лицензию
конкретного пакета, зависимости и происхождение по `docs/SKILLS.md`.
