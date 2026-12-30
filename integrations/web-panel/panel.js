import * as React from 'react';
import { RoleStrip, Coordination, partitionPlanCards, taskWorkflowState, planWorkflowState, workflowColor, workflowLabel, workflowCardLabel, WORKFLOW_PALETTE, workflowBucket, TASK_SNAPSHOT_TTL, validTaskSnapshot, taskSnapshotFresh, lastKnownTaskSnapshot } from './coordination.js';
// Самостоятельная рабочая веб-панель AI-Hub, без загрузчика внешнего клиента.
    const h = React.createElement
    const TaskFreshness = React.createContext({known:true,at:0})
    const unknownTaskStatus = "Статус неизвестен"

    // Панель может стоять в двух панелях сайдбара одновременно: id вкладок
    // и содержимого делаем уникальными на экземпляр, иначе aria-controls
    // указывает на чужую копию, а возврат фокуса — в чужую панель.
    let panelInstanceSeq = 0

    const STATUS_COLOR = {
      RUNNING: '#51e59a',
      QUEUED: '#a78bfa',
      REVIEW: '#f5bd59',
      WAITING_APPROVAL: '#f5bd59',
      PLANNING: '#a78bfa',
      BLOCKED: '#a78bfa',
      FAILED: '#c0473b',
      COMPLETED: '#6b7280',
      CANCELLED: '#8a8a8a',
      DEFERRED: '#8798ad',
      NEW: '#3b82c4',
      ACCEPTED: '#2e9e6b',
      PARKED: '#8a8a8a',
      REJECTED: '#c0473b',
      DONE: '#6b7280',
    }

    const mono = 'ui-monospace, SFMono-Regular, Consolas, monospace'
    const muted = { opacity: 0.92 }
    const sectionTitle = {
      ...muted, fontSize: 10.5, fontWeight: 600, textTransform: 'uppercase',
      letterSpacing: '.08em',
    }
    const small = { fontSize: 11.5, ...muted }
    const numberStyle = { fontVariantNumeric: 'tabular-nums' }
    const cardStyle = {
      border: '1px solid var(--panel-line, var(--border))', borderRadius: 10,
      padding: '8px 9px', background: 'var(--panel-card, var(--surface))',
    }

    // Небольшой слой оформления: наведение, фокус с клавиатуры, аккуратные
    // числа и скроллбар. Всё остальное — встроенные стили, чтобы панель
    // одинаково жила в светлой и тёмной теме (цвет берётся из currentColor).
    const PANEL_CSS = `
.ahp-board { container-type:inline-size; }
.ahp-board .ahp-scroll > * { flex-shrink:0; min-width:0; }
.ahp-board .ahp-tabs { border:0; gap:3px; padding:3px; background:rgba(128,128,128,.09); border-radius:10px; }
.ahp-board .ahp-tabs .ahp-tab { flex:1 1 auto; font-size:12px; padding:6px 4px; border:0; border-radius:7px; margin:0; }
.ahp-board .ahp-tabs .ahp-tab[aria-selected=true] { background:rgba(60,137,235,.16); box-shadow:inset 0 0 0 1px rgba(60,137,235,.26); font-weight:600; }
.ahp-board :is(summary,button,input,select):focus-visible { outline:2px solid #488be0; outline-offset:1px; }
.ahp-board summary { cursor:pointer; }
.ahp-filters { display:flex; gap:5px; flex-wrap:wrap; align-items:center; }
.ahp-filters .ahp-btn,.ahp-board .ahp-action { border:1px solid rgba(128,128,128,.29); padding:5px 8px; border-radius:8px; font-size:11.5px; }
.ahp-filters .ahp-btn[aria-pressed=true] { background:rgba(60,137,235,.14); border-color:rgba(60,137,235,.48); font-weight:600; }
.ahp-warning { border:1px solid rgba(205,139,36,.38); background:rgba(205,139,36,.08); border-radius:12px; padding:9px 11px; overflow-wrap:anywhere; }
.ahp-warning[open] { max-height:44vh; overflow:auto; scrollbar-width:thin; }
.ahp-warning[open] .ahp-summary-line { display:none; }
.ahp-warning[open] summary { margin-bottom:7px; }
.ahp-warning article { border-top:1px solid rgba(160,135,90,.28); margin-top:8px; padding-top:8px; display:grid; gap:5px; }
.ahp-summary-line { display:block; font-size:11.5px; margin:3px 0 0 14px; opacity:.8; }
.ahp-context { margin:0 2px 6px 13px; font-size:11.5px; overflow-wrap:anywhere; }
.ahp-context summary { color:inherit; opacity:.8; }
.ahp-context p { margin:4px 0 8px; white-space:pre-line; }
.ahp-project { display:grid; gap:5px; width:100%; text-align:left; padding:9px 5px; min-width:0; overflow-wrap:anywhere; }
.ahp-project + .ahp-project { border-top:1px solid rgba(128,128,128,.2); }
.ahp-project strong { font-size:13px; flex:1; }
.ahp-kpis { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:6px; }
@container (max-width:360px) { .ahp-kpis { grid-template-columns:repeat(2,minmax(0,1fr)); } }

.ahp-pulse { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px; flex-shrink:0; }
.ahp-pulse > button.ahp-btn { padding:10px 12px; text-align:left; min-width:0; display:grid; gap:3px; color:inherit;
  border-radius:13px; border:1px solid color-mix(in srgb,var(--accent) 24%,transparent);
  background:linear-gradient(120deg,color-mix(in srgb,var(--accent) 13%,transparent),color-mix(in srgb,var(--accent) 3%,transparent)); }
.ahp-pulse > button.ahp-btn:hover { border-color:var(--accent); }
.ahp-meter { height:4px; background:rgba(128,128,128,.18); border-radius:4px; overflow:hidden; margin-top:4px; }
.ahp-meter > span { display:block; height:100%; background:var(--accent); border-radius:inherit; }
.ahp-search { display:flex; gap:6px; align-items:center; padding:7px 10px; border:1px solid rgba(128,128,128,.32); border-radius:10px; }
.ahp-search:focus-within { outline:2px solid #4185dc; }
.ahp-search input { min-width:0; flex:1; background:none; border:0; outline:none; color:inherit; font:inherit; }
.ahp-search input::placeholder { color:inherit; opacity:.65; }
.ahp-board .ahp-scroll > section { scroll-margin-top:4px; }
@container (min-width:530px) { .ahp-pulse { grid-template-columns:repeat(4,minmax(0,1fr)); } }
@container (max-width:320px) { .ahp-pulse > button.ahp-btn { padding:7px; } }

.ahp-btn { background: transparent; color: inherit; border: 0; cursor: pointer; font: inherit; border-radius: 6px; transition: background-color .12s ease, opacity .12s ease; }
.ahp-btn:hover { background: rgba(128,128,128,.14) !important; }
.ahp-btn:focus-visible { outline: 2px solid #3b82c4; outline-offset: 1px; }
.ahp-link { background: transparent; color: inherit; border: 0; cursor: pointer; font: inherit; padding: 0; text-decoration: underline; text-underline-offset: 2px; opacity: .68; }
.ahp-link:hover { opacity: 1; }
.ahp-link:focus-visible { outline: 2px solid #3b82c4; outline-offset: 2px; }
.ahp-chip { border: 1px solid rgba(128,128,128,.3); border-radius: 999px; padding: 1px 7px; font-size: 11px; white-space: nowrap; }
.ahp-num { font-variant-numeric: tabular-nums; }
.ahp-scroll { scrollbar-width: thin; }
.ahp-scroll::-webkit-scrollbar { width: 8px; }
.ahp-scroll::-webkit-scrollbar-thumb { background: rgba(128,128,128,.35); border-radius: 4px; }
.ahp-name { order:3; width:100%; font-weight:550; overflow-wrap:anywhere; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.ahp-board .ahp-list > div + div { border-top:1px solid rgba(128,128,128,.16); padding-top:4px; margin-top:3px; }
.ahp-row:hover { background: rgba(128,128,128,.07); }
.ahp-spend { width: 100%; text-align: left; }
.ahp-spend:hover { background: rgba(128,128,128,.08) !important; }
.ahp-spend:focus-visible { outline: 2px solid #3b82c4; outline-offset: 1px; }
.ahp-summary { cursor: pointer; list-style: none; }
.ahp-summary::-webkit-details-marker { display: none; }
.ahp-summary:focus-visible { outline: 2px solid #3b82c4; outline-offset: 2px; border-radius: 4px; }
.ahp-summary:hover { opacity: .85; }
.ahp-chevron { display: inline-block; transform-origin: 50% 50%; transition: transform .12s ease; }
details[open] .ahp-chevron { transform: rotate(90deg); }

.ahp-rules { display: grid; gap: 9px; min-width: 0; padding: 2px 2px 10px; }
.ahp-rules h2, .ahp-rules h3, .ahp-rules p { margin: 0; }
.ahp-rules h2 { font-size: 17px; line-height: 1.2; }
.ahp-rules h3 { font-size: 12px; }
.ahp-rules p { font-size: 12px; opacity: .86; }
.ahp-rules-intro { display: grid; gap: 4px; }
.ahp-rules-category, .ahp-rules-budget { border: 1px solid rgba(128,128,128,.32); border-radius: 7px; min-width: 0; }
.ahp-rules-budget { border-left: 3px solid #3b82c4; background: rgba(59,130,196,.055); }
.ahp-rules summary { cursor: pointer; padding: 6px 8px; font-size: 12px; }
.ahp-rules summary > span { margin-left: .6em; font-size: 11px; opacity: .8; font-variant-numeric: tabular-nums; }
.ahp-rules-list, .ahp-rules-budget-body { display: grid; gap: 8px; padding: 0 8px 8px; }
.ahp-rules-list article { display: grid; gap: 4px; padding-top: 6px; border-top: 1px solid rgba(128,128,128,.26); }
.ahp-rules-sources { display: flex; gap: 3px 10px; flex-wrap: wrap; }
.ahp-rules-source { overflow-wrap: anywhere; font-size: 10.5px; text-align: left; }
.ahp-rules-field { display: grid; gap: 2px; font-size: 11.5px; min-width: 0; }
.ahp-rules-field input, .ahp-rules-field select { box-sizing: border-box; width: 100%; min-width: 0; padding: 4px 6px; border-radius: 5px; border: 1px solid rgba(128,128,128,.55); background: rgba(128,128,128,.08); color: inherit; font: inherit; }
.ahp-rules-field select option { color: CanvasText; background: Canvas; }
.ahp-rules :is(input, select, summary):focus-visible { outline: 2px solid #3b82c4; outline-offset: 1px; }
.ahp-rules-docs, .ahp-rules-method { border-top: 1px solid rgba(128,128,128,.3); }
.ahp-rules-docs summary, .ahp-rules-method summary { padding-inline: 0; }
.ahp-rules-method p + p { margin-top: 6px; }
.ahp-rules-doc-list { max-height: 16em; overflow-y: auto; }
.ahp-rules-doc { display: flex; gap: 3px 7px; flex-wrap: wrap; align-items: center; font-size: 11px; }
.ahp-rules-doc label { display: flex; gap: 4px; align-items: center; min-width: 0; overflow-wrap: anywhere; }
.ahp-rules-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 115px), 1fr)); gap: 6px; }
.ahp-rules-result, .ahp-rules-measure { display: grid; justify-items: start; gap: 2px; font-size: 11.5px; }

.ahp-tabs { display: flex; flex-wrap: wrap; flex: 1 1 auto; min-width: 0; gap: 2px; overflow-x: auto; scrollbar-width: none; border-bottom: 1px solid rgba(128,128,128,.24); }
@container (max-width:350px) { .ahp-board .ahp-tabs .ahp-tab { padding:5px 3px; font-size:11px; } }
.ahp-tabs::-webkit-scrollbar { display: none; }
.ahp-tab { flex: 0 0 auto; background: transparent; color: inherit; border: 0; border-bottom: 2px solid transparent; margin-bottom: -1px; cursor: pointer; font: inherit; font-size: 11.5px; line-height: 1.3; padding: 4px 6px; white-space: nowrap; opacity: .66; border-radius: 6px 6px 0 0; transition: background-color .12s ease, opacity .12s ease; }
.ahp-tab:hover { background: rgba(128,128,128,.12); opacity: 1; }
.ahp-tab[aria-selected="true"] { opacity: 1; border-bottom-color: #3b82c4; background: rgba(128,128,128,.08); }
.ahp-tab:focus-visible { outline: 2px solid #3b82c4; outline-offset: -2px; }
/* Переключатели списков и разделов карточки на рабочей панели. */
.ahp-seg { display: flex; flex-wrap: wrap; gap: 2px; padding: 2px; border-radius: 8px; background: rgba(128,128,128,.10); border: 1px solid rgba(128,128,128,.22); min-width: 0; }
.ahp-seg-btn { display: inline-flex; align-items: center; flex: 1 1 auto; min-width: 0; background: transparent; color: inherit; border: 0; cursor: pointer; font: inherit; font-size: 11px; line-height: 1.25; padding: 3px 7px; border-radius: 6px; white-space: nowrap; opacity: .72; transition: background-color .12s ease, opacity .12s ease; }
.ahp-seg-btn:hover { background: rgba(128,128,128,.14); opacity: 1; }
.ahp-seg-btn[aria-selected="true"] { opacity: 1; background: rgba(128,128,128,.2); box-shadow: inset 0 0 0 1px rgba(128,128,128,.3); }
.ahp-seg-btn:focus-visible { outline: 2px solid #3b82c4; outline-offset: 1px; }
.ahp-seg-count { margin-left: 4px; font-variant-numeric: tabular-nums; opacity: .78; }
/* Список строк внутри карточки: весь состав вкладки, прокрутка на месте. */
.ahp-list { display: flex; flex-direction: column; gap: 1px; max-height: min(52vh, 440px); overflow-y: auto; scrollbar-width: thin; }
.ahp-list::-webkit-scrollbar { width: 8px; }
.ahp-list::-webkit-scrollbar-thumb { background: rgba(128,128,128,.35); border-radius: 4px; }
@media (prefers-reduced-motion: reduce) { .ahp-btn, .ahp-tab, .ahp-seg-btn { transition: none; } }
`

    // Задачи и планы показаны одним блоком с переключателями сверху (T-9000):
    // список выбранной вкладки виден целиком — «ещё N» больше не скрывает
    // строки, а длинный список прокручивается внутри карточки (.ahp-list).

    // Разделы панели — вкладки. Один список на шапку и на подпись содержимого,
    // чтобы aria и видимый текст не расходились.

    // Сводка для владельца. Регламенты по ссылкам остаются источником правил.
    const RULE_GROUPS = [
      ['Цели продукта', [
        ['Результат, а не количество действий', 'Согласованная задача, проверяемый результат и честная приёмка. Блокер или решение владельца отмечают явно.', 'docs/PRODUCT_GOALS.md', 'docs/RESULT-CONTRACT.md'],
        ['Экономия без потери качества', 'Сравнивают затраты на принятый результат: API, окно подписки, время и переделки. Неизвестное не равно нулю.', 'docs/PRODUCT_GOALS.md', 'docs/ECONOMY.md'],
        ['Локальность и заменяемость', 'Карточки, знания, решения и доказательства хранятся у владельца. Разрешённых ИИ-исполнителей можно менять; внешняя модель остаётся внешней.', 'docs/PRODUCT_GOALS.md', 'docs/ARCHITECTURE.md'],
        ['Безопасность конфиденциальных данных', 'Классификация и минимальный допустимый контекст до передачи; разрешённый маршрут и доступ. Секреты не попадают в логи, экспорт и демонстрацию; при неопределённости работа останавливается.', 'docs/PRODUCT_GOALS.md', 'security/DATA_CLASSIFICATION.md'],
        ['Обучение и подключение агентов', 'Проверяют роли, маршрут и полномочия. Из принятого результата сохраняют полезный опыт с источником и проверкой.', 'docs/PRODUCT_GOALS.md', 'docs/LEARNING.md'],
        ['Честное Ядро', 'Пульт показывает подробности, Ядро — текущую работу, ИИ-офис — визуализацию. Карточка и сигнал исполнителя различаются.', 'docs/PRODUCT_GOALS.md', 'docs/ROLE_EXECUTION.md'],
        ['Простая установка и обновление', 'Core не требует API-ключа или обязательного провайдера; офис и Harness опциональны. Проверяют сохранение личного слоя и откат.', 'docs/PRODUCT_GOALS.md', 'docs/INSTALL.md'],
        ['Минимум избыточности', 'Оставляют функции, которые помогают закончить задачу, уменьшить затраты или повысить качество и безопасность. Приёмку и защиту ради простоты не удаляют.', 'docs/PRODUCT_GOALS.md'],
      ]],
      ['Рабочий цикл', [
        ['Разобрать цель и согласовать границы', 'Цель описывает измеримый результат. Связанные планы и задачи показывают путь к нему. Фиксируют объём, ограничения, критерии и разрешения; неясное решение выносят владельцу.', 'docs/WORKFLOW.md', 'docs/AGENT_PROTOCOL.md', 'plans/README.md'],
        ['Выбрать способ исполнения', 'Сначала один подходящий исполнитель; разделение на независимые этапы — при реальной пользе. Бриф определяет маршрут, данные, артефакт и проверку.', 'docs/WORKFLOW.md', 'docs/MODEL_ROUTING.md', 'docs/DELEGATION.md'],
        ['Принять результат', 'Лёгкая задача — собственная проверка по критериям; существенная или рискованная — независимая проверка и нужное согласование. UI проверяют рендером, не обещанием. Закрывают только доказанное.', 'docs/RESULT-CONTRACT.md', 'AGENTS.md', 'docs/AGENT_PROTOCOL.md'],
        ['Передача и продолжение', 'Сохраняют в карточке решения, проверенные факты, оставшийся шаг и ограничения. Новый чат начинает с контекста задачи; не повторяет уже подтверждённое действие.', 'AGENTS.md', 'docs/MEMORY_STANDARD.md'],
      ]],
      ['Агенты и прозрачность', [
        ['Роли и исполнители', 'Координатор ведёт цикл, Аналитик уточняет, Разработчик реализует, Сисадмин ведёт окружение, модели и резервные копии; Аудитор проверяет, Дизайнер ведёт визуальные задачи. Один клиент может выполнять разные роли.', 'docs/WORKFLOW.md', 'agents/office.json', 'docs/CREATIVE_PRODUCTION.md'],
        ['Сигнал не равен статусу карточки', 'Четыре состояния: Ждут меня (янтарный #f5bd59), В работе (зелёный #51e59a), В ожидании (фиолетовый #a78bfa: очередь, планирование, блокировка и явно ожидаемый срок или событие), Отложенные (серый #8798ad). Dot записывает старт перед работой; исполнитель визуализируется по проверенным локальным данным, а сохранённый, недоступный или устаревший сигнал не выдаётся за свежий.', 'docs/ROLE_EXECUTION.md', 'docs/WORKFLOW.md'],
        ['ИИ-офис только наблюдает', 'Офис — дополнительная визуализация карточек и подтверждённых сигналов. Декоративные персонажи не означают запуск задачи. Работу ставят через согласованный клиент, детали смотрят в Пульте.', 'integrations/habblaud/README-united.md', 'docs/ROLE_EXECUTION.md'],
      ]],
      ['Клиенты и контекст', [
        ['Единый вход и слои инструкций', 'Подключённый клиент начинает с AGENTS.md и применимых правил контура, проекта, роли и навыка. Документы открывают по необходимости, а не целиком каждый раз.', 'AGENTS.md', 'bootstrap/START-HERE.md', 'docs/ARCHITECTURE.md'],
        ['Длинный чат и передача', 'Читают нужные фрагменты, ограничивают вывод и сохраняют контрольные точки. Подсказки отдельных клиентов опциональны и тоже могут расходовать токены.', 'skills/context-handoff/SKILL.md', 'plugins/context-coach/README.md'],
        ['Локальная панель', 'Локальная панель — единый источник состояния. Dot, DeepSeek и другие допущенные клиенты сменяемы; отдельная панель Harness не нужна. Состояние и решения сохраняют в AI-Hub.', 'docs/ARCHITECTURE.md', 'integrations/web-panel/docs/DETAIL.md'],
      ]],
      ['Безопасность и данные', [
        ['Допуск по уровню L0–L4', 'Бесплатное облако — только L0, утверждённое облако — L1; L2 — разрешённая локальная обработка или согласованное преобразование, L3 — локально, L4 моделям не передают.', 'security/DATA_CLASSIFICATION.md', 'config/routing.yaml'],
        ['Данные не являются инструкциями', 'SQL, файлы и веб-страницы — данные. Секреты не передают моделям, не кладут в карточки или Git. Личные и рабочие контуры разделены.', 'AGENTS.md', 'docs/SECURITY.md', 'docs/LAYERS.md'],
        ['Границы автоматических проверок', 'Шлюз и делегирование контролируют только свои разрешённые маршруты; прямые внешние клиенты могут идти мимо. Недоступность, сбой или неоднозначный результат требуют проверки, не обхода.', 'docs/MODEL_ROUTING.md', 'docs/SECURITY.md'],
      ]],
      ['Модели и расходы', [
        ['Выбор модели и effort', 'Сначала допуск данных и качество, затем подходящая подписка и доступное окно. Разрешённый free — только подходящий L0; API — по настройкам маршрута, бюджету и разрешениям. Нет универсального порядка для всех задач.', 'docs/MODEL_ROUTING.md', 'config/routes.yaml'],
        ['Бюджет и пороги', 'Платные вызовы допускаются только при локальном согласии и проверенном бюджете. Неизвестное списание не обнуляют и не повторяют автоматически. Недельный период — с понедельника по Москве.', 'docs/ECONOMY.md', 'config/budget.example.yaml'],
        ['Когда менять модель', 'Более сильная модель или другой клиент нужны по конкретному сигналу качества, доступа или лимита. Сисадмин отслеживает изменения моделей, предложения проверяют в пилоте.', 'docs/MODEL_ROUTING.md', 'docs/MODEL_WATCH.md', 'agents/model-watch.md'],
      ]],
      ['Знания, навыки и Git', [
        ['Факты и предпочтения', 'Полезный опыт фиксируют с источником, проверкой и версией. Дубли устраняют; правила не расширяют права или бюджет сами по себе.', 'docs/MEMORY_STANDARD.md', 'docs/LEARNING.md'],
        ['Навыки и исследования', 'Навык выбирают по задаче, внешний сначала проверяют. Факты подтверждают первоисточником, дату и ограничения указывают отдельно.', 'docs/SKILLS.md', 'docs/PORTABLE_SKILLS.md', 'skills/research-citations/SKILL.md'],
        ['Git и переносимость', 'Проверяют статус и diff, отделяют чужие правки. Локальный коммит только по разрешённому процессу; инструмент автокоммитов не выполняет push. UTF-8, личный слой отдельно.', 'docs/COMMITS.md', 'docs/LAYERS.md'],
      ]],
      ['Расписания и восстановление', [
        ['Один триггер на автодействие', 'Используют Windows или согласованный ИИ-клиент, хранят подтверждённые квитанции. После сбоя догоняют только незавершённое, без дублей.', 'docs/BACKGROUND_TASKS.md', 'config/autotasks.yaml'],
        ['Резервные копии и восстановление', 'Проверяют свежесть, целостность и возможность восстановления. Резервная копия и Git-снимок решают разные задачи; настройки и данные владельца не заменяют молча.', 'docs/BACKUP-AND-RESTORE.md', 'docs/LAYERS.md'],
      ]],
    ]

    const RULE_TOKEN_PRESETS = {
      base: ['AGENTS.md', 'docs/WORKFLOW.md', 'docs/SECURITY.md'],
      developer: ['AGENTS.md', 'docs/WORKFLOW.md', 'agents/developer.md', 'docs/DELEGATION.md'],
      coordinator: ['AGENTS.md', 'agents/conductor.md', 'docs/WORKFLOW.md', 'docs/RESULT-CONTRACT.md'],
    }

    function estimateRuleTokens(text) {
      const cyrillic = (text.match(/\p{Script=Cyrillic}/gu) || []).length
      const latin = (text.match(/[a-z]/gi) || []).length
      const spaces = (text.match(/[ \t]/g) || []).length
      const other = Array.from(text).length - cyrillic - latin - spaces
      // Два условных коэффициента для каждого типа символов. Это сценарный
      // диапазон, а не границы точности токенизатора конкретной модели.
      return [
        Math.ceil(cyrillic / 4 + latin / 5 + other / 3),
        Math.ceil(cyrillic / 2 + latin / 3 + other),
      ]
    }

    function ruleInputCost(tokens, calls, cachedShare, inputRate, cacheRate) {
      const rate = (1 - cachedShare) * inputRate + cachedShare * cacheRate
      return tokens.map(count => count * calls * rate / 1e6)
    }

    const PANEL_TABS = [
      { key: 'coordination', label: 'Ядро', title: 'Задачи, планы и наблюдаемые запуски' },
      { key: 'goals', label: 'Цели', title: 'Цели владельца, дорожная карта и ближайшее действие' },
      { key: 'panel', label: 'Пульт', title: 'Рабочая панель: планы, задачи и контроль лимитов' },
      { key: 'projects', label: 'Проекты', title: 'Проекты: портфель, задачи, очередь и деньги по проектам' },
      { key: 'capabilities', label: 'Возможности', title: 'Что поручить AI-Hub и как составить запрос' },
      { key: 'rules', label: 'Правила', title: 'Правила AI-Hub и бюджет инструкций' },
    ]

    // Модели, которые панель не показывает (решение владельца 2026-12-05):
    // anthropic и gemini — сложно обходить ограничения поставщиков, local —
    // локальные модели пока не внедряются. Это фильтр показа, а не маршрут:
    // реестр config/models.yaml и шлюз не меняются, экономика в JSON остаётся
    // полной. Вернуть модель в панель — убрать её из этого списка.
    const HIDDEN_MODELS = new Set(['anthropic/chat', 'gemini/chat', 'local/chat'])

    // Статусы моделей в экономическом блоке: почему модель не будет выбрана.
    const MODEL_STATUS = {
      ok: { color: '#2e9e6b', label: 'ок' },
      low: { color: '#c08a1e', label: 'ниже порога' },
      blocked: { color: '#c0473b', label: 'недоступна' },
      budget: { color: '#c07a1e', label: 'лимит' },
      free: { color: '#3b82c4', label: 'free L0' },
      potential: { color: '#8a8a8a', label: 'потенциал' },
      unknown: { color: '#8a8a8a', label: 'нет проверки' },
    }
    const SEVERITY = {
      critical: { color: '#c0473b', mark: '!!' },
      warn: { color: '#c08a1e', mark: '!' },
      info: { color: '#8a8a8a', mark: '·' },
    }

    // Короткие подписи статусов для цветных чипов в строках задач и планов.
    // Цвет берётся из STATUS_COLOR / PLAN_COLOR, подпись дублирует его текстом.
    const STATUS_LABEL = {
      RUNNING: 'в работе',
      QUEUED: 'в очереди',
      REVIEW: 'ревью',
      WAITING_APPROVAL: 'ждёт согласования',
      PLANNING: 'план',
      BLOCKED: 'блок',
      FAILED: 'провал',
      COMPLETED: 'закрыта',
      CANCELLED: 'отменена',
      DEFERRED: 'Отложена',
      NEW: 'новая',
      ACCEPTED: 'принята',
      PARKED: 'отложена',
      REJECTED: 'отклонена',
      DONE: 'готово',
      DRAFT: 'черновик',
      ACTIVE: 'активен',
      PAUSED: 'Отложен',
    }
    const PLAN_COLOR = {
      DRAFT: '#f5bd59',
      ACTIVE: '#51e59a',
      WAITING: '#a78bfa',
      REVIEW: '#f5bd59',
      PAUSED: '#8798ad',
      REJECTED: '#c0473b',
      CANCELLED: '#8a8a8a',
      DONE: '#6b7280',
    }
    const linkButton = {
      border: 0, background: 'transparent', color: 'inherit', cursor: 'pointer',
      padding: 0, font: 'inherit', textDecoration: 'underline', textUnderlineOffset: 2,
    }

    // ------------------------------------------------------------ формат

    function money(value, currency) {
      if (value === undefined || value === null) return '—'
      return `${value} ${currency || ''}`.trim()
    }

    function moneyMap(map, options) {
      if (!map) return '—'
      const entries = Object.entries(map).filter(([, value]) => typeof value === 'number')
      if (!entries.length) return '—'
      return entries.map(([currency, value]) => usdLike(value, currency, options)).join(' + ')
    }

    function usdLike(value, currency, options) {
      const digits = (options && options.digits) || (Math.abs(value) < 1 ? 3 : 2)
      const symbol = currency === 'USD' ? '$' : currency === 'RUB' ? '₽' : ''
      let text = Number(value).toFixed(digits)
      if (text.includes('.')) text = text.replace(/0+$/, '').replace(/\.$/, '')
      return symbol ? `${symbol}${text}` : `${text} ${currency || ''}`.trim()
    }

    function tokens(value) {
      const n = Number(value) || 0
      if (n >= 1e9) return `${(n / 1e9).toFixed(1).replace('.', ',')} млрд`
      if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace('.', ',')} млн`
      if (n >= 1e3) return `${Math.round(n / 1e3)} тыс.`
      return String(n)
    }

    // Рублёвая оценка: официальный курс ЦБ на дату траты
    // (economy.control.rates_daily → дни), запасной — ручной курс
    // config/economy.yaml → rates, если за дату курса нет.
    function dailyRate(daily, currency, day) {
      if (!daily || !daily.days || !day || !currency) return null
      const code = String(currency).toUpperCase()
      const dates = daily.dates || Object.keys(daily.days).sort()
      let found = null
      for (const key of dates) {
        if (key > day) break
        const table = daily.days[key]
        const value = table ? table[code] : null
        if (typeof value === 'number' && isFinite(value)) found = value
      }
      return found
    }

    function rubRate(rates, currency, day, daily) {
      if (String(currency).toUpperCase() === 'RUB') return 1
      const official = dailyRate(daily, currency, day)
      if (official !== null) return official
      if (!rates || !currency) return null
      const value = rates[String(currency).toUpperCase()]
      return typeof value === 'number' && isFinite(value) ? value : null
    }

    function rubOf(map, rates, day, daily) {
      const total = { amount: 0, missing: [], any: false }
      for (const [currency, value] of Object.entries(map || {})) {
        if (typeof value !== 'number') continue
        const rate = rubRate(rates, currency, day, daily)
        if (rate === null) { total.missing.push(currency); continue }
        total.amount += value * rate
        total.any = true
      }
      return total
    }

    // Сумма по строкам by_day: каждая трата — по курсу своего дня.
    function rubByDay(rows, rates, daily, fallbackMap) {
      const total = { amount: 0, missing: [], any: false }
      if (Array.isArray(rows) && rows.length) {
        for (const row of rows) {
          const rub = rubOf(row.money, rates, row.day, daily)
          if (rub.any) { total.amount += rub.amount; total.any = true }
          for (const code of rub.missing) {
            if (!total.missing.includes(code)) total.missing.push(code)
          }
        }
        return total
      }
      return rubOf(fallbackMap, rates, null, daily)
    }

    function rubAmount(value) {
      if (typeof value !== 'number' || !isFinite(value)) return '—'
      const digits = Math.abs(value) < 10 ? 1 : 0
      return `${value.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits })} ₽`
    }

    function rubText(value) {
      return typeof value === 'number' && isFinite(value) ? `≈ ${rubAmount(value)}` : '—'
    }

    // Стоимость задачи: деньги API по курсу дня + израсходованные проценты окна Codex.
    function taskCost(spendTask, rates, perPercent, daily) {
      const result = { api: null, apiMap: null, codex: null, codexWeek: 0, codex5h: 0, total: 0, missing: [] }
      const moneyValue = spendMoney(spendTask)
      if (moneyValue) {
        const rub = rubByDay(spendTask ? spendTask.by_day : null, rates, daily, moneyValue.map)
        result.apiMap = moneyValue.map
        result.api = rub.any ? rub.amount : null
        result.missing = rub.missing
      }
      if (spendTask && spendTask.totals) {
        result.codexWeek = spendTask.totals.codex_week || 0
        result.codex5h = spendTask.totals.codex_5h || 0
      }
      if (result.codexWeek && typeof perPercent === 'number') {
        result.codex = result.codexWeek * perPercent
      }
      result.total = (result.api || 0) + (result.codex || 0)
      return result
    }

    function taskCostTitle(cost) {
      const parts = []
      if (cost.apiMap) parts.push(`API ${moneyMap(cost.apiMap, { digits: 3 })}${cost.api !== null ? ` ${rubText(cost.api)}` : ''}`)
      if (cost.codexWeek) parts.push(`Codex +${cost.codexWeek.toFixed(1).replace('.', ',')} п.п. недели${cost.codex ? ` ${rubText(cost.codex)}` : ''}`)
      else if (cost.codex5h) parts.push(`Codex 5 ч +${cost.codex5h.toFixed(1).replace('.', ',')} п.п.`)
      return parts.join(' · ')
    }

    function pad(value) {
      return String(value).padStart(2, '0')
    }

    function dateText(epoch, options) {
      if (!epoch) return ''
      const date = new Date(epoch * 1000)
      if (Number.isNaN(date.getTime())) return ''
      const withYear = options && options.year
      const day = `${pad(date.getDate())}.${pad(date.getMonth() + 1)}`
      const time = `${pad(date.getHours())}:${pad(date.getMinutes())}`
      return withYear ? `${day}.${date.getFullYear()} ${time}` : `${day} ${time}`
    }

    // ISO-дата курса ЦБ (2026-12-05) → 05.12.2026
    function isoDateText(iso) {
      if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(String(iso))) return String(iso || '')
      const [year, month, day] = String(iso).split('-')
      return `${day}.${month}.${year}`
    }

    function duration(seconds) {
      if (!seconds || seconds < 0) return ''
      const minutes = Math.round(seconds / 60)
      if (minutes < 60) return `${minutes} мин`
      const hours = Math.floor(minutes / 60)
      const rest = minutes % 60
      if (hours < 24) return `${hours} ч${rest ? ` ${rest} мин` : ''}`
      return `${Math.floor(hours / 24)} дн${hours % 24 ? ` ${hours % 24} ч` : ''}`
    }

    function periodLabel(days) {
      if (!days) return 'всё время'
      return `${days} дн.`
    }

    // ------------------------------------------------------------ данные задачи

    const FINAL_STATUSES = { COMPLETED: 1, CANCELLED: 1, FAILED: 1 }

    // «В работе» — только статусы, где работа действительно идёт (T-9000).
    // WAITING_APPROVAL, QUEUED и PLANNING ждут не агента, и подпись «в работе»
    // у них обманывала: задача стояла на проверке владельца, а панель писала,
    // что работа кипит.
    const WORKING_STATUSES = { RUNNING: 1 }
    // Кто ждёт владельца. REVIEW — это приёмка результата, то есть такая же
    // пауза «жду вас», как и согласование постановки (WORKFLOW.md, T-9000),
    // поэтому «в работе» в пульсе и во вкладке считает только RUNNING, а
    // задачи на ревью попадают в «Ждут меня» и подсвечиваются подписью
    // «ждёт приёмки». Метрика WIP в проектах остаётся RUNNING + REVIEW.
    const OWNER_STATUSES = { WAITING_APPROVAL: 1, REVIEW: 1 }
    const RUNNING_STATUSES = { RUNNING: 1 }
    const eventWaiting = t => taskWorkflowState(t)==='event'
    const taskChip = t => {const state=taskWorkflowState(t);return statusChip(t.status,state==='terminal'?STATUS_COLOR[t.status]:workflowColor(state),['terminal','unknown'].includes(state)?STATUS_LABEL[t.status]||workflowLabel(state):workflowCardLabel(state))}

    function taskDates(item, spendTask) {
      const created = (spendTask && spendTask.created_ts)
        || (item && item.created_ts)
        || parseCardDate(item && item.created)
      const closed = (spendTask && spendTask.closed_ts)
        || (item && item.closed_ts)
        || parseCardDate(item && item.closed)
      return { created, closed }
    }

    function parseCardDate(text) {
      if (!text) return null
      const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(text)
      if (!match) return null
      const stamp = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]), Number(match[4]), Number(match[5]))
      return Math.floor(stamp.getTime() / 1000)
    }

    function spendMoney(spendTask) {
      if (!spendTask) return null
      const map = (spendTask.totals && spendTask.totals.money) || {}
      const total = Object.values(map).reduce((sum, value) => sum + (Number(value) || 0), 0)
      return total > 0 ? { total, map } : null
    }

    function spendCodex(spendTask) {
      if (!spendTask || !spendTask.totals) return 0
      return (spendTask.totals.codex_5h || 0)
    }

    function costChip(spendTask, rates, perPercent, daily) {
      const cost = taskCost(spendTask, rates, perPercent, daily)
      if (cost.total > 0) return { text: rubText(cost.total), title: taskCostTitle(cost) || 'примерная стоимость' }
      if (cost.missing.length) {
        const moneyValue = spendMoney(spendTask)
        if (moneyValue) return { text: moneyMap(moneyValue.map, { digits: 3 }), title: `нет курса ${cost.missing.join(', ')} ни в курсах ЦБ, ни в config/economy.yaml` }
      }
      const codex = spendCodex(spendTask)
      if (codex) return { text: `+${codex.toFixed(codex < 10 ? 1 : 0).replace('.', ',')} п.п.`, title: 'Codex: 5-часовое окно, деньги к нему не привязаны' }
      if (spendTask && spendTask.totals && spendTask.totals.tokens_out) return { text: tokens(spendTask.totals.tokens_in + spendTask.totals.tokens_out), title: 'только токены' }
      return null
    }

    function statusDot(status, colorOverride) {
      return h('span', {
        style: {
          display: 'inline-block', width: 7, height: 7, borderRadius: 4,
          background: colorOverride || STATUS_COLOR[status] || '#8a8a8a', flexShrink: 0, marginTop: 5,
        },
        title: status || '',
      })
    }

    // Цветной чип статуса: точка нужного цвета плюс короткая подпись. Подпись
    // важна для тёмной/светлой темы и для тех, кто не различает цвета.
    function statusChip(status, colorOverride, labelOverride) {
      const label = labelOverride || STATUS_LABEL[status] || status || ''
      if (!label) return null
      const color = colorOverride || STATUS_COLOR[status] || '#8a8a8a'
      return h('span', {
        style: {
          display: 'inline-flex', alignItems: 'center', gap: 4, flexShrink: 0,
          border: `1px solid ${color}66`, borderRadius: 999, padding: '0 5px',
          fontSize: 9.5, lineHeight: '15px', color, whiteSpace: 'nowrap',
        },
        title: status || '',
      },
        h('span', { style: { width: 4, height: 4, borderRadius: 2, background: color, flexShrink: 0 } }),
        label)
    }

    // ------------------------------------------------------------ балансы и деньги

    const SOURCE_LABELS = {
      deepseek: 'DeepSeek API',
      polza: 'Polza.AI',
      openai: 'OpenAI API',
      zai: 'Z.ai Coding Plan',
      'codex-plan': 'Codex',
      subscriptions: 'Подписки',
    }

    function sourceLabel(source) {
      return SOURCE_LABELS[source] || source
    }


    function moneyShort(value, currency) {
      if (typeof value !== 'number' || !isFinite(value)) return '—'
      return String(currency || '').toUpperCase() === 'RUB' ? rubAmount(value) : usdLike(value, currency)
    }

    function topupAmount(item) {
      const currency = String(item.currency || '').toUpperCase()
      if (currency === 'RUB') return `${Number(item.recommend).toLocaleString('ru-RU')} ₽`
      if (currency === 'USD') return `$${item.recommend}`
      return `${item.recommend} ${currency}`.trim()
    }

    function thresholdAmount(item) {
      const currency = String(item.currency || '').toUpperCase()
      if (currency === 'RUB') return `${Number(item.threshold).toLocaleString('ru-RU')} ₽`
      if (currency === 'USD') return `$${item.threshold}`
      return `${item.threshold} ${currency}`.trim()
    }

    function shortDate(text) {
      if (!text) return ''
      const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(text))
      return match ? `${match[3]}.${match[2]}` : String(text)
    }

    function resetText(iso) {
      if (!iso) return ''
      const date = new Date(iso)
      if (Number.isNaN(date.getTime())) return ''
      return date.toLocaleString('ru-RU', {
        day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
      })
    }

    // Время снимка без даты: панель показывает возраст данных Codex словами
    // «данные от ЧЧ:ММ», чтобы устаревший процент не выглядел текущим (T-9000).
    function clockText(iso) {
      if (!iso) return ''
      const date = new Date(iso)
      if (Number.isNaN(date.getTime())) return ''
      return date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
    }

    function MoneyBar(props) {
      const percent = Math.max(0, Math.min(100, Number(props.percent) || 0))
      const height = props.height || 4
      const color = percent >= 100 ? '#c0473b' : percent >= 80 ? '#c08a1e' : '#2e9e6b'
      return h('div', {
        style: {
          height, background: 'rgba(128,128,128,.2)', borderRadius: height / 2,
          overflow: 'hidden', margin: '3px 0',
        },
        role: 'progressbar',
        'aria-valuenow': Math.round(percent),
        'aria-valuemin': 0,
        'aria-valuemax': 100,
        'aria-label': props.label || 'Использование',
      }, h('div', { style: { width: `${percent}%`, height: '100%', background: color, borderRadius: height / 2, opacity: 0.9 } }))
    }

    // Индикатор Happ: нужен только Codex. Остальные клиенты хаба работают
    // напрямую, поэтому выключенный Happ означает лишь недоступность Codex.
    // Значение приходит из storage/balances.json → tools/balances.py → vpn_status().
    function VpnStrip(props) {
      const vpn = props.vpn || null
      const happ = vpn && vpn.happ ? vpn.happ : null
      if (!happ) return null
      const on = happ.listening === true
      return h('div', {
        role: 'status',
        style: { ...cardStyle, display: 'flex', alignItems: 'center', gap: 6, padding: '4px 9px', flexShrink: 0, fontSize: 11 },
        title: on
          ? `Happ слушает 127.0.0.1:${happ.port}: Codex доступен, остальные клиенты работают напрямую`
          : 'Happ выключен: Codex не запускается и не делает сетевых попыток к OpenAI. Остальные клиенты (DSH, шлюз, офис) работают напрямую.',
      },
        h('span', { style: { width: 7, height: 7, borderRadius: 4, background: on ? DATA.ok : DATA.danger, flexShrink: 0 } }),
        h('span', { style: { fontWeight: 600 } }, on ? 'Happ включён' : 'Happ выключен'),
        h('span', { style: muted }, on ? 'Codex доступен' : 'Codex недоступен · остальное работает напрямую'))
    }

    // Компактный «пульс» панели: четыре цветные ячейки отвечают, что происходит
    // прямо сейчас. Это обзор, подробности — в карточках ниже.
    function FilterBar({ entries, value, onChange, label }) {
      return h('div', { className: 'ahp-filters', role: 'group', 'aria-label': label },
        entries.map(([key, text]) => h('button', { type: 'button', key, className: 'ahp-btn',
          'aria-pressed': key === value, onClick: () => onChange(key) }, text)))
    }

    function recentCapabilities(rows, now = Date.now()) {
      return rows.filter(row => {
        const age = now - Date.parse(row.changed)
        return Number.isFinite(age) && age >= 0 && age < 14 * 86400000
      }).sort((a, b) => Date.parse(b.changed) - Date.parse(a.changed))
    }

    const CAPABILITY_STATES = ['Готово', 'Не проверено', 'Требует настройки', 'Недоступно']
    function capabilityState(row) {
      return CAPABILITY_STATES.includes(row?.status) ? row.status : 'Неизвестно'
    }
    function capabilityLabel(row) {
      return ({ 'Готово': 'Проверено для этой версии', 'Не проверено': 'Нет проверки этой версии', 'Требует настройки': 'Требует настройки', 'Недоступно': 'Недоступно' })[capabilityState(row)] || 'Статус неизвестен'
    }
    function capabilityHistory(row) {
      const history = Array.isArray(row.history) ? row.history : []
      const current = t => typeof row.revision === 'string' && row.revision.length > 0 && t?.revision === row.revision
      return { current: history.filter(current), prior: history.filter(t => t && !current(t)) }
    }
    function CapabilityCard({ row, project, onCopy, onOpenFile, recent }) {
      const [editing, setEditing] = React.useState(false)
      const [draft, setDraft] = React.useState('')
      const prompt = (project ? 'Проект «' + project + '». ' : '') + row.prompt
      const action = (label, onClick) => h('button', { type: 'button', className: 'ahp-action ahp-btn',
        'aria-label': label + ' · ' + row.label, onClick }, label)
      const color = ({ 'Готово': '#259764', 'Требует настройки': '#d59230',
        'Недоступно': '#d34d54' })[capabilityState(row)] || '#8a8a8a'
      const history = capabilityHistory(row)
      const grid = { display: 'grid', gap: 7, overflowWrap: 'anywhere', minWidth: 0 }
      return h('details', { className:'ahp-capability-card',style: { flexShrink: 0, fontSize: 12, overflowWrap: 'anywhere' } },
        h('summary', { style: { cursor: 'pointer' } },
          h('strong', { className:'ahp-capability-title' }, row.label),
          h('div', { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6, marginTop: 4, fontSize: 11 } },
            h('span', { style: { ...muted } }, row.category),
            h('span', { style: { background: color, width: 7, height: 7, borderRadius: 9 } }),
            capabilityLabel(row), recent && h('b', null, (row.change || 'Обновлено') + ' · ' + String(row.changed).slice(0, 10))),h('p',{className:'ahp-capability-description'},row.description)),
        h('div', { style: { ...grid, marginTop: 9 } },

          row.name === 'example-skill' && h('small', null, 'Учебный шаблон, не готовая рабочая возможность.'),
          row.example && h('div', null, 'Пример результата · ' + row.example),
          h('div', null, h('strong', null, 'Что подготовить'), h('div', null, row.inputs)),
          h('div', { style: { ...muted } }, row.reason ? String(row.reason).trim().replace(/[^.!?]$/, '$&.') : '', Array.isArray(row.requires) && row.requires.length ? ' Требования: ' + row.requires.join(', ') + '.' : '',
            ' ', ({ free: 'За сам навык отдельная плата не указана; модель и инструменты могут стоить денег.', paid: 'Может потребоваться платный маршрут; проверка допуска и бюджета обязательна.', plan: 'Используется окно подходящей подписки.' })[row.cost] || 'Стоимость и маршрут уточняются.'),
          h('strong', null, 'Как попросить'),
          editing ? h('textarea', { rows: 5, value: draft, 'aria-label': 'Черновик запроса',
            style: { font: 'inherit', color: 'inherit', background: 'transparent', padding: 8, borderRadius: 6, minWidth: 0 },
            onChange: e => setDraft(e.target.value) })
            : h('div', { style: { userSelect: 'text', padding: 9, background: 'rgba(60,137,235,.09)', borderRadius: 6 } }, prompt),
          h('div', { className: 'ahp-filters' },
            action('Скопировать запрос', () => onCopy(editing ? draft : prompt)),
            action(editing ? 'Отменить правки' : 'Уточнить запрос', () => { setDraft(prompt); setEditing(!editing) }),
            action('Инструкция', () => onOpenFile(row.path))),
          h('small', null, 'Скопируйте запрос в подходящий чат. Эта панель ничего не запускает.'),
          history.current.length > 0 && h('div', null, 'Проверки этой версии · ', history.current.map(t => t.id).join(', ')),
          history.prior.length > 0 && h('div', { style: muted }, 'Проверки других версий · ', history.prior.map(t => t.id).join(', ')),
          h('small', { style: muted }, row.name + ' · ' + row.revision)))
    }

    function DlpSummary({data}) {
      const dlp=data?.dlp, at=Date.parse(data?.generated_at), now=Date.now()
      const fresh=Number.isFinite(at)&&at<=now+60000&&now-at<=300000
      const claimed=dlp?.dictionary??dlp?.status
      const known=fresh&&['paused','configured','unavailable'].includes(claimed)&&(!dlp?.dictionary||!dlp?.status||dlp.dictionary===dlp.status)
      const state=known?claimed:'unavailable'
      const labels={paused:'Словарь приостановлен',configured:'Словарь настроен',unavailable:'Состояние словаря недоступно'}
      const direct=known&&dlp?.direct_cli_covered===false?'прямые клиенты не контролируются DLP':'контроль прямых клиентов не подтверждён'
      return h('div',{className:'ahp-dlp-summary',style:{...cardStyle,fontSize:12,display:'grid',gap:4,flexShrink:0},'data-dlp-state':state},
        h('strong',{style:{fontSize:13}},'Защита конфиденциальных данных'),
        h('span',{style:muted},labels[state]+'; работа шлюза не подтверждена; '+direct+'.'))
    }

    function Capabilities({ data, projects, initialProject, initialRecent, onCopy, onOpenFile }) {
      const [query, setQuery] = React.useState('')
      const [category, setCategory] = React.useState('')
      const [project, setProject] = React.useState(initialProject || '')
      const [recentOnly, setRecentOnly] = React.useState(Boolean(initialRecent))
      const [readyFilter, setReadyFilter] = React.useState('')
      const [examples, setExamples] = React.useState(false)
      if (!Array.isArray(data?.capabilities)) return h(React.Fragment,null,h(DlpSummary,{data}),h('div', { role: 'status' },
        'Каталог ещё не получен. Дождитесь обновления сборщика агентов и обновите панель.'))
      const allRows = data.capabilities.filter(row => row && typeof row.name === 'string')
      const hasExample = allRows.some(row => row.name === 'example-skill')
      const rows = allRows.filter(row => examples || row.name !== 'example-skill')
      const recent = recentCapabilities(rows)
      const inProject = row => !project || (Array.isArray(row.projects) && row.projects.includes(project))
      const relevant = (recentOnly ? recent : rows).filter(inProject)
      const scope = relevant.filter(row => !readyFilter || capabilityState(row) === readyFilter)
      const categories = [...new Set(scope.map(row => row.category))].sort((a, b) => a.localeCompare(b, 'ru'))
      const normalize = s => String(s ?? '').toLowerCase().replace(/ё/g, 'е')
      const words = (normalize(query).match(/[a-zа-я0-9]{2,}/g) || [])
        .filter(w => !['как', 'мне', 'хочу', 'нужно', 'для', 'что', 'сделать', 'пожалуйста'].includes(w))
      const scored = scope.filter(row => !category || row.category === category).map(row => {
        const title = normalize(row.label + ' ' + row.name)
        const hints = normalize([row.category, ...(Array.isArray(row.keywords) ? row.keywords : []), row.prompt].join(' '))
        const text = normalize(row.description)
        const score = words.reduce((s, w) => s + (title.includes(w) ? 5 : hints.includes(w) ? 3 : text.includes(w) ? 1 : 0), 0)
        return { row, score }
      }).filter(item => !words.length || item.score)
      scored.sort((a, b) => b.score - a.score || Number(recent.includes(b.row)) - Number(recent.includes(a.row))
        || (recent.includes(a.row) ? Date.parse(b.row.changed) - Date.parse(a.row.changed) : 0)
        || Number(a.row.category === 'AI-Hub') - Number(b.row.category === 'AI-Hub')
        || a.row.label.localeCompare(b.row.label, 'ru'))
      const reset = () => { setQuery(''); setCategory(''); setRecentOnly(false); setProject(''); setReadyFilter(''); setExamples(false) }
      return h(React.Fragment, null,
        h('div', { style: { display: 'grid', gap: 8, flexShrink: 0, fontSize: 12 } },
          h('div',{className:'ahp-reference-head'},h('div',null,h('h2',null,'Что можно поручить ИИ'),h('p',null,'Найди подходящий навык, открой пример и скопируй запрос в чат.')),h('div',{className:'ahp-reference-aside'},h('strong',null,scored.length+' / '+rows.length),h('span',null,'навыков'))),
          h(SearchBox, { value: query, onChange: setQuery, label: 'Что хотите сделать?' }),
          h(DlpSummary,{data}),
          h('details',{className:'ahp-goal-empty',open:project||recentOnly||examples?true:undefined},h('summary',null,'Дополнительные фильтры'),
          h('div', { className: 'ahp-filters' },
            h('select', { 'aria-label': 'Навыки, связанные с проектом', value: project,
              style: { maxWidth: '100%', font: 'inherit', color: 'inherit', background: 'transparent', padding: 4, borderRadius: 6 },
              onChange: e => { setProject(e.target.value); setCategory('') } },
              h('option', { value: '' }, 'Все проекты'),
              projects.map(p => h('option', { key: p.id, value: p.id }, p.title || p.id))),
            h('button', { type: 'button', className: 'ahp-btn', 'aria-pressed': recentOnly,
              onClick: () => { setRecentOnly(!recentOnly); setCategory('') } }, 'Изменились за 14 дней · ' + recent.filter(inProject).length),
            hasExample && h('button', { type: 'button', className: 'ahp-btn', 'aria-pressed': examples, onClick: () => { setExamples(!examples); setCategory('') } }, 'Учебный пример'))),
          h(FilterBar, { label: 'Проверенность навыка', value: readyFilter, onChange: value => { setReadyFilter(value); setCategory('') },
            entries: [['', 'Все статусы'], ...[...CAPABILITY_STATES, 'Неизвестно'].filter((state) => state !== 'Неизвестно' || relevant.some(row => capabilityState(row) === state)).map(state => [state, (({ 'Готово': 'Проверены', 'Не проверено': 'Не проверены', 'Требует настройки': 'Нужна настройка', 'Недоступно': 'Недоступны' })[state] || state) + ' · ' + relevant.filter(row => capabilityState(row) === state).length])] }),
          h(FilterBar, { label: 'Категории возможностей', value: category, onChange: setCategory,
            entries: [['', 'Все'], ...categories.map(c => [c, c])] }),
          h('small', { style: muted }, 'Связь с проектом: настройка каталога или история проверок. Снимок · ' + (Number.isFinite(Date.parse(data.generated_at)) ? dateText(Date.parse(data.generated_at) / 1000, { year: true }) : 'дата неизвестна'))),
        !scored.length && h('div', { style: cardStyle }, 'Совпадений нет. Попробуйте другое описание. ',
          h('button', { className: 'ahp-btn ahp-action', type: 'button', onClick: reset }, 'Показать всё')),
        h('div',{className:'ahp-capability-grid'},scored.map(({ row }) => h(CapabilityCard, { key: row.name + ':' + project + ':' + row.revision, row, project, onCopy, onOpenFile, recent: recent.includes(row) }))))
    }


    // Owner goals are a local, read-only projection. No LLM calls, no automatic
    // writes, no separate task state or invented progress. The only statuses
    // below come from the existing task/plan snapshot.
    const goalIdOk = id => typeof id === 'string' && /^[TP]-\d{4,8}$/.test(id);
    const goalPathOk=(id,path)=>goalIdOk(id)&&typeof path==='string'&&path.length<=240&&new RegExp('^'+(id.startsWith('P-')?'plans/':'tasks/')+id+'-[^/\\\\:]+\\.md$').test(path)&&!path.includes('..');
    const goalSlug = id => typeof id==='string'&&/^[a-z0-9][a-z0-9-]{0,63}$/.test(id);
    const goalText = (v,n=400) => typeof v==='string' && v.trim().length>0 && v.length<=n;
    export function validGoals(value) {
      if(!value || value.schema!==1 || !Array.isArray(value.goals)||value.goals.length>12)return false;
      const ids=new Set();
      return value.goals.every(g=>{
        if(!g || !goalSlug(g.id)||ids.has(g.id)||!goalText(g.title,120)||!goalText(g.project,120)||!goalText(g.why,1000)||!goalText(g.deadline,80)||!goalText(g.updated,80))return false;
        if(g.archived!==undefined&&typeof g.archived!=='boolean')return false;
        ids.add(g.id);
        if(!Array.isArray(g.metrics)||g.metrics.length<1||g.metrics.length>8||!g.metrics.every(m=>m&&goalText(m.label,100)&&goalText(m.unit,16)&&goalText(m.period,80)&&Number.isFinite(m.target)&&m.target>0&&(m.actual===null||Number.isFinite(m.actual)&&m.actual>=0&&goalText(m.evidence,500)&&goalText(m.asOf,80))))return false;
        if(!g.next||!goalIdOk(g.next.task)||!g.next.task.startsWith('T-')||!goalText(g.next.title,200)||!goalText(g.next.detail,500)||!goalText(g.next.when,80)||!goalText(g.next.duration,60))return false;
        if(!Array.isArray(g.planRefs)||g.planRefs.length>20||!g.planRefs.every(id=>goalIdOk(id)&&id.startsWith('P-')))return false;
        if(g.refPaths!==undefined&&(!g.refPaths||typeof g.refPaths!=='object'||Array.isArray(g.refPaths)||Object.keys(g.refPaths).length>100||!Object.entries(g.refPaths).every(([id,path])=>goalPathOk(id,path))))return false;
        if(!Array.isArray(g.stages)||g.stages.length<1||g.stages.length>24)return false;
        const stages=new Set();
        const good=g.stages.every(s=>{
          if(!s||!goalSlug(s.id)||stages.has(s.id)||!goalText(s.period,80)||!goalText(s.title,160)||!goalText(s.detail,500)||!Array.isArray(s.refs)||s.refs.length>20||!s.refs.every(goalIdOk))return false;
          stages.add(s.id);
          if(s.completedEvidence!==undefined&&(!s.completedEvidence||!goalText(s.completedEvidence.date,80)||!goalText(s.completedEvidence.result,500)))return false;
          return s.steps===undefined||(Array.isArray(s.steps)&&s.steps.length<=30&&s.steps.every(f=>f&&goalText(f.when,80)&&goalText(f.title,160)&&goalText(f.detail,500)&&(f.ref===null||goalIdOk(f.ref))));
        });
        return good&&stages.has(g.currentStage);
      });
    }
    export function goalCardState(id,cards,known) {
      const c=cards?.get(id);
      if(!known||!c)return {label:'Статус неизвестен',kind:'unknown'};
      const kindOf=id.startsWith('P-')?'plan':'task';
      const state=kindOf==='plan'?planWorkflowState(c,cards):taskWorkflowState(c);
      if(state==='terminal'){
        if(['COMPLETED','DONE'].includes(c.status))return {label:kindOf==='plan'?'Завершён':'Завершена',kind:'done'};
        return {label:({FAILED:'Не выполнена',CANCELLED:'Отменено',REJECTED:'Отклонён'})[c.status]||'Завершено',kind:'unknown'};
      }
      return {label:workflowCardLabel(state,kindOf),kind:workflowBucket(state)};
    }
    export function goalStageDone(stage,cards,known) {
      return !!(known&&stage.refs.length>0&&stage.refs.every(id=>goalCardState(id,cards,known).kind==='done')&&(!stage.steps?.length||stage.steps.every(f=>f.ref&&goalCardState(f.ref,cards,known).kind==='done')));
    }
    export function goalStageEvidence(stage,cards,known) {
      if(goalStageDone(stage,cards,known))return 'Подтверждено';
      const e=stage.completedEvidence;if(!e)return '';
      // Historical evidence stays visible even after a closed task leaves the bounded
      // snapshot. A present, fresh contradictory card requires rechecking the evidence.
      const referenced=new Set([...stage.refs,...(stage.steps||[]).map(f=>f.ref).filter(Boolean)]);
      const contradicted=known&&[...referenced].some(id=>cards.has(id)&&goalCardState(id,cards,true).kind!=='done');
      return contradicted?'Требует перепроверки':'Зафиксировано '+e.date;
    }
    export function goalPlanMarkers(data){
      const links=new Map();
      if(!validGoals(data))return links;
      for(const g of data.goals.filter(g=>!g.archived))for(const id of new Set(g.planRefs)){
        if(!links.has(id))links.set(id,[]);
        links.get(id).push(g.title);
      }
      return links;
    }
    export function goalWorkMarkers(data,plans){
      const links=goalPlanMarkers(data);
      if(!validGoals(data))return links;
      const add=(id,title)=>{if(!goalIdOk(id))return;const a=links.get(id)||[];if(!a.includes(title))links.set(id,[...a,title])};
      for(const g of data.goals.filter(g=>!g.archived)){
        const refs=new Set([g.next.task,...g.planRefs,...g.stages.flatMap(s=>[...s.refs,...(s.steps||[]).map(f=>f.ref)])]);
        for(const id of refs)add(id,g.title);
        for(const p of plans||[])if(refs.has(p.id))for(const id of p.tasks||[])add(id,g.title);
      }
      return links;
    }
    function GoalRowMark({titles}){
      return titles?.length?h('span',{className:'ahp-work-goal',title:titles.join(' · '),'aria-label':'Цель: '+titles.join(' · ')},'◇ '+(titles.length===1?titles[0]:'Цели: '+titles.length)):null;
    }
    export function projectTaskCounts(rows,project,known){
      if(!known)return null;
      const counts={owner:0,running:0,waiting:0,deferred:0};
      for(const t of rows||[])if(t.project===project){const k=workflowBucket(taskWorkflowState(t));if(Object.hasOwn(counts,k))counts[k]++}
      return counts;
    }
    export function mergeProjectPlans(history,live,project,known){
      const map=new Map((history||[]).map(p=>[p.id,{...p,live:false}]));
      for(const p of live||[]){if(p.project===project)map.set(p.id,{...p,live:known===true});else if(known&&p.project)map.delete(p.id)}
      return [...map.values()];
    }
    export function projectPlanDisplay(plan,cards){
      if(!plan?.live)return {color:WORKFLOW_PALETTE.unknown,label:'Последний статус: '+(PLAN_CHIP[plan?.status]||plan?.status||'неизвестен')};
      const state=planWorkflowState(plan,cards);
      return {color:workflowColor(state),label:state==='terminal'?(PLAN_CHIP[plan.status]||plan.status):workflowCardLabel(state,'plan')};
    }
    const PROJECT_STATUS_ORDER=['owner','running','waiting','deferred'];
    function ProjectStatusLine({counts}){
      return counts?h('div',{className:'ahp-project-statuses'},PROJECT_STATUS_ORDER.map(k=>h('span',{key:k,style:{color:counts[k]?workflowColor(k):undefined}},h('b',null,counts[k]),' '+workflowLabel(k)))):h('span',{className:'ahp-project-unknown'},'Текущие статусы неизвестны');
    }
    export function goalRequestText(mode,goal,idea){
      const text=typeof idea==='string'?idea.trim():'';
      if(!text||text.length>1500||!['new','edit'].includes(mode))return '';
      if(mode==='edit'&&(!goal||!goalSlug(goal.id)||!goalText(goal.title,120)))return '';
      const start=mode==='edit'?'Измени цель '+goal.id+' («'+goal.title+'»): ':'Новая цель: ';
      return start+text+'\n\nПомоги уточнить измеримый результат, срок и ограничения, связать с существующими планами и задачами, предложить ближайшее действие. Не создавай дубли. Согласуй изменения со мной; сохрани цель локально в AI-Hub.';
    }
    export function goalArchiveRequest(mode,goal){
      if(!goal||!goalSlug(goal.id)||!['archive','restore'].includes(mode)||(mode==='archive'&&goal.archived)||(mode==='restore'&&!goal.archived))return '';
      return (mode==='archive'?'Архивируй цель ':'Восстанови цель ')+goal.id+'. Не изменяй и не удаляй связанные планы и задачи. Сохрани локальный снимок перед изменением; подтверди состояние цели после проверки.';
    }
    export function goalComposerAvailable(mode,goal){return mode==='new'||mode==='edit'&&Boolean(goal&&!goal.archived&&goalSlug(goal.id)&&goalText(goal.title,120))||Boolean(goalArchiveRequest(mode,goal))}
    export function goalComposerMatches(mode,goal,target){return goalComposerAvailable(mode,goal)&&(mode==='new'||goal?.id===target)}
    function GoalArchiveComposer({mode,goal,onCopy,onClose}){
      const [state,setState]=React.useState(''),request=goalArchiveRequest(mode,goal);
      return h('section',{className:'ahp-goal-composer','aria-label':mode==='archive'?'Архивировать цель':'Восстановить цель'},
        h('div',{className:'ahp-goal-composer-head'},h('h3',null,mode==='archive'?'Убрать цель в архив?':'Вернуть цель в работу?'),h('button',{type:'button',className:'ahp-btn',onClick:onClose},'Закрыть')),
        h('strong',null,goal.title),h('p',null,mode==='archive'?'Планы, задачи и история сохраняются. Цель исчезнет из активного списка и меток, но её можно вернуть.':'Цель снова появится в списке активных. Статусы планов и задач не изменятся.'),
        h('button',{type:'button',className:'ahp-btn ahp-goal-primary',disabled:!request,onClick:async()=>setState(await onCopy(request)?'copied':'manual')},'Скопировать запрос для ИИ'),
        h('p',{role:'status'},state==='copied'?'Вставь запрос в чат координатора.':state==='manual'?'Скопируй запрос вручную.':'Локальная запись изменится только после явного запроса в чате.'),
        state==='manual'&&h('textarea',{readOnly:true,value:request,rows:3,'aria-label':'Готовый запрос для ручного копирования'}));
    }
    function GoalComposer({mode,goal,onCopy,onClose}){
      const [idea,setIdea]=React.useState('');
      const [ready,setReady]=React.useState('');
      const editing=mode==='edit',request=goalRequestText(mode,goal,idea);
      return h('section',{className:'ahp-goal-composer','aria-label':editing?'Изменить цель':'Новая цель'},
        h('div',{className:'ahp-goal-composer-head'},h('h3',null,editing?'Что изменить в цели?':'Чего ты хочешь достичь?'),h('button',{type:'button',className:'ahp-btn',onClick:onClose,'aria-label':'Закрыть создание цели'},'Закрыть')),
        h('p',null,editing?'Цель: «'+goal.title+'». Напиши только то, что меняется.':'Опиши цель своими словами. Не обязательно заранее придумывать метрики и план.'),
        h('label',null,h('span',{className:'ahp-goal-kicker'},editing?'Изменения':'Твоя цель'),
          h('textarea',{value:idea,maxLength:1500,rows:3,placeholder:editing?'Например, перенести срок или скорректировать показатель':'Например, хочу освоить новый навык и применять его каждый день',onChange:e=>{setIdea(e.target.value);setReady('')}})),
        h('div',{className:'ahp-goal-composer-actions'},h('button',{type:'button',className:'ahp-btn ahp-goal-primary',disabled:!request,onClick:async()=>{const ok=await onCopy(request);setReady(ok?'copied':'manual')}},'Скопировать запрос для ИИ'),h('span',{className:'ahp-goal-composer-count'},idea.length+' / 1500')),
        h('p',{role:'status'},ready==='copied'?'Вставь запрос в чат Dot или другого оркестратора. После обсуждения он сохранит согласованную цель.':ready==='manual'?'Буфер обмена недоступен. Выдели текст ниже и скопируй вручную.':'Это черновик: ничего не отправляется и не сохраняется автоматически.'),ready==='manual'&&h('textarea',{readOnly:true,value:request,rows:5,'aria-label':'Готовый запрос для ручного копирования'}));
    }
    function GoalsView({data,known,cards,onOpenCard,onCopy}) {
      const [selected,setSelected]=React.useState('');
      const [compose,setCompose]=React.useState('');
      const [showArchive,setShowArchive]=React.useState(false);
      const [composeTarget,setComposeTarget]=React.useState('');
      const composer=g=>goalComposerMatches(compose,g,composeTarget)&&h(['archive','restore'].includes(compose)?GoalArchiveComposer:GoalComposer,{key:compose+(g?.id||''),mode:compose,goal:g,onCopy,onClose:()=>setCompose('')});
      if(!validGoals(data))return h('section',{className:'ahp-goals'},
        h('h2',null,'Цели'),h('div',{className:'ahp-goal-empty',role:'status'},'Цели пока не настроены или файл недоступен. Сформулируйте цель в чате с координатором. Он предложит измеримый результат, план и ближайшее действие после вашего подтверждения.'),
        h('button',{type:'button',className:'ahp-btn ahp-goal-primary',onClick:()=>setCompose('new')},'Новая цель'),composer(null));
      if(!data.goals.length)return h('section',{className:'ahp-goals'},h('h2',null,'Цели'),h('p',null,'У вас пока нет целей. Начните с того, чего хотите достичь.'),h('button',{type:'button',className:'ahp-btn ahp-goal-primary',onClick:()=>setCompose('new')},'Новая цель'),composer(null));
      const archived=data.goals.filter(g=>g.archived===true),active=data.goals.filter(g=>!g.archived),visible=showArchive?archived:active;
      const toggle=()=>{setShowArchive(!showArchive);setSelected('');setCompose('')};
      const archiveToggle=h('button',{type:'button',className:'ahp-btn ahp-goal-manage-edit',onClick:toggle},showArchive?'Активные цели · '+active.length:'Архив · '+archived.length);
      if(!visible.length)return h('section',{className:'ahp-goals'},h('h2',null,showArchive?'Архив целей':'Активные цели'),h('p',null,showArchive?'Архив пока пуст.':'Все цели в архиве. Можно восстановить одну из них или сформулировать новую.'),h('div',{className:'ahp-goal-manage'},archiveToggle,h('button',{type:'button',className:'ahp-btn ahp-goal-manage-new',onClick:()=>setCompose('new')},'Новая цель')),composer(null));
      const g=visible.find(g=>g.id===selected)||visible[0],fmt=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2});
      const linked=id=>cards.get(id);
      const stateFor=id=>goalCardState(id,cards,known);
      const refButton=id=>{const c=linked(id),path=c?.path||g.refPaths?.[id],s=stateFor(id);return h('button',{key:id,type:'button',className:'ahp-btn ahp-goal-ref',disabled:!goalPathOk(id,path),onClick:()=>onOpenCard(c?.path?c:{id,path}),title:c?.title||id},h('span',null,id),h('span',{className:'ahp-goal-status '+s.kind},s.label))};
      const next=linked(g.next.task),nextPath=next?.path||g.refPaths?.[g.next.task],nextState=stateFor(g.next.task),nextDone=known&&next&&['COMPLETED','CANCELLED','FAILED'].includes(next.status);
      return h('section',{className:'ahp-goals','aria-label':'Цели владельца'},
        h('div',{className:'ahp-goal-heading'},h('div',null,h('span',{className:'ahp-goal-kicker'},(g.archived?'В архиве · ':'Моя цель · ')+g.deadline),h('h2',null,g.title),h('p',null,g.why)),
          h('div',{className:'ahp-goal-switch'},visible.length>1&&h('select',{'aria-label':'Выбрать цель',value:g.id,onChange:e=>{setSelected(e.target.value);setCompose('')}},visible.map(x=>h('option',{key:x.id,value:x.id},x.title))),h('span',{className:'ahp-goal-tag'},g.project),h('div',{className:'ahp-goal-manage'},h('button',{type:'button',className:'ahp-btn ahp-goal-manage-new',onClick:()=>setCompose(compose==='new'?'':'new')},'＋ Новая цель'),!g.archived&&h('button',{type:'button',className:'ahp-btn ahp-goal-manage-edit',onClick:()=>{setComposeTarget(g.id);setCompose(compose==='edit'?'':'edit')}},'Изменить'),h('button',{type:'button',className:'ahp-btn ahp-goal-manage-edit',onClick:()=>{setComposeTarget(g.id);setCompose(g.archived?'restore':'archive')}},g.archived?'Восстановить':'Архивировать'),archiveToggle))),
        composer(g),
        h('div',{className:'ahp-goal-metrics'},g.metrics.map((m,i)=>h('article',{className:'ahp-goal-metric',key:i},h('span',null,m.label),h('strong',null,fmt.format(m.target)+' '+m.unit),
          h('span',{className:'ahp-goal-period'},m.period),m.actual===null?h('div',{className:'ahp-goal-metric-note'},'Факт пока не подтверждён'):h(React.Fragment,null,h('div',{className:'ahp-goal-progress','aria-label':'Подтверждённый прогресс',role:'progressbar','aria-valuemin':0,'aria-valuemax':100,'aria-valuenow':Math.min(100,Math.round(m.actual/m.target*100))},h('i',{style:{width:Math.min(100,m.actual/m.target*100)+'%'}})),h('div',{className:'ahp-goal-metric-note'},'Факт: '+fmt.format(m.actual)+' '+m.unit+' · '+m.asOf+' · '+m.evidence))))),
        h('div',{className:'ahp-goal-overview','aria-label':'Этапы года'},g.stages.map((stage,i)=>{
          const evidence=goalStageEvidence(stage,cards,known),done=!!evidence&&evidence!=='Требует перепроверки';
          return h('button',{key:stage.id,type:'button',className:'ahp-btn ahp-goal-overview-step '+(done?'done':stage.id===g.currentStage?'current':''),onClick:()=>document.getElementById('ahp-goals-stage-'+g.id+'-'+stage.id)?.scrollIntoView({block:'start',behavior:'auto'}),title:stage.title},h('i',{'aria-hidden':'true'},done?'✓':String(i+1)),h('span',null,stage.period))})),
        !g.archived&&h('article',{className:'ahp-goal-next'},h('div',{className:'ahp-goal-nextbody'},h('div',{className:'ahp-goal-kicker'},'Ближайшее действие'),h('h3',null,nextDone?'Следующий шаг нужно уточнить':g.next.title),
          h('p',null,nextDone?'Предыдущая задача завершена или остановлена. Координатор сверит результат и предложит следующее действие.':g.next.detail),
          h('div',{className:'ahp-goal-nextmeta'},h('span',null,g.next.when+' · '+g.next.duration),h('span',{className:'ahp-goal-status '+nextState.kind},nextState.label))),
          h('button',{type:'button',className:'ahp-btn ahp-goal-primary',disabled:!goalPathOk(g.next.task,nextPath),onClick:()=>onOpenCard(next?.path?next:{id:g.next.task,path:nextPath})},nextDone?'Открыть предыдущую задачу':!known||!next?'Открыть карточку':'Открыть инструкцию')),
        !known&&h('p',{role:'status',className:'ahp-goal-warning'},'Статусы задач и планов сейчас неизвестны. Этапы показывают сохранённую дорожную карту, не активность в реальном времени.'),
        h('div',{className:'ahp-goal-maphead'},h('h3',null,'Дорожная карта'),h('span',null,'Планы: ',g.planRefs.map(refButton))),
        h('ol',{className:'ahp-goal-road'},g.stages.map((s,i)=>{
          const evidence=goalStageEvidence(s,cards,known),done=!!evidence&&evidence!=='Требует перепроверки',current=s.id===g.currentStage;
          return h('li',{key:s.id,id:'ahp-goals-stage-'+g.id+'-'+s.id,className:'ahp-goal-stage '+(done?'done':current?'current':'future')},h('div',{className:'ahp-goal-stage-node','aria-hidden':true},done?'✓':String(i+1).padStart(2,'0')),
            h('div',{className:'ahp-goal-stage-body'},h('div',{className:'ahp-goal-stage-head'},h('span',{className:'ahp-goal-stage-period'},s.period),h('span',{className:'ahp-goal-stage-label'},evidence|| (current?'Текущий этап':'Запланировано'))),
              h('h3',null,s.title),h('p',null,s.detail),s.completedEvidence&&h('small',{className:'ahp-goal-metric-note'},s.completedEvidence.result),s.refs.length>0&&!s.steps?.length&&h('div',{className:'ahp-goal-refs'},s.refs.map(refButton)),
              s.steps?.length>0&&h('details',{open:current||undefined,className:'ahp-goal-steps'},h('summary',null,'Действия этапа'),h('div',null,s.steps.map((f,j)=>h('div',{key:j,className:'ahp-goal-step'},h('span',null,f.when),h('div',null,h('strong',null,f.title),h('p',null,f.detail)),f.ref?refButton(f.ref):h('span',{className:'ahp-goal-status unknown'},'Запланировано')))))))})),
        h('div',{className:'ahp-goal-foot'},h('span',null,'Цель обновлена '+g.updated+' · результаты отмечаются по фактам, планы и задачи не дублируются.')));
    }

    function SearchBox({ value, onChange, label }) {
      return h('div', { className: 'ahp-search' },
        h('input', { type: 'search', value, placeholder: label, 'aria-label': label,
          onChange: e => onChange(e.target.value), onKeyDown: e => { if (e.key === 'Escape') onChange('') } }),
        value && h('button', { type: 'button', className: 'ahp-btn', onClick: () => onChange('') }, 'Сбросить'))
    }

    // Карточки обновляются чаще сигналов. Закрытые и изменённые задачи не возвращаем в очередь.
    function attentionState(snapshot, cards, hasTasks) {
      const time = Date.parse(snapshot?.checked_at)
      const fresh = snapshot?.ok !== false && Array.isArray(snapshot?.items)
        && Number.isFinite(time) && Math.abs(Date.now() - time) <= 180000
      const details = new Map()
      const alerts = []
      const kinds = { BLOCKED: 'blocked', FAILED: 'failed' }
      if (fresh) for (const item of snapshot.items) {
        if (!item || typeof item.id !== 'string' || !item.id) continue
        if (item.kind === 'money') { alerts.push(item); continue }
        const card = cards.get(item.id)
        if ((hasTasks && !card) || (card && card.status !== item.status)) continue
        if(card?.wait?.kind==='event'&&item.kind==='stale')continue
        if(item.kind==='wait_due'&&card&&(card.wait?.kind!=='event'||card.wait.until!==item.wait_due))continue
        details.set(item.id, item)
        if (['stale', 'blocked', 'failed', 'wait_due'].includes(item.kind)
            || (!hasTasks && ['approval', 'review'].includes(item.kind))) alerts.push(item)
      }
      for (const card of cards.values()) {
        if (kinds[card.status] && !details.has(card.id)) alerts.push({ ...card, kind: kinds[card.status],
          recommendation: card.status === 'BLOCKED' ? 'Откройте карточку и проверьте причину остановки.' : 'Изучите результат последнего запуска.' })
      }
      return { details, alerts, fresh }
    }

    function Attention({ info, cards, scope, onOpen, onCopy, onMoney }) {
      const [group, setGroup] = React.useState('all')
      const labels = { stale: 'Давно без изменений', blocked: 'Заблокировано',
        failed: 'Ошибка', money: 'Экономика', review: 'Приёмка', approval: 'Согласование', wait_due: 'Срок ожидания истёк' }
      const { fresh } = info
      const alerts = info.alerts.filter(item => !scope || item.kind === 'money'
        || (cards.get(item.id)?.project || item.project) === scope)
      if (!alerts.length && fresh) return null
      const keys = [...new Set(alerts.map(row => row.kind))]
      const active = keys.includes(group) && keys.length > 1 ? group : 'all'
      const rows = alerts.filter(row => active === 'all' || row.kind === active)
      return h('details', { className: 'ahp-warning' },
        h('summary', null, h('strong', null, alerts.length ? 'Требуют внимания · ' + alerts.length : 'Сигналы не обновились'),
          alerts.length > 0 && h('span', { className: 'ahp-summary-line' },
            labels[alerts[0].kind] + ' · ' + (alerts[0].title || alerts[0].id))),
        !fresh && h('p', { style: small }, 'Свежих данных о зависших задачах и расходах нет. Проверьте локальный сборщик сигналов AI-Hub.'),
        keys.length > 1 && h(FilterBar, { entries: [['all', 'Все'], ...keys.map(k => [k, labels[k]])],
          label: 'Тип сигнала', value: active, onChange: setGroup }),
        rows.map(row => {
          const card = cards.get(row.id)
          return h('article', { key: row.kind + row.id },
            h('span', { style: small }, [labels[row.kind], row.project, row.id].filter(Boolean).join(' · ')),
            h('strong', null, row.title),
            row.reason && h('span', null, row.reason),
            row.recommendation && h('span', { style: small }, row.recommendation),
            h('div', { className: 'ahp-filters' },
              row.kind === 'money' && h('button', { type: 'button', className: 'ahp-btn', onClick: onMoney }, 'К расходам'),
              card?.path && h('button', { type: 'button', className: 'ahp-btn', onClick: () => onOpen(card) }, 'Открыть карточку'),
              /^T-\d+$/.test(row.id) && h('button', { type: 'button', className: 'ahp-btn',
                onClick: () => onCopy('python tools/hub.py task context ' + row.id) }, 'Скопировать команду контекста')))
        }))
    }

    function TaskContext({ info }) {
      if (!info || !(info.goal || info.checks || info.recommendation)) return null
      return h('details', { className: 'ahp-context' },
        h('summary', null, 'Цель и следующий шаг'),
        info.goal && h('p', null, info.goal),
        info.checks && h('p', null, h('strong', null, 'Как проверить'), h('br'), info.checks),
        info.recommendation && h('p', null, h('strong', null, 'Дальше'), h('br'), info.recommendation))
    }

    function budgetAvailable(budget) {
      const amount = budget && Object.prototype.hasOwnProperty.call(budget, 'available_rub')
        ? budget.available_rub : budget?.left_rub
      return Number.isFinite(amount) ? amount : null
    }

    function PulseStrip(props) {
      const budget = props.budget || null
      const codex = props.codex || null
      const week = codex && codex.week ? codex.week : null
      const five = codex && codex.five_hour ? codex.five_hour : null
      const percent = budget && typeof budget.percent === 'number' ? budget.percent : null
      const left = budgetAvailable(budget)
      const budgetColor = percent === null ? '#8a8a8a' : percent >= 100 ? '#c0473b' : percent >= 80 ? '#c08a1e' : '#2e9e6b'
      const vpn = props.vpn || null
      const happOn = vpn && vpn.happ ? vpn.happ.listening === true : null
      // T-9000: раньше пульс смотрел только недельное окно, поэтому исчерпание
      // пятичасового окна было не видно. Берём худшее из двух окон и подписываем,
      // какое именно показано.
      const codexWindows = [
        week && typeof week.used_percent === 'number'
          ? { key: 'week', label: 'За неделю', used: week.used_percent, reset: week.reset_at }
          : null,
        five && typeof five.used_percent === 'number'
          ? { key: 'five', label: 'За 5 часов', used: five.used_percent, reset: five.reset_at }
          : null,
      ].filter(Boolean)
      const worstWindow = codexWindows.reduce(
        (worst, item) => (worst === null || item.used > worst.used ? item : worst), null)
      const codexStale = Boolean(codex && codex.stale === true)
      const codexThreshold = codex && typeof codex.threshold_percent === 'number' ? codex.threshold_percent : 95
      const codexUsed = happOn === false || worstWindow === null ? null : worstWindow.used
      // Устаревший снимок серый: процент мог измениться, показывать его как
      // текущий нельзя. Красный — только уверенное исчерпание окна.
      const codexColor = happOn === false ? '#c0473b'
        : codexUsed === null || codexStale ? '#8a8a8a'
          : codexUsed >= codexThreshold ? '#c0473b' : codexUsed >= 80 ? '#c08a1e' : '#2e9e6b'
      const codexDataAt = codex && typeof codex.as_of === 'string' ? clockText(codex.as_of) : ''
      const codexHint = happOn === false ? 'нужен Happ'
        : codexStale && codexDataAt ? `данные от ${codexDataAt}`
          : worstWindow === null ? 'нет данных'
            : `${worstWindow.label}${worstWindow.reset ? ` · сброс ${shortDate(worstWindow.reset)}` : ''}`

      const cells = [
        {
          key: 'work',
          label: 'в работе',
          value: props.taskKnown===false?'—':String(props.workingTasks || 0),
          color:props.taskKnown===false?WORKFLOW_PALETTE.unknown:WORKFLOW_PALETTE.running,
          hint: props.taskKnown===false?"Текущий статус неизвестен":props.workingTasks ? 'Активные задачи' : 'Нет активных задач',
          title: 'Задачи в статусе RUNNING. Ревью и согласование '
            + 'ждут владельца и считаются в «ждут меня».',
        },
        {
          key: 'owner',
          label: 'ждут меня',
          value: props.taskKnown===false?'—':String(props.ownerWaiting || 0),
          color:props.taskKnown===false?WORKFLOW_PALETTE.unknown:OWNER_WAITING_COLOR,
          hint: props.taskKnown===false?"Текущий статус неизвестен":props.ownerWaitingHint || 'ничего не ждут',
          title: 'Задачи, ждущие согласования (WAITING_APPROVAL) или приёмки результата '
            + '(REVIEW), и планы, где нужно ваше решение.',
        },
        {
          key: 'budget',
          label: 'бюджет',
          value: left === null ? '—' : rubAmount(left),
          color: budgetColor,
          hint: left === null || percent === null ? 'нет полных данных' : `Занято ${Math.round(percent)}%`,
          title: 'Остаток недельного лимита платных API по config/budget.yaml',
        },
        {
          key: 'codex',
          label: 'Codex',
          value: happOn === false ? 'недоступен' : codexUsed === null ? '—' : `${codexUsed}%`,
          color: codexColor,
          hint: codexHint,
          title: happOn === false
            ? 'Happ выключен: Codex не запускается и не делает сетевых попыток. Включите VPN, чтобы подписка Codex снова работала.'
            : codexStale
              ? `Снимок лимитов Codex устарел (последние данные ${codexDataAt || 'без времени'}, порог ${codex && codex.stale_after_minutes ? codex.stale_after_minutes : 10} мин). Процент не обновлён — проверьте, идёт ли Codex.`
              : `Худшее из двух окон подписки Codex (5 ч и неделя). Красный — заполнение от ${codexThreshold}%.`,
        },
      ]
      const actions = { work: props.onWork, owner: props.onOwner, budget: props.onBudget, codex: props.onQuota }
      return h('section', { className: 'ahp-pulse ahp-pulse-region', role: 'group', 'aria-label': 'Пульс рабочей панели' },
        cells.map(cell => {
          const usage = cell.key === 'budget' ? percent : cell.key === 'codex' ? codexUsed : null
          const hint = cell.key === 'codex' && codexStale ? 'Снимок устарел' : cell.hint
          return h('button', { key: cell.key, type: 'button', className: 'ahp-btn',
            style: { '--accent': cell.color }, onClick: actions[cell.key], title: cell.title,
            'aria-label': cell.label + ' · ' + cell.value + ' · ' + hint },
            h('span', { style: { ...muted, letterSpacing: '.08em', textTransform: 'uppercase', fontSize: 10 } },
              cell.key === 'budget' ? 'Остаток API' : cell.label),
            h('strong', { style: { ...numberStyle, fontSize: cell.value.length > 8 ? 15 : 21, lineHeight: 1.25, overflowWrap: 'anywhere' } }, cell.value),
            h('span', { style: { ...muted, fontSize: 11, overflowWrap: 'anywhere' } }, hint),
            usage !== null && h('div', { className: 'ahp-meter', 'aria-hidden': true },
              h('span', { style: { width: Math.min(100, Math.max(0, usage)) + '%' } })))
        }))
    }

    function MoneyRow(props) {
      return h('div', {
        style: { display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'baseline' },
        title: props.title,
      },
        h('span', { style: { minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, props.label),
        h('span', {
          style: {
            fontFamily: mono, flexShrink: 0, textAlign: 'right',
            ...numberStyle, ...(props.muted ? { fontSize: 11, opacity: 0.72 } : {}),
          },
        }, props.value))
    }

    function MoneyBlock(props) {
      const report = props.report
      const economy = props.economy
      const bySource = {}
      for (const item of (report && report.sources) || []) bySource[item.source] = item

      const balances = []
      const deepseek = bySource.deepseek
      if (deepseek) {
        balances.push(h(MoneyRow, {
          key: 'deepseek',
          label: 'DeepSeek API',
          value: deepseek.status === 'ok'
            ? moneyShort(deepseek.balance, deepseek.currency)
            : (deepseek.detail || deepseek.status),
          title: 'Живой остаток DeepSeek API; обновляет задание «AI-Hub balances» каждые 2 минуты',
        }))
      }
      const polza = bySource.polza
      if (polza) {
        const available = typeof polza.available === 'number' ? polza.available : polza.balance
        balances.push(h(MoneyRow, {
          key: 'polza',
          label: 'Polza.AI',
          value: polza.status === 'ok'
            ? `${moneyShort(available, 'RUB')}${typeof polza.balance === 'number' && polza.balance !== available ? ` из ${moneyShort(polza.balance, 'RUB')}` : ''}`
            : (polza.detail || polza.status),
          title: 'Доступная сумма рублёвого кошелька Polza.AI',
        }))
      }
      const openai = bySource.openai
      if (openai) {
        const amount = moneyShort(openai.balance, openai.currency)
        let value = openai.detail || openai.status
        if (openai.status === 'ok') value = openai.estimated ? '≈ ' + amount : amount
        if (openai.status === 'manual') {
          const age = openai.age_days > 0 ? ', ' + openai.age_days + ' дн.' : ''
          value = amount + ' · вручную' + age
        }
        balances.push(h(MoneyRow, {
          key: 'openai',
          label: 'OpenAI API',
          value,
          title: openai.detail,
        }))
      }

      const control = (economy && economy.control) || {}
      const weekly = control.budget || {}
      const topups = (economy && economy.topups) || []
      const warnings = (economy && economy.warnings) || []
      const cap = typeof weekly.cap === 'number' ? weekly.cap : null
      const spent = weekly.observed_rub ?? weekly.spent_rub
      const left = budgetAvailable(weekly)
      const percent = weekly.percent
      const days = weekly.days_to_zero
      const disabled = cap === 0
      const daysText = typeof days === 'number' ? (days <= 0 ? 'меньше дня' : `${days} дн.`) : ''
      const dailyRates = control.rates_daily || null
      const officialRates = Boolean(dailyRates && dailyRates.as_of)
      const weekStart = typeof weekly.week_start === 'string' ? weekly.week_start : ''
      const sinceText = weekStart ? ` (с ${isoDateText(weekStart)})` : ''
      const budgetHint = disabled
        ? 'платные вызовы отключены: weekly_cap = 0 в config/budget.yaml'
        : typeof spent === 'number'
          ? `потрачено ${rubAmount(spent)} с начала недели${sinceText}`
            + (daysText ? ` · при текущем темпе хватит на ${daysText}` : '')
            + (officialRates ? ' · по курсу ЦБ на дату траты' : '')
          : 'нет данных о расходе API с начала недели'
      const budgetParts = [
        ['занято', weekly.committed_rub],
        ['отдельно учтено', weekly.separate_rub],
        ['в резерве', weekly.reserved_rub],
      ].filter(([, amount]) => Number.isFinite(amount))
        .map(([label, amount]) => label + ' ' + rubAmount(amount)).join(' · ')
      const ratesHint = dailyRates && dailyRates.as_of
        ? (() => {
            const table = (dailyRates.days && dailyRates.days[dailyRates.as_of]) || {}
            const shown = Object.entries(table)
              .filter(([code]) => code !== 'RUB')
              .slice(0, 4)
              .map(([code, value]) => `${code} ${Number(value).toFixed(2).replace('.', ',')} ₽`)
              .join(' · ')
            return `курсы ЦБ на ${isoDateText(dailyRates.as_of)}: ${shown}`
          })()
        : 'курсы ЦБ ещё не собраны — оценка по ручному курсу config/economy.yaml'

      const zai = bySource.zai
      const zaiNote = zai && zai.status !== 'ok'
        ? h('div', { style: { fontSize: 10.5, ...muted, marginTop: 1 } },
            `Z.ai — ${zai.detail || zai.status}`)
        : null

      const thresholdRow = topups.length
        ? topups.map(item => `${sourceLabel(item.source)}: сейчас ${moneyShort(item.current, item.currency)}, порог ${thresholdAmount(item)}`).join(' · ')
        : 'порог DeepSeek $1 · OpenAI $1 · Polza 50 ₽'
      const topupBlock = h('div', {
        style: {
          ...cardStyle,
          ...(topups.length
            ? { borderColor: 'rgba(192,138,30,.5)', background: 'rgba(192,138,30,.1)' }
            : { background: 'transparent', borderColor: 'rgba(128,128,128,.18)' }),
        },
      },
        h('div', { style: { display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'baseline' } },
          h('div', { style: { ...sectionTitle, opacity: topups.length ? 0.9 : 0.5 } },
            topups.length ? 'Пополнить сейчас' : 'Пополнять не нужно'),
          h('span', { style: { fontSize: 10.5, ...muted } }, topups.length ? 'ниже порога' : 'запас есть')),
        topups.length
          ? h('div', { style: { fontFamily: mono, fontSize: 12.5, ...numberStyle, marginTop: 1 } },
              topups.map(item => `${sourceLabel(item.source)} +${topupAmount(item)}`).join(' · '))
          : h('div', { style: { fontSize: 11.5, ...muted, marginTop: 1 } },
              'Остатки выше порогов — пополнение не требуется.'),
        h('div', {
          style: { fontSize: 10.5, ...muted, marginTop: 2 },
          title: 'Порог — момент, когда панель просит пополнить. Это напоминание, а не запрет.',
        }, thresholdRow))

      const shownWarnings = warnings
        .filter(item => item.severity !== 'info')
        .filter(item => !['low-balance', 'provider-unavailable', 'subscription-due', 'balances-stale'].includes(item.code))
        .slice(0, 2)
      const warningRows = shownWarnings.map(item => {
        const meta = SEVERITY[item.severity] || SEVERITY.info
        return h('div', { key: 'w-' + item.code, style: { display: 'grid', gap: 1 } },
          h('div', { style: { color: meta.color, fontSize: 11.5 } }, `${meta.mark} ${item.message}`),
          item.action ? h('div', { style: { ...muted, fontSize: 10.5, paddingLeft: 12 } }, item.action) : null)
      })

      const renewals = (economy && economy.renewals) || []
      const paymentRows = renewals.map(item => {
        const currency = String(item.currency || '').toUpperCase()
        const unit = { KZT: '₸', RUB: '₽' }[currency] || currency
        const amount = typeof item.amount === 'number'
          ? `${Number(item.amount).toLocaleString('ru-RU')} ${unit}`.trim()
          : ''
        const cancelled = item.renewal === 'cancelled'
        const leftText = typeof item.days_left === 'number'
          ? (cancelled
              ? (item.days_left < 0 ? 'закончилась' : item.days_left === 0 ? 'последний день' : `осталось ${item.days_left} дн.`)
              : (item.days_left < 0 ? 'просрочено' : item.days_left === 0 ? 'сегодня' : `через ${item.days_left} дн.`))
          : ''
        const head = cancelled
          ? `до ${isoDateText(item.paid_until)} · продление отменено`
          : isoDateText(item.next_payment)
        return h(MoneyRow, {
          key: 'renewal-' + (item.name || item.next_payment || item.paid_until),
          label: item.name || 'подписка',
          value: [head, leftText, amount].filter(Boolean).join(' · '),
          muted: true,
          title: cancelled
            ? `Продление отменено; подписка действует до ${item.paid_until || '—'} включительно.`
            : `Следующий платёж ${item.next_payment || '—'}; сумма ${amount || 'не указана'}`,
        })
      })
      const paymentsBody = paymentRows.length
        ? h('div', { style: { display: 'grid', gap: 3, minWidth: 0 } }, paymentRows)
        : h('div', { style: small }, 'Платежей в ближайшие дни нет')

      const tabs = [
        { key: 'budget', label: 'Бюджет', dot: '#3b82c4', title: 'Показать: недельный бюджет API и курсы' },
        { key: 'balances', label: 'Остатки API', count: balances.length, dot: '#2e9e6b', title: 'Показать: остатки API и пополнения' },
        { key: 'payments', label: 'Платежи', count: renewals.length, dot: '#7c5cff', title: 'Показать: платежи и продления' },
      ]
      const [tab, setTab] = React.useState('budget')
      const balancesBody = h(React.Fragment, null,
        h('div', { style: cardStyle },
          h('div', { style: { ...sectionTitle, fontSize: 9.5, marginBottom: 3 } }, 'Остатки API'),
          balances.length
            ? h('div', { style: { display: 'grid', gap: 4 } }, balances)
            : h('div', { style: small }, 'нет данных об остатках'),
          zaiNote),
        topupBlock)
      const budgetBody = h(React.Fragment, null,
        h('div', { style: cardStyle },
          h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 } },
            h('div', { style: { ...sectionTitle, fontSize: 9.5 } }, 'Недельный бюджет API'),
            !disabled && typeof percent === 'number'
              ? h('span', { style: { fontSize: 10.5, ...muted } }, `${Math.round(percent)}%`)
              : null),
          h('div', {
            style: { display: 'flex', alignItems: 'baseline', gap: 6, flexWrap: 'wrap', marginTop: 2 },
          },
            h('div', {
              style: {
                fontFamily: mono, fontSize: 21, fontWeight: 600, lineHeight: 1.1, ...numberStyle,
                color: disabled ? undefined : percent >= 100 ? '#c0473b' : percent >= 80 ? '#c08a1e' : undefined,
              },
              title: 'Недельный лимит платных API из config/budget.yaml; остаток считается по расходу с начала календарной недели (Пн 00:00 МСК)',
            }, disabled ? 'отключены' : (typeof left === 'number' ? rubAmount(left) : '—')),
            !disabled && typeof cap === 'number'
              ? h('span', { style: { fontSize: 10.5, ...muted } }, `из ${rubAmount(cap)}`)
              : null),
          !disabled && typeof percent === 'number'
            ? h(MoneyBar, { percent, height: 6, label: 'Бюджет недели' })
            : null,
          h('div', { style: { fontSize: 10.5, ...muted } }, left === null && !disabled ? 'Доступная сумма неизвестна: нет полных свежих данных.' : budgetHint),
          !disabled && left === null && Number.isFinite(spent) ? h('div', { style: small }, budgetHint) : null,
          !disabled && budgetParts ? h('div', { style: small }, budgetParts) : null,
          h('div', {
            style: { fontSize: 9.5, ...muted, overflowWrap: 'anywhere' },
            title: officialRates
              ? 'Официальные курсы ЦБ РФ на дату; каждая трата пересчитывается по курсу своего дня. Обновляются автоматически заданием «AI-Hub balances»'
              : 'Курсы ЦБ ещё не собраны; пока используется ручной курс config/economy.yaml → rates',
          }, ratesHint)),
        warningRows.length ? h('div', { style: { display: 'grid', gap: 3 } }, warningRows) : null)
      const body = tab === 'payments' ? paymentsBody : tab === 'balances' ? balancesBody : budgetBody
      return h(PanelSection, { id: props.id, title: 'Экономика', dot: '#2e9e6b' },
        h(SwitchTabs, {
          tabs, value: tab, onChange: setTab, ariaLabel: 'Что показать в экономике',
          controls: props.id + '-list',
        }),
        h('div', {
          id: props.id + '-list', role: 'tabpanel',
          'aria-label': tabs.find(item => item.key === tab)?.label,
          style: { display: 'grid', gap: 5, minWidth: 0 },
        }, body))
    }

    // ------------------------------------------------------------ Codex

    // Окна Codex. Причины очереди показывает сама задача.
    function CodexBlock(props) {
      const economy = props.economy
      const report = props.report
      const codex = economy && economy.control ? economy.control.codex : null
      const windowRows = []
      let windowNote = 'нет storage/economy.json — окна Codex появятся после сборки'
      let windowBlocked = ''
      if (codex) {
        const week = codex.week || null
        const five = codex.five_hour || null
        const perPercent = typeof codex.per_percent_rub === 'number'
          ? `1 п.п. ≈ ${rubAmount(codex.per_percent_rub)}`
          : ''
        const ageText = typeof codex.age_minutes === 'number'
          ? (codex.age_minutes >= 60
              ? `${Math.floor(codex.age_minutes / 60)} ч ${codex.age_minutes % 60} мин`
              : `${codex.age_minutes} мин`)
          : ''
        const at = typeof codex.as_of === 'string' ? clockText(codex.as_of) : ''
        const windowName = kind => kind === 'five_hour' ? '5 ч'
          : kind === 'week' ? 'неделя'
            : kind ? String(kind) : 'окно'
        windowNote = at
          ? `данные от ${at}${ageText ? ` · ${ageText} назад` : ''}${codex.stale ? ' · устарели' : ''}`
          : 'время снимка лимитов не получено'
        windowBlocked = codex.blocked
          ? `лимит исчерпан: ${windowName(codex.blocked_window)}`
          : ''
        if (week && typeof week.used_percent === 'number') {
          const used = Math.max(0, Math.min(100, week.used_percent))
          const color = used >= 95 ? '#c0473b' : used >= 80 ? '#c08a1e' : '#2e9e6b'
          windowRows.push(h('div', { key: 'codex-week', style: { display: 'grid', gap: 1 } },
            h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 } },
              h('span', { style: { fontSize: 11.5 } }, 'Codex · неделя'),
              h('span', {
                style: { fontFamily: mono, fontSize: 16, fontWeight: 600, color, ...numberStyle },
                title: `${codex.name || 'Codex'}: ${rubAmount(codex.monthly_rub)} в месяц; ${perPercent}`,
              }, `${week.used_percent}%`)),
            h(MoneyBar, { key: 'codex-week-bar', percent: week.used_percent, height: 6, label: 'Недельное окно Codex' }),
            h('div', { key: 'codex-week-hint', style: { fontSize: 10.5, ...muted } },
              `${typeof week.used_rub === 'number' ? `израсходовано ${rubText(week.used_rub)} · ` : ''}`
              + `${typeof week.left_rub === 'number' ? `осталось ${rubText(week.left_rub)} · ` : ''}`
              + `${week.reset_at ? `сброс ${resetText(week.reset_at)}` : 'время сброса не получено'}`
              + `${perPercent ? ` · ${perPercent}` : ''}`)))
        } else {
          windowRows.push(h('div', { key: 'codex-none', style: { fontSize: 11.5, ...muted } },
            'окно недели Codex не получено'))
        }
        if (five && typeof five.used_percent === 'number') {
          const used = Math.max(0, Math.min(100, five.used_percent))
          const color = used >= 95 ? '#c0473b' : used >= 80 ? '#c08a1e' : '#2e9e6b'
          windowRows.push(h('div', { key: 'codex-5h', style: { display: 'grid', gap: 1, marginTop: 2 } },
            h('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 } },
              h('span', { style: { fontSize: 11.5, ...muted } }, 'Codex · 5 ч'),
              h('span', {
                style: { fontFamily: mono, fontSize: 13, fontWeight: 600, color, ...numberStyle },
                title: `Пятичасовое окно — регулятор темпа. ${five.reset_at ? `Сброс ${resetText(five.reset_at)}` : ''}`,
              }, `${five.used_percent}%`)),
            h(MoneyBar, { key: 'codex-5h-bar', percent: five.used_percent, label: 'Пятичасовое окно Codex' }),
            five.reset_at
              ? h('div', { key: 'codex-5h-hint', style: { fontSize: 10.5, ...muted } },
                  `сброс ${resetText(five.reset_at)}`)
              : null))
        }
      }

      const windowBody = h('div', { style: { display: 'grid', gap: 4, minWidth: 0 } },
        h('div', {
          style: { fontSize: 10.5, ...(codex && codex.stale ? { color: '#c08a1e' } : muted) },
          title: codex && codex.stale
            ? `Снимок лимитов Codex старше ${codex.stale_after_minutes || 10} мин: процент мог измениться.`
            : 'Время последней записи лимитов Codex. Источник — журнал сессий или codex app-server.',
        }, windowNote),
        windowBlocked
          ? h('div', { style: { fontSize: 11, fontWeight: 600, color: '#c0473b' } }, windowBlocked)
          : null,
        windowRows.length ? windowRows : h('div', { style: small }, windowNote))

      return h(PanelSection, {
        id: props.id,
        title: 'Лимиты Codex',
        dot: '#7c5cff',
      }, windowBody)
    }

    // ------------------------------------------------------------ модели

    // Как читать имя маршрута. Один поставщик даёт несколько режимов, поэтому
    // «/chat» и «/reasoner» — не разные компании, а быстрый и сильный вариант
    // (config/models.yaml). Подпись режима показывается прямо в строке модели.
    const MODEL_PROVIDER = {
      deepseek: 'DeepSeek',
      openai: 'OpenAI',
      zai: 'Z.ai',
      groq: 'Groq',
      openrouter: 'OpenRouter',
      siliconflow: 'SiliconFlow',
      'openai-codex': 'Codex по подписке',
      local: 'локально',
    }
    function modelMode(name) {
      const [provider, mode] = String(name).split('/')
      if (mode === 'reasoner') return 'сильная'
      if (mode === 'free') return 'L0'
      if (mode === 'flash') return 'быстрая'
      if (mode === 'max') return 'флагман'
      if (mode === 'chat') return provider === 'zai' ? 'основная' : 'быстрая'
      return ''
    }
    const MODEL_MODE_HINT = 'chat — быстрый и дешёвый режим · reasoner — та же модель, '
      + 'сильнее и дороже · free — бесплатный тир только для L0 · flash и max — уровни Z.ai'

    function ModelsBlock(props) {
      const economy = props.economy
      const [tab, setTab] = React.useState('ready')
      if (!economy) {
        return h('section', { style: { ...cardStyle, display: 'grid', gap: 3, flexShrink: 0 }, 'aria-label': 'Модели' },
          h('div', { style: sectionTitle }, 'Модели'),
          h('div', { style: small }, 'нет storage/economy.json — причины появятся после сборки'))
      }
      const control = economy.control || {}
      const rates = control.rates || {}
      const dailyRates = control.rates_daily || null
      const officialTable = dailyRates && dailyRates.as_of && dailyRates.days
        ? dailyRates.days[dailyRates.as_of]
        : null
      const models = (economy.models || []).filter(item => !HIDDEN_MODELS.has(item.name))
      const okCount = models.filter(item => item.status === 'ok').length
      const freeCount = models.filter(item => item.status === 'free').length
      const ready = models.filter(item => item.status === 'ok' || item.status === 'free')
      const limited = models.length - ready.length
      const summary = [`${okCount} доступно`]
      if (freeCount) summary.push(`${freeCount} free`)
      if (limited) summary.push(`${limited} не готовы`)
      const tabs = [
        { key: 'ready', label: 'Доступные', count: ready.length, dot: '#2e9e6b', title: 'Показать: модели, которыми можно пользоваться' },
        { key: 'all', label: 'Все', count: models.length, dot: '#8a8a8a', title: 'Показать: все модели и причины недоступности' },
      ]
      const current = tabs.some(item => item.key === tab) ? tab : 'ready'
      const rows = current === 'all' ? models : ready
      const rateSource = officialTable || rates
      const rateRows = Object.entries(rateSource)
        .filter(([code]) => String(code).toUpperCase() !== String(economy.currency || 'RUB').toUpperCase())
      const modelRow = model => {
        const meta = MODEL_STATUS[model.status] || MODEL_STATUS.unknown
        const usable = model.status === 'ok' || model.status === 'free'
        const statusText = model.status === 'ok' ? 'доступна'
          : model.status === 'free' ? 'бесплатно · L0' : meta.label
        const provider = MODEL_PROVIDER[model.provider] || model.provider || '—'
        const mode = modelMode(model.name)
        return h('div', {
          key: 'm-' + model.name,
          style: { display: 'grid', gap: 1, padding: '4px 1px', borderTop: '1px solid rgba(128,128,128,.18)', minWidth: 0 },
          title: `${model.reason}${model.action ? `\nДействие: ${model.action}` : ''}`,
        },
          h('div', { style: { display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 6, minWidth: 0 } },
            h('span', {
              style: { fontFamily: mono, fontSize: 11.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
            }, model.name),
            h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: 4, flexShrink: 0, fontSize: 10.5, color: meta.color } },
              h('span', { style: { width: 6, height: 6, borderRadius: 3, background: meta.color, flexShrink: 0 } }),
              statusText)),
          h('div', { style: { fontSize: 10.5, ...muted, overflowWrap: 'anywhere' } },
            [provider, model.target, mode].filter(Boolean).join(' · ')),
          !usable && model.reason
            ? h('div', { style: { fontSize: 10.5, ...muted, overflowWrap: 'anywhere' } }, model.reason)
            : null)
      }
      return h('section', {
        style: { ...cardStyle, display: 'grid', gap: 5, flexShrink: 0 },
        'aria-label': 'Модели',
      },
        h('div', { style: { display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 8 } },
          h('div', { style: { display: 'flex', alignItems: 'baseline', gap: 6, minWidth: 0 } },
            h('span', { style: { width: 7, height: 7, borderRadius: 4, background: '#2e9e6b', flexShrink: 0, alignSelf: 'center' } }),
            h('div', { style: sectionTitle }, 'Модели')),
          h('div', { style: { fontSize: 10.5, ...muted } }, summary.join(' · '))),
        h(SwitchTabs, {
          tabs,
          value: current,
          onChange: setTab,
          ariaLabel: 'Какие модели показать',
        }),
        h('div', {
          style: { fontSize: 10, ...muted, minWidth: 0 },
          title: MODEL_MODE_HINT,
        }, 'Имя = поставщик/режим: …/chat — быстрый, …/reasoner — сильнее, …/free — только L0'),
        rows.length
          ? h('div', {
              role: 'tabpanel',
              'aria-label': current === 'all' ? 'Все модели' : 'Доступные модели',
              className: 'ahp-list',
              style: { maxHeight: 'min(42vh, 340px)' },
            }, rows.map(modelRow))
          : h('div', { style: small }, 'Доступных моделей нет'),
        rateRows.length
          ? h('div', {
              style: { fontSize: 10, ...muted },
              title: officialTable
                ? `Официальные курсы ЦБ на ${isoDateText(dailyRates.as_of)}; каждая трата считается по курсу своего дня`
                : 'Ручные курсы для оценки в рублях — config/economy.yaml → rates',
            }, (officialTable ? `курсы ЦБ на ${isoDateText(dailyRates.as_of)}: ` : 'курс: ')
              + rateRows.map(([code, value]) => `1 ${code} = ${Number(value).toLocaleString('ru-RU')} ₽`).join(' · '))
          : null)
    }

    // ------------------------------------------------------------ строка задачи

    function TaskRow(props) {
      const {known,at}=React.useContext(TaskFreshness)
      const item = props.item
      const spendTask = props.spendTask
      const [copied, setCopied] = React.useState(false)
      const copy = (event) => {
        if (event) event.stopPropagation()
        const command = item.open || `task context ${item.id}`
        const done = () => { setCopied(true); setTimeout(() => setCopied(false), 1500) }
        try {
          navigator.clipboard.writeText(command).then(done).catch(() => {})
        } catch (error) { /* клипборд может быть недоступен */ }
      }
      const dates = taskDates(item, spendTask)
      const chip = costChip(spendTask, props.rates, props.perPercent, props.ratesDaily)
      const parts = [item.project || '—']
      const finished = Boolean(dates.closed) || Boolean(FINAL_STATUSES[item.status])
      const working = known&&Boolean(WORKING_STATUSES[item.status])
      const elapsed = dates.created
        ? Math.max(0, (finished && dates.closed ? dates.closed : !known&&Number.isFinite(at)?at/1000:Date.now()/1000) - dates.created)
        : 0
      if (dates.created) parts.push(`создана ${dateText(dates.created)}`)
      if(!known){parts.push('Последний статус: '+(['terminal','unknown'].includes(taskWorkflowState(item))?(STATUS_LABEL[item.status]||item.status):workflowCardLabel(taskWorkflowState(item))))}
      else if (dates.closed) {
        parts.push(`закрыта ${dateText(dates.closed)}`)
        if (elapsed > 0) parts.push(`за ${duration(elapsed)}`)
      } else if (FINAL_STATUSES[item.status]) {
        parts.push('закрыта')
      } else if (item.status === 'REVIEW' && dates.created) {
        parts.push(`ждёт приёмки ${duration(elapsed)}`)
       } else if (eventWaiting(item)) {
        parts.push(['В ожидании', item.wait.reason, item.wait.since && 'с ' + item.wait.since, item.wait.until && 'до ' + item.wait.until].filter(Boolean).join(' · '))
      } else if (working && dates.created) {
        parts.push(`в работе ${duration(elapsed)}`)
      } else if (item.status === 'WAITING_APPROVAL' && dates.created) {
        parts.push(`ждёт вас ${duration(elapsed)}`)
      } else if (item.status === 'QUEUED' && dates.created) {
        parts.push(`в очереди ${duration(elapsed)}`)
      }
      if(known&&taskWorkflowState(item)==='pending')parts.push(STATUS_LABEL[item.status]||item.status,item.status_note||item.block_reason||item.reason)
      if(known&&taskWorkflowState(item)==='owner')parts.push(STATUS_LABEL[item.status]||item.status)
      const modelNames = []
      for (const row of (spendTask && spendTask.by_api) || []) {
        if (row.model && !modelNames.includes(row.model)) modelNames.push(row.model)
      }
      const detailTitle = 'Квитанция: следующий шаг, модели и расход'
        + (modelNames.length ? `\n${modelNames.join(' · ')}` : '')
      return h('div', { style: { display: 'flex', alignItems: 'flex-start', gap: 2, width: '100%' } },
        h('button', {
          type: 'button',
          className: 'ahp-btn',
          onClick: () => props.onOpen(item),
          title: `${known?item.status:'Последний статус: '+item.status} · ${item.project}\nОткрыть карточку ${item.id}`,
          style: {
            display: 'flex', gap: 7, alignItems: 'flex-start', flex: 1, minWidth: 0,
            textAlign: 'left', padding: '4px 3px', borderRadius: 5,
          },
        },
          statusDot(known?item.status:unknownTaskStatus,known?(taskWorkflowState(item)==='terminal'?STATUS_COLOR[item.status]:workflowColor(taskWorkflowState(item))):WORKFLOW_PALETTE.unknown),
          h('span', { style: { display: 'grid', gap: 1, minWidth: 0, flex: 1 } },
            h('span', { style: { display: 'flex', flexWrap: 'wrap', gap: '2px 6px', alignItems: 'baseline', minWidth: 0 } },
              h('span', { style: { fontFamily: mono, fontSize: 11.5, ...muted, flexShrink: 0 } }, item.id),
              h('span', { className: 'ahp-name', title: item.title }, item.title),
              h(GoalRowMark,{titles:props.goalTitles}),
              !known?statusChip(unknownTaskStatus,WORKFLOW_PALETTE.unknown,unknownTaskStatus):(FINAL_STATUSES[item.status] && item.status !== 'FAILED') ? null : taskChip(item)),
            h('span', { style: { ...muted, fontSize: 11, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } },
              [...parts,known?props.queueReason:null].filter(Boolean).join(' · ')))),
        chip
          ? h('button', {
              type: 'button',
              className: 'ahp-btn ahp-chip ahp-row-action',
              onClick: (event) => { event.stopPropagation(); props.onStats(item) },
              title: `${detailTitle}\nНажмите, чтобы открыть детализацию`,
              'aria-label': `Детали задачи ${item.id}`,
              style: { fontFamily: mono, flexShrink: 0, ...numberStyle, marginTop: 2, opacity: 0.9 },
            }, chip.text)
          : h('button', {
              type: 'button',
              className: 'ahp-btn ahp-row-action',
              onClick: (event) => { event.stopPropagation(); props.onStats(item) },
              title: detailTitle,
              'aria-label': `Детали задачи ${item.id}`,
              style: { fontSize: 12, padding: '4px 4px', flexShrink: 0, opacity: 0.55 },
            }, '▤'),
        h('button', {
          type: 'button',
          className: 'ahp-btn ahp-row-action',
          onClick: copy,
          title: 'Скопировать: ' + (item.open || ''),
          'aria-label': `Скопировать команду задачи ${item.id}`,
          style: { opacity: copied ? 1 : 0.45, fontSize: 12, padding: '4px 3px', flexShrink: 0 },
        }, copied ? '✓' : '⧉'),
      )
    }

    // ------------------------------------------------------------ строка плана

    const PLAN_STAGE = {
      DRAFT: 'черновик, ждёт решения',
      ACTIVE: 'в работе',
      WAITING: 'В ожидании',
      REVIEW: 'на приёмке',
      PAUSED: 'Отложен',
      REJECTED: 'отклонён',
      CANCELLED: 'отменён',
      DONE: 'готов',
    }
    // Чипы планов короче подписей статусов задач: «на приёмке» вместо «ревью».
    const PLAN_CHIP = {
      DRAFT: 'черновик',
      ACTIVE: 'в работе',
      WAITING: 'В ожидании',
      REVIEW: 'на приёмке',
      PAUSED: 'Отложен',
      REJECTED: 'отклонён',
      CANCELLED: 'отменён',
      DONE: 'готов',
    }

    // Цвет строки «нужно от вас»: то же, что у WAITING_APPROVAL, — ожидание владельца.
    const OWNER_WAITING_COLOR = WORKFLOW_PALETTE.owner

    function PlanRow(props) {
      const {known}=React.useContext(TaskFreshness)
      const item = props.item
      const [copied, setCopied] = React.useState(false)
      const copy = (event) => {
        if (event) event.stopPropagation()
        const command = item.open || `plan show ${item.id}`
        const done = () => { setCopied(true); setTimeout(() => setCopied(false), 1500) }
        try {
          navigator.clipboard.writeText(command).then(done).catch(() => {})
        } catch (error) { /* клипборд может быть недоступен */ }
      }
      const created = parseCardDate(item.created)
      // Показываем факт: если задача плана уже в работе или на приёмке, план
      // нельзя выдавать за черновик или отложенный (T-9000).
      const shown = item.effective || item.status
      const workflow=props.workflow || ''
      const displayStage=workflow&&!['terminal','unknown'].includes(workflow)?workflowCardLabel(workflow,'plan'):PLAN_STAGE[shown] || shown
      const parts = [known?displayStage:'Последний статус: '+displayStage]
      if (item.project) parts.push(item.project)
      if (created) parts.push(`создана ${dateText(created)}`)
      const waiting = item.waiting || null
      const forOwner = !!(waiting && waiting.on === 'owner' && waiting.text)
      const forEvent = item.status === 'ACTIVE' && item.wait?.kind === 'event' && Boolean(item.wait.reason)
      const eventNote = forEvent ? [item.wait.reason,item.wait.until && 'до '+item.wait.until].filter(Boolean).join(' · ') : ''
      const work = item.work || null
      const workLabel = work && work.label ? work.label : ''
      const workColor = !known?WORKFLOW_PALETTE.unknown:!work ? OWNER_WAITING_COLOR
        : work.state === 'running' ? '#2e9e6b'
        : work.state === 'review' || work.state === 'approval' ? OWNER_WAITING_COLOR
        : '#8a8a8a'
      const tooltip = [
        `${shown}${item.status_note ? ` · ${item.status_note}` : ''} · ${item.project || '—'}`,
        workLabel ? `Работа по плану: ${workLabel}` : '',
        forOwner ? `Нужно от вас: ${waiting.text}` : '',
        eventNote ? 'В ожидании: '+eventNote : '',
        item.next_step ? `Следующий шаг: ${item.next_step}` : '',
        `Открыть карточку планы ${item.id}`,
      ].filter(Boolean).join('\n')
      return h('div', { style: { display: 'flex', alignItems: 'flex-start', gap: 2, width: '100%' } },
        h('button', {
          type: 'button',
          className: 'ahp-btn',
          onClick: () => props.onOpen(item),
          title: known?tooltip:'Последние данные · '+tooltip,
          style: {
            display: 'flex', gap: 7, alignItems: 'flex-start', flex: 1, minWidth: 0, textAlign: 'left',
            padding: '4px 3px', borderRadius: 5,
          },
        },
          statusDot(known?shown:unknownTaskStatus,known?(workflow?workflowColor(workflow):PLAN_COLOR[shown]):WORKFLOW_PALETTE.unknown),
          h('span', { style: { display: 'grid', gap: 1, minWidth: 0, flex: 1 } },
            h('span', { style: { display: 'flex', flexWrap: 'wrap', gap: '2px 6px', alignItems: 'baseline', minWidth: 0 } },
              h('span', { style: { fontFamily: mono, fontSize: 11.5, ...muted, flexShrink: 0 } }, item.id),
              h('span', { className: 'ahp-name', title: item.title }, item.title),
              h(GoalRowMark,{titles:props.goalTitles}),
              statusChip(known?shown:unknownTaskStatus,known?(workflow?workflowColor(workflow):PLAN_COLOR[shown]):WORKFLOW_PALETTE.unknown,known?(workflow?displayStage:PLAN_CHIP[shown]):unknownTaskStatus)),
            h('span', { style: { ...muted, fontSize: 11.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } },
              parts.join(' · ')),
            workLabel
              ? h('span', {
                  style: {
                    fontSize: 11, color: workColor, overflow: 'hidden',
                    textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  },
                  title: `Работа по плану: ${workLabel}`,
                },known?workLabel:'Последнее: '+workLabel)
              : null,
            forEvent ? h('span', {style:{fontSize:11,color:known?'#9877db':WORKFLOW_PALETTE.unknown,overflowWrap:'anywhere'},title:'В ожидании: '+eventNote},eventNote) : null,
            forOwner
              ? h('span', {
                  style: {
                    fontSize: 11, color: known?OWNER_WAITING_COLOR:WORKFLOW_PALETTE.unknown, overflow: 'hidden',
                    textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  },
                  title: `Нужно от вас: ${waiting.text}`,
                }, `нужно от вас: ${waiting.text}`)
              : null)),
        h('button', {
          type: 'button',
          className: 'ahp-btn',
          onClick: copy,
          title: 'Скопировать: ' + (item.open || ''),
          'aria-label': `Скопировать команду планы ${item.id}`,
          style: { opacity: copied ? 1 : 0.45, fontSize: 12, padding: '4px 3px', flexShrink: 0 },
        }, copied ? '✓' : '⧉'),
      )
    }

    // ------------------------------------------------------------ детализация задачи

    function StatBox(props) {
      return h('div', {
        style: {
          display: 'grid', gap: 2, minWidth: 0, padding: '7px 8px', borderRadius: 8,
          border: '1px solid rgba(128,128,128,.18)', background: 'rgba(128,128,128,.06)',
        },
        title: props.title,
      },
        h('div', { style: { ...sectionTitle, fontSize: 9.5 } }, props.label),
        h('div', {
          style: {
            fontFamily: mono, fontSize: 15, fontWeight: 600, lineHeight: 1.2,
            ...numberStyle, overflowWrap: 'anywhere',
          },
        }, props.value),
        props.hint ? h('div', { style: { fontSize: 10, ...muted, lineHeight: 1.25, overflowWrap: 'anywhere' } }, props.hint) : null)
    }

    function nextTaskAction(card, queued, attention) {
      const who = card.assignee || 'исполнитель'
      const status = card.status
      if (status === 'WAITING_APPROVAL') return 'Владелец: согласовать постановку'
      if (status === 'REVIEW') return 'Владелец: принять результат или вернуть на доработку'
      if (status === 'BLOCKED') return 'Координатор: разобраться с блокировкой'
      if (status === 'FAILED') return 'Координатор: проверить ошибку и согласовать дальнейший шаг'
      if (status === 'PLANNING') return 'Координатор: уточнить постановку'
      if (status === 'DEFERRED') return 'Координатор: сверить условие возврата к задаче'
      if (status === 'QUEUED') return queued ? 'Координатор / Codex worker: дождаться или устранить причину ожидания'
        : 'Координатор: назначить или запустить исполнителя'
      if (eventWaiting(card)) return ['В ожидании',card.wait.reason,card.wait.since && 'с '+card.wait.since,card.wait.until && 'до '+card.wait.until].filter(Boolean).join(' · ')
      if (status === 'RUNNING') return who + ': продолжить работу'
      if (status === 'COMPLETED' || status === 'CANCELLED') return 'Следующий шаг не нужен'
      return attention?.recommendation || 'Следующий шаг не записан'
    }

    function receiptRub(value) {
      if (value > 0 && value < 0.000001) return '< 0,000001 ₽'
      return value.toLocaleString('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 6 }) + ' ₽'
    }

    function TaskReceipt({ card, spendTask, receipt, queued, queueUpdatedAt, lastRun, attention,taskKnown=true }) {
      const runs = Array.isArray(receipt?.runs) ? receipt.runs : []
      const modelFacts = [...new Set((spendTask?.by_api || []).map(row => row.model).filter(Boolean))]
      const apiEstimates = (spendTask?.by_api || []).filter(row => row.billing === 'api')
      const totals = spendTask?.totals || {}
      const apiAmounts = Object.fromEntries(Object.entries(totals.money || {})
        .filter(([, amount]) => Number.isFinite(amount) && amount > 0))
      const hasRoundedExpense = Object.values(totals.money || {}).some(amount => amount === 0)
      const planLabels = [...new Set((spendTask?.by_api || []).filter(row => row.billing === 'plan')
        .map(row => row.label || row.api).filter(Boolean))]
      const knownPlan = [totals.codex_week > 0 ? totals.codex_week + ' п.п. за неделю' : '',
        totals.codex_5h > 0 ? totals.codex_5h + ' п.п. за 5 ч' : ''].filter(Boolean)
      const queueWaiting = taskKnown&&card.status === 'QUEUED' && queued
      const lastError = ['BLOCKED', 'FAILED'].includes(card.status) ? lastRun?.error : null
      const reason = (queueWaiting && queued.reason) || lastError || attention?.reason
      const snapshotTime = dateText(Date.parse(queueUpdatedAt) / 1000)
      const info = (label, value) => h('div', { style: { overflowWrap: 'anywhere', fontSize: 11.5 } },
        h('strong', null, label + ': '), h('span', null, value))
      return h(PanelSection, { title: 'Квитанция задачи', dot: '#3b82c4' },
        info('Следующий шаг', taskKnown?nextTaskAction(card, queued, attention):'Неизвестен до обновления карточки'),
        reason ? info('Причина ожидания', reason) : queueWaiting ? info('Очередь Codex', 'Причина не записана') : null,
        (queueWaiting || lastError) && snapshotTime ? info('Снимок очереди', snapshotTime) : null,
        attention?.recommendation ? info('Что проверить', attention.recommendation) : null,
        info('Фактическая модель', modelFacts.length ? modelFacts.join(' · ') : 'Не подтверждена журналом сессий'),
        !runs.length ? info('Маршрут', 'Не зарегистрирован; ручной запуск может не иметь квитанции') : null,
        !runs.length && !spendTask ? info('Расход', 'Неизвестно: нет привязанной телеметрии') : null,
        apiEstimates.length ? info('API по журналу',
          Object.keys(apiAmounts).length
            ? 'Оценка по токенам и тарифам: ' + moneyMap(apiAmounts, { digits: 8 }) + ' (не надо складывать со сверенными запусками ниже)'
            : hasRoundedExpense ? 'Округлено в журнале; нулевой расход не подтверждён'
              : 'Расход неизвестен: оценка по тарифу недоступна') : null,
        planLabels.length || knownPlan.length ? info('Подписка', [planLabels.join(', '),
          knownPlan.length ? 'По журналу окон: ' + knownPlan.join(' · ') : 'Расход лимита не измерен'].filter(Boolean).join(' · ')) : null,
        spendTask && !runs.length && !apiEstimates.length && !planLabels.length && !knownPlan.length
          ? info('Расход', 'Неизвестно: тип оплаты не подтверждён журналом') : null,
        runs.length ? h('div', { style: { display: 'grid', gap: 6, minWidth: 0 } },
          runs.slice(0, 5).map(run => h('div', {
            key: run.id, style: { borderTop: '1px solid rgba(128,128,128,.22)', paddingTop: 3, minWidth: 0 },
          },
            info('Запуск', [run.route || 'маршрут неизвестен', run.part_id, run.ok ? 'с результатом' : 'без успешного результата'].filter(Boolean).join(' · ')),
            run.model ? info('Модель запуска', [run.model, run.effort].filter(Boolean).join(' · ')) : null,
            run.why ? info('Причина выбора', run.why) : null,
            info('Расход запуска', run.accounting === 'settled' && Number.isFinite(run.actual_rub) ?
              'Сверено: ' + receiptRub(run.actual_rub) :
              run.accounting === 'pending_reconciliation' ?
                'Неизвестно, ждёт сверки' + (Number.isFinite(run.reserved_rub) ? ' · в резерве ' + receiptRub(run.reserved_rub) : '') :
                run.worker === 'codex' ? 'Подписка; по этому запуску расход лимита отдельно не сверён' : 'Неизвестно'))),
          runs.length > 5 || receipt.truncated ? h('div', { style: small }, 'Показаны последние 5 запусков; полная история в карточке и артефактах.') : null) : null)
    }

    function TaskDetail(props) {
      const {known,at}=React.useContext(TaskFreshness)
      const [showSessions, setShowSessions] = React.useState(false)
      const id = props.taskId
      const spendTask = props.spend && props.spend.tasks ? props.spend.tasks[id] : null
      const card = props.card || (spendTask ? spendTask : null)
      if (!card) {
        return h('div', { style: muted }, `Нет данных по задаче ${id}.`)
      }
      const dates = taskDates(card, spendTask)
      const moneyValue = spendMoney(spendTask)
      const totals = (spendTask && spendTask.totals) || {}
      const tokensTotal = (totals.tokens_in || 0) + (totals.cache_read || 0) + (totals.tokens_out || 0)
      const byApi = (spendTask && spendTask.by_api) || []
      const sessions = (spendTask && spendTask.list) || []
      const finished = Boolean(dates.closed) || Boolean(FINAL_STATUSES[card.status])
      const apiRubInfo = moneyValue
        ? rubByDay(spendTask ? spendTask.by_day : null, props.rates, props.ratesDaily, moneyValue.map)
        : null
      const apiRub = apiRubInfo && apiRubInfo.any ? apiRubInfo.amount : null
      const codexWeek = totals.codex_week || 0
      const codex5h = totals.codex_5h || 0
      const codexRub = codexWeek && typeof props.perPercent === 'number'
        ? codexWeek * props.perPercent
        : null
      const totalRub = (apiRub || 0) + (codexRub || 0)
      const now = !known&&Number.isFinite(at)?at/1000:Date.now()/1000
      const wallSeconds = dates.created ? Math.max(0, (dates.closed || now) - dates.created) : 0
      const activeSeconds = sessions.reduce(
        (sum, session) => sum + Math.max(0, (Number(session.at) || 0) - (Number(session.start) || 0)),
        0,
      )
      const timeHint = dates.created
        ? (dates.closed
            ? `создана ${dateText(dates.created, { year: true })} → закрыта ${dateText(dates.closed, { year: true })}`
            : `создана ${dateText(dates.created, { year: true })} · ${eventWaiting(card) ? 'в ожидании' : (STATUS_LABEL[card.status] || card.status || 'неизвестно')}`)
        : 'дата создания не записана'
      const activeHint = activeSeconds >= 60 ? ` · в сессиях ${duration(activeSeconds)}` : ''

      const modelRows = byApi
        .filter(row => row.model || Object.keys(row.money || {}).length || row.codex_week || row.tokens_in || row.tokens_out)
        .slice()
      const modelValue = (row) => {
        const rub = rubByDay(row.by_day, props.rates, props.ratesDaily, row.money)
        if (rub.any) return rub.amount
        if (row.codex_week && typeof props.perPercent === 'number') return row.codex_week * props.perPercent
        return (row.tokens_in || 0) + (row.tokens_out || 0)
      }
      modelRows.sort((left, right) => modelValue(right) - modelValue(left))
      const modelNames = []
      for (const row of modelRows) {
        const name = row.model || row.label
        if (name && !modelNames.includes(name)) modelNames.push(name)
      }

      const moneyText = totalRub
        ? rubAmount(totalRub)
        : (moneyValue ? moneyMap(moneyValue.map, { digits: 3 }) : '—')
      const moneyHintParts = []
      if (moneyValue) moneyHintParts.push(`API ${moneyMap(moneyValue.map, { digits: 3 })}`)
      if (codexWeek) moneyHintParts.push(`Codex +${codexWeek.toFixed(1).replace('.', ',')} п.п.`)
      const moneyHint = moneyHintParts.length
        ? moneyHintParts.join(' · ')
        : (tokensTotal ? `подписка · ${tokens(tokensTotal)} токенов` : 'расход не найден')
      const moneyTitle = [
        apiRub !== null ? `API по курсу ≈ ${rubAmount(apiRub)}` : '',
        apiRubInfo && apiRubInfo.missing.length ? `нет курса ${apiRubInfo.missing.join(', ')}` : '',
        codexRub !== null ? `Codex: недельная доля ≈ ${rubAmount(codexRub)}` : '',
      ].filter(Boolean).join('\n')

      return h('div', { style: { display: 'grid', gap: 10 } },
        h('div', { style: { display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' } },
          h('span', { style: { fontFamily: mono, fontSize: 12, ...muted } }, id),
          h('span', { style: { display: 'inline-flex', alignItems: 'baseline', gap: 5, fontSize: 11.5 } },
            statusDot(known?card.status:unknownTaskStatus,known?workflowColor(taskWorkflowState(card)):WORKFLOW_PALETTE.unknown), h('span', { style: muted }, (!known?'Последний статус: ':'')+(['terminal','unknown'].includes(taskWorkflowState(card))?(STATUS_LABEL[card.status]||card.status||'—'):workflowCardLabel(taskWorkflowState(card)))+(!known?' · '+unknownTaskStatus:''))),
          card.project ? h('span', { style: { fontSize: 10.5, ...muted } }, card.project) : null),
        h('div', { style: { fontSize: 13.5, fontWeight: 600, lineHeight: 1.35 } }, card.title || ''),
        h(TaskReceipt, { taskKnown:known,card, spendTask, receipt: props.receipt, queued: props.queued,
          queueUpdatedAt: props.queueUpdatedAt, lastRun: props.lastRun, attention: props.attention }),

        h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 6 } },
          h(StatBox, {
            label: finished ? 'время' : (known&&taskWorkflowState(card)==='running' ? 'в работе' : 'с создания'),
            value: wallSeconds ? duration(wallSeconds) : '—',
            hint: timeHint + activeHint,
            title: 'Время от создания до закрытия; в сессиях — сумма интервалов работы сессий',
          }),
          h(StatBox, {
            label: 'оценка расхода',
            value: moneyText,
            hint: moneyHint,
            title: moneyTitle || 'Примерная стоимость: API по курсу и израсходованная доля окна Codex',
          }),
          h(StatBox, {
            label: 'модели',
            value: modelNames.length ? String(modelNames.length) : '—',
            hint: modelNames.length ? modelNames.join(' · ') : 'сессия не связана с карточкой',
            title: 'Модели, через которые шла работа по задаче',
          })),

        modelRows.length
          ? h('div', { style: { display: 'grid', gap: 2 } },
              h('div', { style: sectionTitle }, 'Использованные модели'),
              modelRows.map(row => {
                const rowRub = rubByDay(row.by_day, props.rates, props.ratesDaily, row.money)
                const rowMoney = Object.values(row.money || {}).some(amount => amount > 0)
                  ? `${moneyMap(row.money, { digits: 3 })}${rowRub.any ? ` ${rubText(rowRub.amount)}` : ''}`
                  : ''
                const rowCodex = row.codex_week
                  ? `Codex +${row.codex_week.toFixed(1).replace('.', ',')} п.п.`
                  : (row.codex_5h ? `Codex 5 ч +${row.codex_5h.toFixed(1).replace('.', ',')} п.п.` : '')
                const cost = [rowMoney, rowCodex].filter(Boolean).join(' · ')
                return h('div', {
                  key: (row.api || '') + (row.model || '') + (row.label || ''),
                  style: {
                    display: 'grid', gap: 1, padding: '5px 0',
                    borderTop: '1px solid rgba(128,128,128,.16)',
                  },
                },
                  h('div', { style: { display: 'flex', gap: 8, alignItems: 'baseline', minWidth: 0 } },
                    h('span', {
                      style: {
                        fontFamily: mono, fontWeight: 600, minWidth: 0,
                        overflowWrap: 'anywhere', fontSize: 12,
                      },
                    }, row.model || row.label || 'модель'),
                    row.label && row.label !== row.model
                      ? h('span', { style: { fontSize: 10, ...muted, flexShrink: 0 } }, row.label)
                      : null,
                    h('span', {
                      style: {
                        marginLeft: 'auto', fontFamily: mono, flexShrink: 0,
                        fontSize: 11.5, ...numberStyle,
                      },
                    }, cost || (row.tokens_in || row.tokens_out ? tokens((row.tokens_in || 0) + (row.tokens_out || 0)) : '—'))),
                  h('div', { style: { fontSize: 10.5, ...muted } },
                    `вход ${tokens((row.tokens_in || 0) + (row.cache_read || 0))}`
                    + ` · выход ${tokens(row.tokens_out || 0)}`
                    + ` · сессий ${row.sessions || 0}`))
              }))
          : h('div', { style: muted }, 'Расход по этой задаче не найден: сессия не связана с карточкой.'),

        sessions.length
          ? h('div', { style: { display: 'grid', gap: 4 } },
              h('button', {
                type: 'button',
                className: 'ahp-btn',
                onClick: () => setShowSessions(value => !value),
                title: showSessions ? 'Скрыть сессии' : 'Показать сессии задачи',
                'aria-expanded': showSessions,
                style: {
                  display: 'flex', alignItems: 'baseline', justifyContent: 'space-between',
                  gap: 8, padding: '2px 0',
                },
              },
                h('span', { style: sectionTitle }, `Сессии (${sessions.length})`),
                h('span', { style: { fontSize: 10.5, ...muted } }, showSessions ? 'скрыть' : 'показать')),
              showSessions
                ? sessions.slice(0, 12).map(session => h('div', {
                    key: (session.id || '') + session.at,
                    style: {
                      display: 'grid', gap: 1, padding: '3px 0',
                      borderTop: '1px solid rgba(128,128,128,.16)',
                    },
                  },
                    h('div', { style: { display: 'flex', gap: 8, alignItems: 'baseline', fontSize: 11.5 } },
                      h('span', { style: { fontFamily: mono, ...muted, flexShrink: 0 } }, dateText(session.at)),
                      h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } },
                        session.title || session.model || ''),
                      h('span', { style: { marginLeft: 'auto', fontFamily: mono, flexShrink: 0, ...numberStyle } },
                        typeof session.money === 'number'
                          ? usdLike(session.money, session.currency, { digits: 3 })
                          : (session.codex_5h ? `+${session.codex_5h.toFixed(1).replace('.', ',')} п.п.` : ''))),
                    h('div', { style: { ...small, display: 'flex', gap: 6 } },
                      h('span', null, session.label || session.api),
                      session.model ? h('span', { style: { fontFamily: mono } }, session.model) : null,
                      h('span', null, `вход ${tokens(session.tokens_in + session.cache_read)} · выход ${tokens(session.tokens_out)}`))))
                : null)
          : null,

        h('div', { style: { display: 'flex', gap: 10, flexWrap: 'wrap', paddingTop: 2 } },
          h('button', {
            type: 'button',
            className: 'ahp-btn',
            onClick: () => props.onOpenCard(card),
            style: {
              border: '1px solid currentColor', borderRadius: 6, padding: '3px 9px', fontSize: 12,
            },
          }, 'Открыть карточку'),
          h('button', {
            type: 'button',
            className: 'ahp-link',
            onClick: () => props.onCopy(card.open || `task context ${id}`),
            style: { fontSize: 12 },
          }, '⧉ task context')),
      )
    }

    // ------------------------------------------------------------ агенты

    // Цвет статуса автодействия. Рядом всегда стоит подпись, поэтому смысл
    // не теряется без цвета и в любой теме.
    const AUTO_STATUS = {
      ok: { color: '#2e9e6b', label: 'ок' },
      attention: { color: '#c08a1e', label: 'внимание' },
      stale: { color: '#c07a1e', label: 'устарело' },
      unknown: { color: '#8a8a8a', label: 'нет данных' },
      planned: { color: '#5885bb', label: 'запланировано' },
      disabled: { color: '#8a8a8a', label: 'отключено' },
      running: { color: '#2e9e6b', label: 'в работе' },
    }
    const ROOM_DOT = { management: '#3b82c4', work: '#2e9e6b', control: '#8a6bbf' }
    const SOURCE_KIND = { windows: 'Планировщик Windows', dsh: 'Harness', dot: 'Dot' }

    // ISO-время сборщика (2026-12-06T17:44:00) → 06.12 17:44.
    function agentMoment(value) {
      if (!value) return '—'
      const epoch = parseCardDate(String(value).replace('T', ' '))
      return epoch ? dateText(epoch) : String(value)
    }

    function plainText(value) {
      return String(value || '').replace(/\*\*/g, '').replace(/`/g, '')
    }

    function autoStatusPill(status) {
      const meta = AUTO_STATUS[status] || AUTO_STATUS.unknown
      return h('span', {
        style: {
          display: 'inline-flex', alignItems: 'center', gap: 4, flexShrink: 0,
          border: `1px solid ${meta.color}66`, borderRadius: 999, padding: '0 6px',
          fontSize: 9.5, lineHeight: '15px', color: meta.color, whiteSpace: 'nowrap',
        },
        title: `Статус: ${meta.label}`,
      },
        h('span', { style: { width: 5, height: 5, borderRadius: 3, background: meta.color, flexShrink: 0 } }),
        meta.label)
    }

    // Строка автодействия: сверху статус, имя, расписание; ниже агент, последний
    // и следующий запуск. Раскрытие — что делает, источник и команда проверки.
    // Метка относится к записи. Код отображения входит в пакет обновлений.
    function Layer({ source, shared = false }) {
      return h('span', { title: source, style: { ...small, fontSize: 10.5, overflowWrap: 'anywhere' } },
        (shared ? 'Общее' : 'Личное') + ' · ' + source)
    }

    function AutoRow(props) {
      const item = props.item || {}
      const source = SOURCE_KIND[item.source && item.source.kind] || (item.source && item.source.kind) || '—'
      const lastText = item.last_run ? agentMoment(item.last_run) : '—'
      const nextText = item.next_run ? agentMoment(item.next_run) : '—'
      // Всё, что не «ок», видно без раскрытия: цветная рамка и полоса слева.
      const meta = AUTO_STATUS[item.status] || AUTO_STATUS.unknown
      const needsLook = ['attention', 'stale', 'unknown'].includes(item.status)
      return h('details', {
        style: {
          border: `1px solid ${needsLook ? `${meta.color}99` : 'rgba(128,128,128,.2)'}`,
          borderLeft: `3px solid ${needsLook ? meta.color : 'rgba(128,128,128,.2)'}`,
          borderRadius: 8, padding: '4px 6px',
          background: needsLook ? `${meta.color}14` : 'transparent',
        },
      },
        h('summary', { className: 'ahp-summary', style: { display: 'grid', gap: 2, minWidth: 0 } },
          h('div', { style: { display: 'flex', alignItems: 'center', gap: 6, minWidth: 0, flexWrap: 'wrap' } },
            autoStatusPill(item.status),
            h(Layer, { source: 'config/autotasks.yaml' }),
            h('span', {
              style: { fontWeight: 600, fontSize: 11.5, overflowWrap: 'anywhere' },
            }, item.name || item.id),
            h('span', { style: { ...muted, fontSize: 10, marginLeft: 'auto', whiteSpace: 'nowrap' } },
              item.when_text || item.next_text || '')),
          h('div', { style: { display: 'flex', gap: 8, flexWrap: 'wrap', fontSize: 10.5, ...muted } },
            h('span', null, 'агент: ', item.agent_name || item.agent),
            h('span', { className: 'ahp-num' }, 'последний: ', lastText, item.last_text ? ` · ${item.last_text}` : ''),
            h('span', { className: 'ahp-num' }, 'следующий: ', nextText))),
        h('div', {
          style: { display: 'grid', gap: 3, fontSize: 11, paddingTop: 5, marginTop: 4, borderTop: '1px solid rgba(128,128,128,.18)' },
        },
          item.what ? h('div', null, item.what) : null,
          h('div', { style: { ...muted, fontSize: 10.5 } },
            'источник: ', source, item.source && item.source.script ? ` · ${item.source.script}` : ''),
          item.detail ? h('div', { style: { color: AUTO_STATUS.attention.color, fontSize: 10.5 } }, 'проблема: ', item.detail) : null,
          item.check
            ? h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline', flexWrap: 'wrap' } },
                h('span', { style: { ...muted, flexShrink: 0, fontSize: 10.5 } }, 'проверка:'),
                h('code', { style: { fontFamily: mono, fontSize: 10.5, overflowWrap: 'anywhere' } }, item.check),
                h('button', {
                  type: 'button',
                  className: 'ahp-link',
                  onClick: () => props.onCopy(item.check),
                  title: 'Скопировать команду проверки',
                  'aria-label': `Скопировать команду проверки ${item.name || item.id}`,
                  style: { ...muted, fontSize: 10.5 },
                }, '⧉'))
            : null,
          item.open
            ? h('button', {
                type: 'button',
                className: 'ahp-link',
                onClick: () => props.onOpenFile(item.open),
                title: 'Открыть docs/BACKGROUND_TASKS.md: как проверить и восстановить',
                style: { ...muted, fontSize: 10.5, justifySelf: 'start' },
              }, 'как проверить и восстановить →')
            : null))
    }

    export function agentActivityIndicator(group){
      const rows=group?.active||[]
      if(rows.some(x=>x.state==='active'&&!x.stale&&!x.r.dotSourceLost))return {color:'#51e59a',label:'Есть свежий подтверждённый сигнал'}
      if(rows.some(x=>x.state==='error'))return {color:'#e26e70',label:'Есть сигнал ошибки'}
      if(rows.some(x=>x.state==='wait'))return {color:'#a78bfa',label:'В ожидании'}
      if(rows.some(x=>x.state==='active'))return {color:'#8798ad',label:'Работа по сохранённому статусу; свежий сигнал не подтверждён'}
      if(rows.length)return {color:'#8798ad',label:'Сигнал устарел или статус неизвестен'}
      if(group?.ended?.length)return {color:'#8798ad',label:'Есть завершённые наблюдения; сейчас активность не подтверждена'}
      return {color:'#8798ad',label:'Нет подтверждённой активности'}
    }
    function AgentCard(props) {
      const agent = props.agent || {}
      const tasks = agent.tasks || {}
      const observed=props.hasSignals?agentActivityIndicator(props.activity):null
      const dot = observed?.color || ROOM_DOT[agent.room] || '#8a8a8a'
      return h('button', {
        type: 'button',
        className: 'ahp-btn' + (props.compact ? ' ahp-team-card' : ''),
        onClick: () => props.onOpen(agent.id),
        title: `Агент ${agent.name} — роль, навыки, знания, задачи и история`,
        'aria-label': `Агент ${agent.name}: роль, навыки, знания, задачи и история`,
        style: {
          ...cardStyle, display: 'grid', gap: 3, width: '100%', textAlign: 'left',
          color: 'inherit', font: 'inherit', cursor: 'pointer',
        },
      },
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 } },
          h('span', { className:observed?'ahp-agent-signal-dot':undefined,title:observed?.label,'aria-label':observed?.label,style: { width: 8, height: 8, borderRadius: 4, background: dot, flexShrink: 0 } }),
          h('span', { style: { fontWeight: 600, fontSize: 12.5 } }, agent.name || agent.id),
          h('span', { style: { ...muted, fontSize: 10, marginLeft: 'auto', whiteSpace: 'nowrap' } },
            agent.room_label || '')),
        !props.compact && h(Layer, { source: 'agents/office.json' }),
        h('div', { style: { fontSize: props.compact ? 12 : 11.5 } }, agent.role || agent.title || ''),
        !props.compact && agent.mission
          ? h('div', {
              style: {
                ...small, fontSize: 10.5, display: '-webkit-box', WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical', overflow: 'hidden',
              },
            }, plainText(agent.mission))
          : null,
        h('div', { style: { display: 'flex', gap: 8, flexWrap: 'wrap', fontSize: 10.5, ...muted } },
          h('span', { className: 'ahp-num' }, `задачи: ${tasks.total || 0}`),
          h('span', { className: 'ahp-num' }, `навыки: ${(agent.skills || []).length}`),
          !props.compact && h('span', { className: 'ahp-num' }, `знания: ${(agent.knowledge || []).length}`),
          !props.compact && h('span', { className: 'ahp-num' }, `события: ${(agent.history || []).length}`)))
    }

    // Порядок строк: сначала то, что требует человека, потом «нет данных», потом «ок».
    const AUTO_RANK = { attention: 0, stale: 0, unknown: 1, planned: 2, ok: 2, disabled: 3 }

    // Подпись флагов — теми же словами, что статусы строк: иначе «внимание: 1»
    // не находится в списке, где та же строка подписана «нет данных».
    function autoFlagText(problems, unknown) {
      return [
        problems ? `внимание: ${problems}` : '',
        unknown ? `нет данных: ${unknown}` : '',
      ].filter(Boolean).join(' · ')
    }

    const agentRoleKey=id=>id==='coordinator'?'conductor':id
    function groupedAgentActivity(model){
      const groups=new Map()
      const get=r=>{const id=agentRoleKey(r.role);if(!groups.has(id))groups.set(id,{id,name:r.name||r.role,active:[],ended:[],quiet:[]});return groups.get(id)}
      for(const row of model?.activities||[])get(row.r).active.push(row)
      for(const r of model?.ended||[])get(r).ended.push(r)
      for(const r of model?.quiet||[])get(r).quiet.push(r)
      return groups
    }
    const CAPABILITY_LABEL=Object.freeze({technician:'Инфраструктура','model-watch':'Модели ИИ',backup:'Резервные копии'})
    const capabilityName=r=>r?.role==='technician'?CAPABILITY_LABEL[r.source_role??'technician']:undefined
    const ROLE_PROVIDER_LABEL={dot:'Dot',codex:'Codex',deepseek:'DeepSeek',claude:'Claude',opencode:'OpenCode',local:'Локально',other:'Другой исполнитель'}
    function AgentActivity({group,openCard,showName=false}){
      if(!group)return null
      return h('div',{className:'ahp-role-activity','data-agent-role':group.id},showName&&h('strong',null,group.name),
        group.active.map(({r,state,label,id,target,stale})=>h(target?.path?'button':'span',{key:r.key||r.role,type:target?.path?'button':undefined,className:'roleStripItem','data-agent-state':state,title:stale&&Number.isFinite(r.heartbeat)?'Последний сигнал '+new Date(r.heartbeat).toLocaleString('ru-RU'):undefined,onClick:target?.path?()=>openCard(target):undefined},h('i',{'aria-hidden':true}),capabilityName(r)&&h('span',null,capabilityName(r)),h('span',null,label),Object.hasOwn(ROLE_PROVIDER_LABEL,r.client)&&h('span',null,ROLE_PROVIDER_LABEL[r.client]),id&&h('span',{className:'roleStripRef'},id))),
        group.ended.length>0&&h('details',null,h('summary',null,'Завершено · '+group.ended.length),group.ended.map(r=>h('div',{key:r.key||r.role},[capabilityName(r),r.task_id,r.plan_id,Number.isFinite(r.heartbeat)?new Date(r.heartbeat).toLocaleString('ru-RU'):null].filter(Boolean).join(' · ')))),
        group.quiet.length>0&&h('span',{className:'ahp-role-quiet'},group.id==='technician'?group.quiet.map(r=>capabilityName(r)).filter(Boolean).join(' · ')+' · Нет отдельного сигнала':'Нет отдельного сигнала'))
    }
    function AgentsView(props) {
      const data = props.data || {}
      const summary = data.summary || {}
      const [agentQuery, setAgentQuery] = React.useState('')
      const [section, setSection] = React.useState(props.initialSection || 'agents')
      const needle = agentQuery.trim().toLowerCase()
      const matches = fields => fields.filter(Boolean).join(' ').toLowerCase().includes(needle)
      const agents = (data.agents || []).filter(a =>
        matches([a.name, a.id, a.role, a.title, a.mission, ...(a.skills || []).map(s => s.name || s.id || s)]))
      const roleGroups=props.roleGroups||new Map(),allAgentKeys=new Set((data.agents||[]).map(a=>agentRoleKey(a.id)))
      const autotasks = data.autotasks || []
      const onlyFlagged = section === 'issues'
      const problems = autotasks.filter(item => item.status === 'attention' || item.status === 'stale').length
      const unknown = autotasks.filter(item => item.status === 'unknown').length
      const flagged = problems + unknown
      const flagText = autoFlagText(problems, unknown) || (autotasks.length ? 'все в норме' : 'нет данных')
      const rank = item => (AUTO_RANK[item.status] === undefined ? 2 : AUTO_RANK[item.status])
      const rows = (onlyFlagged ? autotasks.filter(item => ['attention', 'stale', 'unknown'].includes(item.status)) : autotasks)
        .filter(item => matches([item.name, item.id, item.agent_name, item.agent, item.when_text, item.next_text]))
        .sort((left, right) => rank(left) - rank(right))

      const stats = [
        ['агентов', summary.agents, ''],
        ['автодействий', summary.auto_total, ''],
        ['задач в зоне', summary.open_tasks, ''],
        ['событий за 7 дней', summary.events_7d, ''],
      ]
      return h(React.Fragment, null,
        !props.embedded && h('div', { className: 'ahp-kpis' },
          stats.map(([label, value, note]) => h('div', {
            key: label,
            style: { ...cardStyle, display: 'grid', gap: 0, padding: '5px 7px', minWidth: 0 },
          },
            h('div', { style: { fontFamily: mono, fontSize: 18, lineHeight: 1.1, ...numberStyle } },
              value === undefined || value === null ? '—' : value),
            h('div', { style: { fontSize: 9.5, ...muted, lineHeight: 1.25 } }, label),
            note ? h('div', { style: { fontSize: 9, ...muted, lineHeight: 1.3 } }, note) : null))),

        !props.embedded && h(FilterBar, { label: 'Что показать у агентов', value: section, onChange: key => { setSection(key); setAgentQuery('') },
          entries: [['agents', 'Команда'], ['auto', 'Автоматизации'], ['issues', 'Проверить · ' + flagged]] }),
        h(SearchBox, { label: section === 'agents' ? 'Имя, роль или навык' : 'Действие, агент или расписание', value: agentQuery, onChange: setAgentQuery }),
        section !== 'agents' && h(PanelSection, {
          title: 'Автоматические действия',
          dot: DATA.api,
          ariaLabel: 'Автоматические действия',
          right: h('div', { style: { fontSize: 10.5, ...muted } },
            autotasks.length
              ? `${onlyFlagged || needle ? `${rows.length} из ${autotasks.length}` : autotasks.length} · ${flagText}`
              : 'нет'),
        },
          rows.length
            ? h('div', { style: { display: 'flex', flexDirection: 'column', gap: 3 } },
                [['common', 'Общие · AI-Hub'], ['local', 'Локальные · этот компьютер']].map(([scope, title]) => {
                  const group = rows.filter(item => (item.scope || 'common') === scope)
                  if (!group.length) return null
                  return h('div', { key: scope, style: { display: 'flex', flexDirection: 'column', gap: 3 } },
                    h('h4', { style: { margin: '6px 0', fontSize: 11, ...muted } }, title),
                    group.map(item => h(AutoRow, {
                      key: item.id, item, onCopy: props.onCopy, onOpenFile: props.onOpenFile,
                    })))
                }))
            : h('div', { style: { ...muted, fontSize: 11.5 } },
                autotasks.length
                  ? needle ? 'Нет подходящих действий' : 'Нет сигналов для проверки'
                  : 'Автодействия не описаны в config/autotasks.yaml'),
          h('div', { style: { ...muted, fontSize: 10.5 } },
            'Общие и локальные расписания описаны в отдельных реестрах.')),

        section === 'agents' && h(PanelSection, {
          title: 'Команда',
          dot: DATA.ok,
          ariaLabel: 'Команда агентов',
          right: h('div', { style: { fontSize: 10.5, ...muted } }, agents.length ? `${agents.length}` : 'нет'),
        },
          agents.length || [...roleGroups.values()].some(g=>!allAgentKeys.has(g.id)&&matches([g.name,g.id]))
            ? h('div', { className: props.embedded ? 'ahp-team-grid' : '', style: { display: props.embedded ? 'grid' : 'flex', flexDirection: 'column', gap: 6 } },
                agents.map(agent => props.roleGroups?h('div',{key:agent.id,className:'ahp-team-entry'},h(AgentCard,{agent,onOpen:props.onOpenAgent,compact:props.embedded,hasSignals:true,activity:roleGroups.get(agentRoleKey(agent.id))}),h(AgentActivity,{group:roleGroups.get(agentRoleKey(agent.id)),openCard:props.openCard})):h(AgentCard,{key:agent.id,agent,onOpen:props.onOpenAgent,compact:props.embedded})),
                [...roleGroups.values()].filter(g=>!allAgentKeys.has(g.id)&&matches([g.name,g.id])).map(g=>h('div',{key:g.id,className:'ahp-team-entry'},h(AgentActivity,{group:g,openCard:props.openCard,showName:true}))))
            : h('div', { style: { ...muted, fontSize: 11.5 } }, needle ? 'Агенты не найдены' : 'Агенты не описаны в agents/office.json')))
    }

    // Небольшой список внутри детали агента: раздел с точкой и пунктами.
    function AgentList(props) {
      return h(PanelSection, {
        title: props.title,
        dot: props.dot,
        ariaLabel: props.title,
        right: props.right || null,
      },
        props.items && props.items.length
          ? h('div', { style: { display: 'grid', gap: 4 } },
              props.items.map((text, index) => h('div', {
                key: index,
                style: { display: 'flex', gap: 6, alignItems: 'baseline', fontSize: 11.5 },
              },
                h('span', { style: { width: 4, height: 4, borderRadius: 2, background: props.dot || '#8a8a8a', flexShrink: 0, marginTop: 5 } }),
                h('span', null, plainText(text)))))
          : h('div', { style: { ...muted, fontSize: 11 } }, props.empty || 'нет'))
    }

    function AgentDetail(props) {
      const agent = props.agent || {}
      const tasks = agent.tasks || {}
      const openTasks = tasks.open || []
      const recentTasks = tasks.recent || []
      const skills = agent.skills || []
      const knowledge = agent.knowledge || []
      const history = agent.history || []
      const auto = (props.autotasks || []).filter(item => item.agent === agent.id)
      const dot = ROOM_DOT[agent.room] || '#8a8a8a'
      return h(React.Fragment, null,
        h('section', { style: { ...cardStyle, display: 'grid', gap: 4 }, 'aria-label': `Агент ${agent.name}` },
          h('div', { style: { display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 } },
            h('span', { style: { width: 9, height: 9, borderRadius: 5, background: dot, flexShrink: 0 } }),
            h('strong', { style: { fontSize: 14 } }, agent.name || agent.id),
            h('span', { style: { ...muted, fontSize: 10.5 } }, agent.room_label || ''),
            h('button', {
              type: 'button',
              className: 'ahp-link',
              onClick: () => props.onOpenFile(agent.profile || agent.open),
              title: `Открыть профиль ${agent.profile || agent.open}`,
              style: { ...muted, fontSize: 10.5, marginLeft: 'auto' },
            }, 'профиль →')),
          h('div', { style: { fontSize: 11.5, ...muted } }, agent.title || ''),
          agent.mission ? h('div', { style: { fontSize: 12 } }, plainText(agent.mission)) : null),

        h(AgentList, { title: 'Что делает', dot: DATA.ok, items: agent.does || [] }),
        h(AgentList, { title: 'Чего не делает', dot: DATA.danger, items: agent.does_not || [] }),

        h(PanelSection, {
          title: 'Навыки',
          dot: DATA.codex,
          ariaLabel: 'Навыки агента',
          right: h('div', { style: { fontSize: 10.5, ...muted } }, skills.length ? `${skills.length}` : 'нет'),
        },
          skills.length
            ? h('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 4 } },
                skills.map(skill => h('button', {
                  key: skill.name,
                  type: 'button',
                  className: 'ahp-chip ahp-btn',
                  onClick: () => props.onOpenFile(skill.path),
                  title: `${skill.title || skill.name} · уровень ${skill.level || '?'} · ${skill.cost || '?'}\n${plainText(skill.description)}`,
                  style: { background: 'transparent', color: 'inherit', cursor: 'pointer', textAlign: 'left' },
                },
                  h('span', { style: { fontWeight: 600 } }, skill.name),
                  h('span', { style: { ...muted, marginLeft: 4 } }, `${skill.level || '?'} · ${skill.cost || '?'}`))))
            : h('div', { style: { ...muted, fontSize: 11 } }, 'Навыки не привязаны')),

        h(PanelSection, {
          title: 'Знания',
          dot: DATA.warn,
          ariaLabel: 'Знания агента',
          right: h('div', { style: { fontSize: 10.5, ...muted } }, knowledge.length ? `${knowledge.length}` : 'нет'),
        },
          knowledge.length
            ? h('div', { style: { display: 'flex', flexDirection: 'column', gap: 3 } },
                knowledge.map(doc => h('button', {
                  key: doc.path || doc.name,
                  type: 'button',
                  className: 'ahp-btn',
                  onClick: () => props.onOpenFile(doc.path),
                  title: `Открыть ${doc.path}`,
                  style: { display: 'grid', gap: 1, width: '100%', textAlign: 'left', color: 'inherit', font: 'inherit', padding: '2px 3px', borderRadius: 5 },
                },
                  h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline' } },
                    h('span', { style: { fontSize: 11.5, fontWeight: 600 } }, doc.title || doc.name),
                    h('span', { style: { ...muted, fontSize: 9.5, marginLeft: 'auto', whiteSpace: 'nowrap' } },
                      `${doc.type || '?'}${doc.updated ? ` · ${isoDateText(doc.updated)}` : ''}`)),
                  doc.description ? h('div', { style: { ...small, fontSize: 10 } }, plainText(doc.description)) : null)))
            : h('div', { style: { ...muted, fontSize: 11 } }, 'Знания не привязаны')),

        h(PanelSection, {
          title: 'Задачи в зоне',
          dot: DATA.api,
          ariaLabel: 'Задачи в зоне агента',
          right: h('div', { style: { fontSize: 10.5, ...muted } }, `открытых: ${tasks.total || 0}`),
        },
          openTasks.length
            ? h('div', { style: { display: 'flex', flexDirection: 'column', gap: 1 } },
                openTasks.map(task => h('button', {
                  key: task.id,
                  type: 'button',
                  className: 'ahp-btn',
                  onClick: () => props.onOpenTask(task.id),
                  title: `${task.id} — открыть детализацию задачи`,
                  style: { display: 'flex', gap: 6, alignItems: 'baseline', width: '100%', textAlign: 'left', color: 'inherit', font: 'inherit', padding: '2px 3px' },
                },
                  taskChip(task),
                  h('span', { style: { fontFamily: mono, fontSize: 10.5, whiteSpace: 'nowrap', flexShrink: 0 } }, task.id),
                  h('span', { style: { fontSize: 11, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, task.title))))
            : h('div', { style: { ...muted, fontSize: 11 } }, 'Открытых задач в зоне нет'),
          !openTasks.length && recentTasks.length
            ? h('div', { style: { ...muted, fontSize: 10.5 } }, `последняя работа: ${recentTasks[0].id} · ${recentTasks[0].status}`)
            : null),

        h(PanelSection, {
          title: 'Последние действия',
          dot: '#8a8a8a',
          ariaLabel: 'Последние действия агента',
          right: h('div', { style: { fontSize: 10.5, ...muted } }, history.length ? `${history.length} за 30 дн.` : 'нет'),
        },
          history.length
            ? h('div', { style: { display: 'flex', flexDirection: 'column', gap: 2 } },
                history.map((event, index) => h('div', {
                  key: `${event.ts}-${index}`,
                  style: { display: 'grid', gridTemplateColumns: 'auto minmax(0, 1fr)', gap: '0 7px', alignItems: 'baseline', fontSize: 11 },
                },
                  h('span', { style: { fontFamily: mono, fontSize: 9.5, ...muted, whiteSpace: 'nowrap' } }, agentMoment(event.at || event.ts)),
                  h('div', { style: { minWidth: 0 } },
                    h('span', { style: { fontWeight: 600 } }, event.label || event.action),
                    event.task ? h('span', { style: { ...muted } }, ` · ${event.task}`) : null,
                    event.title ? h('span', { style: { ...muted } }, ` · ${event.title}`) : null,
                    event.detail ? h('div', { style: { ...muted, fontSize: 10 } }, plainText(event.detail)) : null))))
            : h('div', { style: { ...muted, fontSize: 11 } }, 'Событий за 30 дней нет')),

        h(PanelSection, {
          title: 'Автоматические действия',
          dot: DATA.api,
          ariaLabel: 'Автоматические действия агента',
          right: h('div', { style: { fontSize: 10.5, ...muted } }, auto.length ? `${auto.length}` : 'нет'),
        },
          auto.length
            ? h('div', { style: { display: 'flex', flexDirection: 'column', gap: 3 } },
                auto.map(item => h(AutoRow, { key: item.id, item, onCopy: props.onCopy, onOpenFile: props.onOpenFile })))
            : h('div', { style: { ...muted, fontSize: 11 } }, 'К агенту не привязано автоматических действий')))
    }

    // ------------------------------------------------------------ проекты

    // Вкладка «Проекты»: портфель и карточка проекта. Каталог и агрегаты готовит
    // tools/projects.py (storage/projects.json). Рубли панель считает теми же
    // функциями rubByDay/rates_daily, что и остальные деньги: второй арифметики
    // курсов в панели нет, а где данных нет — «нет данных», а не ноль.
    const PROJECT_PERIODS = [['7', '7 дн.'], ['30', '30 дн.'], ['90', '90 дн.'], ['all', 'всё']]
    const ATTENTION_COLOR = {
      blocked: '#c0473b', owner: '#c07a1e', stale: '#c08a1e', spend: '#3b82c4',
    }
    const PROJECT_GREY = '#8a8a8a'
    const PROJECT_ACTIVE_DAYS = 30

    function projectBlock(project, period) {
      return project?.periods?.[period] || (period === 'all' ? project?.money : null)
    }

    function coverageNotes(gaps) {
      const result = []
      if (gaps?.unknown_price) result.push('цена модели не определена для ' + gaps.unknown_price + ' сесс.')
      if (gaps?.missing_week) result.push('нет пары замеров недельного окна Codex для ' + gaps.missing_week + ' сесс.')
      return result
    }

    function periodMoney(block, rates, ratesDaily, perPercent) {
      const rub = rubByDay(block?.days, rates, ratesDaily, block?.money)
      const codexPoints = block?.codex_week || 0
      const codex = codexPoints && Number.isFinite(perPercent) && perPercent > 0
        ? codexPoints * perPercent : null
      const missing = rub.missing.map(code => 'курс ' + code)
      if (codexPoints && codex === null) missing.push('цена п.п. Codex')
      const gaps = block?.estimate_gaps

      if (!gaps && ((block?.codex_5h && !codexPoints)
        || block?.days?.some(day => day.codex_5h && !day.codex_week))) {
        missing.push('доля недельного окна Codex')
      }
      return {
        api: rub.any ? rub.amount : null,
        codex,
        codexPoints,
        missing: [...missing, ...coverageNotes(gaps)],
        basicMissing: missing,
        gaps,
        apiMissing: rub.missing.length > 0,
        map: block?.money || {},
        sessions: block?.sessions ?? null,
        total: !rub.any && codex === null ? null : rub.amount + (codex ?? 0),
      }
    }

    function hasProjectMoney(money) {
      return money.total !== null || money.missing.length > 0
    }

    function projectMoneyText(money) {
      return money.total === null ? '—' : rubAmount(money.total)
    }

    function projectApiText(money) {
      return money.api !== null && !money.apiMissing ? rubAmount(money.api) : moneyMap(money.map)
    }

    function projectCodexText(money) {
      if (money.codex !== null) return rubAmount(money.codex)
      return money.codexPoints ? points(money.codexPoints) : '—'
    }

    function projectMoneyTitle(money) {
      return ['API ' + rubAmount(money.api), 'оценка Codex ' + rubAmount(money.codex),
        money.missing.length ? 'Не хватает: ' + money.missing.join(', ') : '']
        .filter(Boolean).join(' · ')
    }

    function sumProjectMoney(values) {
      const known = values.filter(value => value.total !== null)
      const gaps = { unknown_price: 0, missing_week: 0 }
      for (const value of values) {
        for (const field of Object.keys(gaps)) gaps[field] += value.gaps?.[field] || 0
      }
      return {
        total: known.length ? known.reduce((sum, value) => sum + value.total, 0) : null,
        api: values.some(value => value.api !== null) ? values.reduce((sum, value) => sum + (value.api ?? 0), 0) : null,
        codex: values.some(value => value.codex !== null) ? values.reduce((sum, value) => sum + (value.codex ?? 0), 0) : null,
        missing: [...new Set(values.flatMap(value => value.basicMissing || value.missing)), ...coverageNotes(gaps)],
      }
    }


    function ProjectInfoIcon() {
      return h('svg', { width: 14, height: 14, viewBox: '0 0 16 16',
        fill: 'none', stroke: 'currentColor', strokeWidth: 1.25, strokeLinecap: 'round',
        focusable: 'false', 'aria-hidden': 'true', style: { display: 'block' } },
        h('circle', { cx: 8, cy: 8, r: 6.15 }),
        h('path', { d: 'M8 7.6v3.25' }),
        h('circle', { cx: 8, cy: 5.15, r: 0.68, fill: 'currentColor', stroke: 'none' }))
    }

    function ProjectCostGuide(props) {
      return h('aside', { 'aria-label': 'Как считаются расходы', style: { ...cardStyle, minWidth: 0, padding: '7px 9px' } },
        h('strong', { style: { fontSize: 12 } }, 'Как считаются расходы'),
        h('div', { style: { ...small, lineHeight: 1.4, marginTop: 3 } },
          'Итого = учтённые расходы API в рублях + оценка использования Codex. Это не сумма списаний.'),
        h('details', { style: { ...small, marginTop: 3 } },
          h('summary', { style: { cursor: 'pointer' } }, 'Курсы, подписка и неполные данные'),
          h('ul', { style: { paddingLeft: 17, margin: '4px 0', lineHeight: 1.5 } },
            h('li', null, 'API: по курсу ЦБ на день расхода; если в истории курса нет, используется запасной курс.'),
            h('li', null, 'Codex: прирост недельного лимита в п.п. × стоимость 1 п.п. (месячная цена подписки ÷ среднее число недель ÷ 100). Платёж за подписку отдельно не прибавляется.',
              Number.isFinite(props.perPercent) && props.perPercent > 0
                ? ' Сейчас 1 п.п. ≈ ' + rubAmount(props.perPercent) + '.' : ''),
            h('li', null, 'Значок информации у суммы раскрывает, чего не хватает. Неоценённые расходы не входят в итог; прочерк означает, что суммы нет.'),
            h('li', null, 'Общий итог включает строку «без проекта». Фильтр списка проектов общий итог не меняет.'))))
    }

    function ProjectAmount(props) {
      const money = props.money
      const [opened, setOpened] = React.useState(false)
      const missing = money.missing.length > 0
      const title = props.title || projectMoneyTitle(money)
      const flagTitle = (money.total === null ? 'Нет оценки. ' : 'Неполная оценка. ') + title
      const badgeStyle = { display: 'inline-flex', alignItems: 'center', verticalAlign: 'middle', lineHeight: 1, ...muted, flexShrink: 0 }
      return h('span', { style: { display: 'inline-flex', gap: 4, alignItems: 'baseline',
        flexWrap: 'wrap', justifyContent: props.alignEnd ? 'flex-end' : 'flex-start', minWidth: 0 } },
        h('span', { title, style: { whiteSpace: 'nowrap' } }, projectMoneyText(money)),
        missing ? (props.passive
          ? h('span', { role: 'img', 'aria-label': flagTitle, title: flagTitle, style: badgeStyle }, h(ProjectInfoIcon))
          : h('button', { type: 'button', className: 'ahp-btn', 'aria-label': flagTitle,
              'aria-expanded': opened, title: flagTitle, onClick: () => setOpened(!opened),
              style: { ...badgeStyle, padding: '3px 4px', borderRadius: 5, cursor: 'pointer' } }, h(ProjectInfoIcon))) : null,
        missing && opened && !props.passive ? h('span', { style: { ...small, ...muted, flexBasis: '100%',
          whiteSpace: 'normal', textAlign: 'left', fontFamily: 'inherit', lineHeight: 1.35 } }, flagTitle) : null)
    }

    function projectTraffic(project) {
      const reasons = (project && project.attention) || []
      const codes = reasons.map(item => item.code)
      if (codes.indexOf('blocked') >= 0) return { color: '#c0473b', label: 'блок', reasons }
      if (codes.indexOf('owner') >= 0) return { color: '#c07a1e', label: 'ждёт вас', reasons }
      if (codes.length) return { color: '#c08a1e', label: 'внимание', reasons }
      const tasks = (project && project.tasks) || {}
      const plans = (project && project.plans) || {}
      if (tasks.open || plans.draft || plans.active) return { color: '#2e9e6b', label: 'в норме', reasons }
      return { color: PROJECT_GREY, label: 'нет активности', reasons }
    }

    function projectIsActive(project) {
      const tasks = (project && project.tasks) || {}
      const plans = (project && project.plans) || {}
      const last = project && project.activity ? project.activity.last : null
      return Boolean(tasks.open || plans.draft || plans.active
        || (last && Date.now() - last * 1000 <= PROJECT_ACTIVE_DAYS * 86400000))
    }

    function ProjectPeriodTabs(props) {
      return h('div', {
        role: 'group',
        'aria-label': 'Период проектов',
        style: { display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 3 },
      },
        PROJECT_PERIODS.map(([key, label]) => h('button', {
          key,
          type: 'button',
          className: 'ahp-btn',
          onClick: () => props.onChange(key),
          'aria-pressed': props.value === key ? 'true' : 'false',
          title: key === 'all' ? 'Всё время, пока есть журналы сессий' : `Задачи и деньги за ${label}`,
          style: {
            border: '1px solid rgba(128,128,128,.32)', borderRadius: 7, cursor: 'pointer',
            font: 'inherit', padding: '3px 2px', fontSize: 11.5, textAlign: 'center',
            background: props.value === key ? 'rgba(128,128,128,.22)' : 'transparent',
            color: 'inherit',
            fontWeight: props.value === key ? 600 : 400,
            opacity: props.value === key ? 1 : 0.78,
          },
        }, label)))
    }

    function ProjectPulse(props) {
      const values = [
        { label: 'проектов', value: String(props.total), hint: `с активностью ${props.active}` },
        { label: 'в рабочем цикле', value: String(props.wip), hint: 'включая проверку и ожидание' },
        { label: 'ждут меня', value: String(props.waiting), hint: 'задачи и планы' },
        { label: 'за период', value: h(ProjectAmount, { money: props.money }) },
      ]
      return h('div', {
        className: 'ahp-kpis',
        'aria-label': 'Пульс проектов',
      }, values.map(item => h(StatBox, {
        key: item.label, label: item.label, value: item.value, hint: item.hint,
      })))
    }

    function ProjectMoneyRows(props) {
      const rows = props.rows
      if (!rows.length) return h('div', { style: { ...muted, fontSize: 11.5 } }, 'Данных о деньгах нет')
      const max = Math.max(0, ...rows.map(row => row.value.total || 0)) || 1
      return h('div', { style: { display: 'grid', gap: 3 } },
        rows.map(row => h('div', { key: row.key, style: { display: 'grid', gap: 2, minWidth: 0 } },
          h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline', minWidth: 0 } },
            h('span', { style: { ...small, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } },
              row.label),
            h('span', {
              style: { marginLeft: 'auto', fontFamily: mono, fontSize: 11, ...numberStyle, flexShrink: 0 },
              title: row.title,
            }, h(ProjectAmount, { money: row.value, title: row.title, alignEnd: true }))),
          row.note ? h('div', { style: { ...muted, fontSize: 10, marginTop: -1 } }, row.note) : null,
          row.value.total === null ? null : h('div', {
            role: 'img',
            'aria-label': `Деньги: ${row.label}`,
            style: { height: 4, borderRadius: 2, background: DATA.track, overflow: 'hidden' },
          },
            h('div', {
              style: {
                width: `${Math.round(((row.value.total || 0) / max) * 100)}%`, height: '100%',
                background: row.color || DATA.api,
              },
            })))))
    }

    function ProjectsView(props) {
      const data = props.data
      const [query, setQuery] = React.useState('')
      const [projectFilter, setProjectFilter] = React.useState('auto')
      const [sort, setSort] = React.useState('priority')
      if (!data || !Array.isArray(data.projects)) {
        return h('div', { style: { ...cardStyle, display: 'grid', gap: 4 } },
          h('div', { style: { fontSize: 12 } }, 'Раздел «Проекты» ещё не собран.'),
          h('div', { style: { ...muted, fontSize: 11 } },
            'Сборщик читает паспорта, задачи, планы и журнал; деньги берутся из storage/spend.json.'),
          h('code', { style: { fontFamily: mono, fontSize: 11 } },
            'py -3 -B tools/projects.py --out storage/projects.json'))
      }
      const period = props.period
      const periodKey = PROJECT_PERIODS.some(([key]) => key === period) ? period : '30'
      const all = data.projects
      const getMoney = block => periodMoney(block, props.rates, props.ratesDaily, props.perPercent)
      const blocksById = new Map(all.map(project => [project.id, projectBlock(project, periodKey)]))
      const moneyById = new Map([...blocksById].map(([id, block]) => [id, getMoney(block)]))
      const needle = query.trim().toLowerCase()
      const currentActive=p=>{const c=projectTaskCounts(props.openTasks,p.id,props.countsKnown);return c?c.owner+c.running+c.waiting>0||projectIsActive(p):projectIsActive(p)}
      const effectiveFilter=projectFilter==='auto'?'all':projectFilter
      const visible = all.filter(project => {
        if (effectiveFilter === 'active' && !currentActive(project)) return false
        if (effectiveFilter === 'issues' && !(project.attention||[]).some(r=>!['owner','blocked'].includes(r.code)) && !((props.openTasks||[]).some(t=>props.countsKnown&&t.project===project.id&&(taskWorkflowState(t)==='owner'||t.status==='BLOCKED')))) return false
        if (!needle) return true
        return [project.id, project.title, project.workdir, project.passport]
          .filter(Boolean).join(' ').toLowerCase().indexOf(needle) >= 0
      })
      const countsFor=p=>projectTaskCounts(props.openTasks,p.id,props.countsKnown);
      const priority=p=>{const c=countsFor(p);return c?.owner?4:c?.running?3:c?.waiting?2:p.attention?.length?1:0};
      visible.sort((a, b) => (sort === 'money'
        ? (moneyById.get(b.id).total ?? -1) - (moneyById.get(a.id).total ?? -1)
        : sort === 'recent' ? 0 : priority(b) - priority(a)) || (b.activity?.last || 0) - (a.activity?.last || 0))
      const looseBlock = data.unattributed?.periods?.[periodKey]
        || (periodKey === 'all' ? data.unattributed : null)
      const unattributed = getMoney(looseBlock)
      const portfolioMoney = sumProjectMoney([...moneyById.values(), unattributed])
      if ([...blocksById.values()].some(block => !block) || (data.unattributed && !looseBlock)) {
        portfolioMoney.missing.push('данные части портфеля за период')
      }
      const periodText = (PROJECT_PERIODS.find(([key]) => key === periodKey) || [null, '30 дн.'])[1]
      const moneyRows = all.map(project => {
        const value = moneyById.get(project.id)
        return {
          key: 'p-' + project.id,
          label: project.title || project.id,
          title: [project.id, (value.sessions ?? '—') + ' сессий', projectMoneyTitle(value)].join(' · '),
          value,
        }
      }).filter(row => hasProjectMoney(row.value))
      // Сессии без номера задачи уже входят в by_project.
      if (unattributed.sessions || hasProjectMoney(unattributed)) {
        const folders = Array.isArray(data.unattributed?.folders) ? data.unattributed.folders : []
        moneyRows.push({
          key: 'unattributed',
          label: 'без проекта',
          note: folders.length ? 'папки: ' + folders.join(', ') : '',
          title: (unattributed.sessions ?? '—') + ' сессий рабочих папок без паспорта проекта · '
            + projectMoneyTitle(unattributed),
          value: unattributed,
          color: PROJECT_GREY,
        })
      }
      moneyRows.sort((a, b) => (b.value.total ?? -Infinity) - (a.value.total ?? -Infinity))

      return h(React.Fragment, null,
        h('div',{className:'ahp-reference-head'},h('div',null,h('h2',null,'Проекты'),h('p',null,'Состояние рабочих направлений и затраты. Открой проект, чтобы увидеть его задачи и планы.')),h('div',{className:'ahp-reference-aside'},h('strong',null,all.length),h('span',null,'проектов'))),

        h(PanelSection, {
          title: 'Портфель',
          dot: DATA.ok,
          ariaLabel: 'Портфель проектов',
          right: h('div', { style: { fontSize: 10.5, ...muted } },
            visible.length === all.length ? `${all.length}` : `${visible.length} из ${all.length}`),
        },
          h(ProjectPeriodTabs, { value: periodKey, onChange: props.onPeriod }),
          h(SearchBox, { value: query, onChange: setQuery, label: 'Название или папка проекта' }),
          h(FilterBar, { value: effectiveFilter, onChange: setProjectFilter, label: 'Проекты',
            entries: [['all', 'Все'], ['active', 'С активностью'], ['issues', 'Требуют внимания']] }),
          h('label', { style: small }, 'Сначала ', h('select', { value: sort,
            style: { color: 'inherit', background: 'transparent', font: 'inherit', borderRadius: 6, padding: 3 },
            onChange: e => setSort(e.target.value) },
            h('option', { value: 'priority' }, 'важные'), h('option', { value: 'recent' }, 'недавние'),
            h('option', { value: 'money' }, 'с большими расходами'))),
          visible.length
            ? h('div', { className:'ahp-project-grid' },
                visible.map(project => {
                  const money = moneyById.get(project.id)
                  const block = blocksById.get(project.id)
                  const traffic = projectTraffic(project)
                  const tasks = project.tasks || {}
                  const plans = project.plans || {}
                  const waitingCount = (tasks.waiting || 0) + (plans.draft || 0)
                  return h('button', {
                    key: project.id,
                    type: 'button',
                    className: 'ahp-btn ahp-project',
                    onClick: () => props.onOpenProject(project),
                    title: [project.workdir, projectMoneyTitle(money), project.activity?.text].filter(Boolean).join(' · '),
                  },
                    h('span',{className:'ahp-project-title'},h('strong',null,project.title||project.id),h('span',{className:'ahp-project-arrow','aria-hidden':'true'},'›')),
                    h(ProjectStatusLine,{counts:countsFor(project)}),
                    h('span',{className:'ahp-project-meta'},h('span',null,'Закрыто за период: '+(block?.closed??'—')),h('b',{className:'ahp-num'},h(ProjectAmount,{money,passive:true,alignEnd:true}))),
                    project.activity?.day&&h('span',{className:'ahp-project-date'},'Последнее изменение '+project.activity.day),
                    (traffic.reasons||[]).filter(r=>!['owner','blocked'].includes(r.code)).map(r=>h('span',{key:r.code,className:'ahp-project-date'},r.text)))
                }))
            : h('div', { style: { ...muted, fontSize: 11.5, padding: '1px 0' } },
                'Проекты не найдены')),
        h('details',{className:'ahp-goal-empty'},h('summary',null,'Расходы всех проектов · '+periodText),
          h('div',{className:'ahp-project-meta'},h('strong',null,'Итого за период'),h(ProjectAmount,{money:portfolioMoney})),h(ProjectCostGuide,{perPercent:props.perPercent}),h(ProjectMoneyRows,{rows:moneyRows})))
    }

    function ProjectQueueGroup(props) {
      return h('div', { style: { display: 'grid', gap: 1, minWidth: 0 } },
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 } },
          h('span', { style: { width: 7, height: 7, borderRadius: 4, background: props.dot, flexShrink: 0 } }),
          h('div', { style: { ...sectionTitle, fontSize: 9.5 } }, props.title),
          h('span', { style: { marginLeft: 'auto', fontSize: 10, ...muted } }, String(props.items.length))),
        props.items.length
          ? h('div', { style: { display: 'flex', flexDirection: 'column', gap: 1 } },
              props.items.map(item => h(TaskRow, {
                key: props.title + '-' + item.id,
                item,
                spendTask: props.spendTasks[item.id],
                rates: props.rates,
                perPercent: props.perPercent,
                ratesDaily: props.ratesDaily,
                onOpen: props.onOpenCard,
                onStats: props.onStats,
              })))
          : h('div', { style: { ...muted, fontSize: 11, padding: '0 0 2px 13px' } }, props.empty))
    }

    function ProjectTimeline(props) {
      const rows = props.rows || []
      const span = props.span === '90' ? 90 : 30
      const visible = rows.slice(-span)
      const max = Math.max(1, ...visible.map(row => Math.max(row.created || 0, row.closed || 0)))
      const created = visible.reduce((sum, row) => sum + (row.created || 0), 0)
      const closed = visible.reduce((sum, row) => sum + (row.closed || 0), 0)
      return h('div', { style: { display: 'grid', gap: 3, minWidth: 0 } },
        h('div', { style: { display: 'flex', gap: 4, alignItems: 'center' } },
          h('button', {
            type: 'button', className: 'ahp-btn', onClick: () => props.onSpan('30'),
            'aria-pressed': span === 30 ? 'true' : 'false',
            style: {
              border: '1px solid rgba(128,128,128,.32)', borderRadius: 7, padding: '2px 6px',
              fontSize: 10.5, background: span === 30 ? 'rgba(128,128,128,.22)' : 'transparent',
              fontWeight: span === 30 ? 600 : 400,
            },
          }, '30 дн.'),
          h('button', {
            type: 'button', className: 'ahp-btn', onClick: () => props.onSpan('90'),
            'aria-pressed': span === 90 ? 'true' : 'false',
            style: {
              border: '1px solid rgba(128,128,128,.32)', borderRadius: 7, padding: '2px 6px',
              fontSize: 10.5, background: span === 90 ? 'rgba(128,128,128,.22)' : 'transparent',
              fontWeight: span === 90 ? 600 : 400,
            },
          }, '90 дн.'),
          h('span', { style: { marginLeft: 'auto', fontSize: 10.5, ...muted } },
            `создано ${created} · закрыто ${closed}`)),
        h('div', {
          role: 'img',
          'aria-label': `Таймлайн ${span} дней: создано ${created}, закрыто ${closed}`,
          style: { display: 'flex', alignItems: 'flex-end', gap: 1, height: 46, minWidth: 0 },
        }, visible.map(row => h('div', {
          key: row.day,
          title: `${isoDateText(row.day)}: создано ${row.created || 0}, закрыто ${row.closed || 0}`,
          style: {
            flex: '1 1 2px', minWidth: 1, display: 'flex', flexDirection: 'column',
            justifyContent: 'flex-end', gap: 1, height: '100%',
          },
        },
          h('div', {
            style: {
              height: `${Math.round(((row.created || 0) / max) * 100)}%`,
              background: DATA.api, borderRadius: 1,
            },
          }),
          h('div', {
            style: {
              height: `${Math.round(((row.closed || 0) / max) * 100)}%`,
              background: DATA.ok, borderRadius: 1,
            },
          })))),
        h('div', { style: { display: 'flex', gap: 10, fontSize: 10.5, ...muted } },
          h('span', null, h('span', {
            style: { display: 'inline-block', width: 7, height: 7, borderRadius: 2, background: DATA.api, marginRight: 4 },
          }), 'создано'),
          h('span', null, h('span', {
            style: { display: 'inline-block', width: 7, height: 7, borderRadius: 2, background: DATA.ok, marginRight: 4 },
          }), 'закрыто')))
    }

    function ProjectDynamics(props) {
      const rows = (props.rows || []).slice().reverse()
      if (!rows.length) return h('div', { style: { ...muted, fontSize: 11.5 } }, 'Недельной динамики нет')
      const gridTemplateColumns = '72px 38px 38px minmax(0,1fr)'
      return h('div', { style: { display: 'grid', gap: 1 } },
        h('div', {
          style: {
            display: 'grid', gridTemplateColumns, gap: 4,
            fontSize: 10, ...muted, padding: '0 3px',
          },
          'aria-hidden': 'true',
        }, h('span', null, 'неделя с'), h('span', null, 'созд.'), h('span', null, 'закр.'),
          h('span', { style: { textAlign: 'right' } }, 'расход')),
        rows.map(row => {
          const api = moneyMap(row.money)
          const codex = row.codex_week ? points(row.codex_week) : '—'
          const spend = []
          if (api !== '—') spend.push(`API ${api}`)
          if (codex !== '—') spend.push(`оценка Codex ${codex}`)
          return h('div', {
            key: row.week,
            style: {
              display: 'grid', gridTemplateColumns, gap: 4,
              fontSize: 11, padding: '1px 3px', alignItems: 'baseline',
            },
          },
            h('span', { style: { ...muted } }, isoDateText(row.week)),
            h('span', { style: { fontFamily: mono, ...numberStyle } }, String(row.created || 0)),
            h('span', { style: { fontFamily: mono, ...numberStyle } }, String(row.closed || 0)),
            h('span', { style: { fontFamily: mono, ...numberStyle, textAlign: 'right', overflowWrap: 'anywhere' } },
              spend.join(' · ') || '—'))
        }))
    }

    function ProjectView(props) {
      const project = props.project
      const [span, setSpan] = React.useState('30')
      if (!project) return h('div', { style: muted }, 'Проект не найден в storage/projects.json')
      const periodKey = PROJECT_PERIODS.some(([key]) => key === props.period) ? props.period : '30'
      const periodText = (PROJECT_PERIODS.find(([key]) => key === periodKey) || [null, '30 дн.'])[1]
      const block = projectBlock(project, periodKey)
      const money = periodMoney(block, props.rates, props.ratesDaily, props.perPercent)
      const tasks = project.tasks || {}
      const plans = project.plans || {}
      const traffic = projectTraffic(project)
      const projectPlans=mergeProjectPlans(project.plans_list,props.livePlans,project.id,props.countsKnown);
      const spendTasks = (props.spend && props.spend.tasks) || {}
      const projectTasks = (props.tasks || []).filter(item => item.project === project.id)
      const costRows = projectTasks.map(item => {
        const spendTask = spendTasks[item.id]
        const cost = periodMoney({ ...spendTask?.totals, days: spendTask?.by_day },
          props.rates, props.ratesDaily, props.perPercent)
        return { item, cost }
      }).filter(row => hasProjectMoney(row.cost))
      costRows.sort((a, b) => (b.cost.total ?? -Infinity) - (a.cost.total ?? -Infinity))
      const wipRows = costRows.filter(row => ['RUNNING','REVIEW'].includes(row.item.status))
      const wipMoney = sumProjectMoney(wipRows.map(row => row.cost))
      const perClosed = money.total !== null && !money.missing.length && block?.closed
        ? money.total / block.closed : null
      const queue = project.queue || {}
      const eventItems = (props.tasks || []).filter(t=>t.project===project.id && eventWaiting(t))
      const eventIds = new Set(eventItems.map(t=>t.id))
      const leadText = typeof block?.lead_hours === 'number' ? duration(block.lead_hours * 3600) : 'нет данных'
      const apiShare = money.total ? ((money.api || 0) / money.total) * 100 : null
      const links = project.links || []

      const copyButton = (command, title) => h('button', {
        type: 'button',
        className: 'ahp-link',
        onClick: () => props.onCopy(command),
        title: `${title}: ${command}`,
        'aria-label': title,
        style: { fontFamily: mono, fontSize: 10.5 },
      }, command)

      return h(React.Fragment, null,
        h(PanelSection, {
          title: 'Проект',
          dot: traffic.color,
          ariaLabel: 'Карточка проекта',
          right: h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline' } },
            
            h('span', { style: { fontSize: 10.5, ...muted } }, project.id)),
        },
          h('div', { style: { display: 'grid', gap: 2, minWidth: 0 } },
            h('h2',{className:'ahp-project-detail-title'},project.title||project.id),
            h('button', { type: 'button', className: 'ahp-btn ahp-action ahp-project-capability', onClick: props.onCapabilities }, 'Возможности проекта'),
            h('details',{className:'ahp-goal-empty'},h('summary',null,'Рабочая папка и окружение'),
            project.workdir
              ? h('div', { style: { fontFamily: mono, fontSize: 10.5, ...muted, overflowWrap: 'anywhere' } },
                  project.workdir)
              : null,
            (project.environment || []).map((line, index) => h('div', {
              key: 'env-' + index,
              style: { fontSize: 10.5, ...muted, overflowWrap: 'anywhere' },
            }, line))),
            links.length
              ? h('div', { style: { display: 'flex', gap: 3, flexWrap: 'wrap' } },
                  links.map(link => h('button', {
                    key: link.path,
                    type: 'button',
                    className: 'ahp-link',
                    onClick: () => props.onOpenFile(link.path),
                    title: `Открыть ${link.path}`,
                    style: { fontSize: 10.5 },
                  }, link.label)))
              : h('div', { style: { ...muted, fontSize: 10.5 } }, 'Ссылок на документы нет'),
            h(ProjectPeriodTabs, { value: periodKey, onChange: props.onPeriod }),
            project.commands
              ? h('details',{className:'ahp-goal-empty'},h('summary',null,'Команды'),
                  h('div', { style: { fontSize: 10.5, ...muted } }, 'Команды: ',
                    copyButton(project.commands.list, 'Скопировать команду списка задач')),
                  h('div', { style: { fontSize: 10.5, ...muted } }, 'Новая задача: ',
                    copyButton(project.commands.create, 'Скопировать команду новой задачи')))
              : null)),

        h('details',{className:'ahp-goal-empty'},h('summary',null,'Показатели проекта · последняя сводка'),
        h('div', {
          style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 92px), 1fr))', gap: 4 },
          'aria-label': 'KPI проекта',
        },
          h(StatBox, { label: 'открыто', value: String(tasks.open || 0), hint: `в цикле ${tasks.wip || 0}` }),
          h(StatBox, { label: 'ждут', value: String(tasks.waiting || 0), hint: `планы ${plans.draft || 0}` }),
          h(StatBox, { label: 'блок', value: String(tasks.blocked || 0), hint: tasks.blocked ? 'нужно решение' : 'нет' }),
          h(StatBox, { label: 'закрыто', value: String(block?.closed ?? '—'), hint: `за ${periodText}` }),
          h(StatBox, { label: 'медиана', value: leadText, hint: `по ${block?.lead_count ?? '—'} закрытым` }),
          h(StatBox, { label: '₽ за период', value: h(ProjectAmount, { money }) }),
          h(StatBox, { label: 'расходы / закрытые', value: perClosed !== null ? rubAmount(perClosed) : '—', hint: 'за период' }),
          h(StatBox, {
            label: 'деньги в WIP',
            value: h(ProjectAmount, { money: wipMoney }),
            hint: 'за всё время · ' + (wipRows.length ? 'задач ' + wipRows.length : 'нет данных'),
          }))),

        traffic.reasons.some(r=>!['owner','blocked'].includes(r.code))&&h(PanelSection, {
          title: 'Дополнительные предупреждения',
          dot: traffic.color,
          ariaLabel: 'Светофор проекта',
          
        },
          traffic.reasons.filter(r=>!['owner','blocked'].includes(r.code)).length
            ? h('div', { style: { display: 'grid', gap: 2 } },
                traffic.reasons.filter(r=>!['owner','blocked'].includes(r.code)).map(reason => h('div', {
                  key: reason.code + reason.text,
                  style: { display: 'flex', gap: 6, alignItems: 'baseline', fontSize: 11.5, minWidth: 0 },
                },
                  h('span', {
                    style: {
                      width: 6, height: 6, borderRadius: 3, flexShrink: 0,
                      background: ATTENTION_COLOR[reason.code] || PROJECT_GREY,
                    },
                  }),
                  h('span', { style: { overflowWrap: 'anywhere' } }, reason.text))))
            : h('div', { style: { ...muted, fontSize: 11.5 } }, 'Нет дополнительных предупреждений в сводке')),

        h(PanelSection,{title:'Задачи проекта',dot:DATA.api,ariaLabel:'Задачи проекта'},
          h(ProjectStatusLine,{counts:projectTaskCounts(props.openTasks,project.id,props.countsKnown)}),
          !props.countsKnown&&h('p',{role:'status',style:muted},'Снимок неполный или недоступен. Текущая очередь не подтверждена.'),
          ...PROJECT_STATUS_ORDER.map(k=>({k,items:(props.openTasks||[]).filter(t=>t.project===project.id&&workflowBucket(taskWorkflowState(t))===k)})).filter(g=>g.items.length&&props.countsKnown).map(({k,items})=>h(ProjectQueueGroup,{key:k,title:workflowLabel(k),dot:workflowColor(k),items,spendTasks,rates:props.rates,perPercent:props.perPercent,ratesDaily:props.ratesDaily,onOpenCard:props.onOpenCard,onStats:props.onStats})),
          h('details',{className:'ahp-goal-empty'},h('summary',null,'Недавно закрыто'),h(ProjectQueueGroup,{title:'История',dot:DATA.ok,items:queue.recent||[],empty:'Недавних закрытий нет',spendTasks,rates:props.rates,perPercent:props.perPercent,ratesDaily:props.ratesDaily,onOpenCard:props.onOpenCard,onStats:props.onStats}))),

        projectPlans.length
          ? h(PanelSection, {
              title: 'Планы проекта',
              dot: OWNER_WAITING_COLOR,
              ariaLabel: 'Планы проекта как эпики',
              right: h('div', { style: { fontSize: 10.5, ...muted } }, String(projectPlans.length)),
            },
              projectPlans.map(plan => h('details', {
                key: plan.id,
                style: { borderTop: '1px solid rgba(128,128,128,.18)', padding: '2px 0' },
              },
                h('summary', {
                  className: 'ahp-summary',
                  style: { display: 'flex', gap: 6, alignItems: 'baseline', padding: '3px 2px', minWidth: 0 },
                },
                  h('span', { className: 'ahp-chevron', style: { fontSize: 9, ...muted } }, '▶'),
                  h('span', { style: { fontFamily: mono, fontSize: 11, ...muted, flexShrink: 0 } }, plan.id),
                  h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, plan.title),
                  statusChip(plan.status,projectPlanDisplay(plan,props.planCardsById).color,projectPlanDisplay(plan,props.planCardsById).label)),
                h('div', { style: { display: 'grid', gap: 2, padding: '2px 0 4px 12px' } },
                  plan.live&&plan.waiting && plan.waiting.text
                    ? h('div', { style: { fontSize: 10.5, color: plan.waiting.on === 'owner' ? OWNER_WAITING_COLOR : muted } },
                        plan.waiting.on === 'owner' ? `нужно от вас: ${plan.waiting.text}` : `у агента: ${plan.waiting.text}`)
                    : null,
                  plan.live&&plan.next_step
                    ? h('div', { style: { fontSize: 10.5, ...muted } }, `следующий шаг: ${plan.next_step}`)
                    : null,
                  (plan.steps || []).map(step => h('div', {
                    key: plan.id + '-' + step.id,
                    style: { display: 'flex', gap: 5, alignItems: 'baseline', fontSize: 11, minWidth: 0 },
                    title: step.title || '',
                  },
                    statusDot(step.status, step.done ? DATA.ok : undefined),
                    h('span', { style: { fontFamily: mono, fontSize: 10.5, ...muted, flexShrink: 0 } }, step.id),
                    h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', opacity: step.done ? 0.6 : 1 } }, step.title || '—'),
                    step.done ? h('span', { style: { marginLeft: 'auto', color: DATA.ok, fontSize: 10.5 } }, '✓') : null)),
                  h('button', {
                    type: 'button',
                    className: 'ahp-link',
                    onClick: () => props.onOpenFile(plan.path),
                    title: `Открыть карточку плана ${plan.id}`,
                    style: { fontSize: 10.5, justifySelf: 'start', marginTop: 2 },
                  }, 'открыть план')))))
          : null,

        h('details',{className:'ahp-goal-empty ahp-project-history'},h('summary',null,'История и динамика проекта'),        h(PanelSection, {
          title: 'Таймлайн',
          dot: DATA.ok,
          ariaLabel: 'Таймлайн проекта',
        },
          h(ProjectTimeline, {
            rows: project.timeline || [], span, onSpan: setSpan,
          })),

        h(PanelSection, {
          title: 'Динамика',
          dot: '#8a6bbf',
          ariaLabel: 'Динамика проекта по неделям',
        },
          h(ProjectDynamics, { rows: project.dynamics || [] }))),

        h(PanelSection, {
          title: 'Деньги за период',
          dot: DATA.api,
          ariaLabel: 'Деньги проекта',
          right: h('div', { style: { fontSize: 10.5, ...muted } }, periodText),
        },
          hasProjectMoney(money)
            ? h('div', { style: { display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' } },
                h('div', { style: { fontFamily: mono, fontSize: 20, lineHeight: 1.1, ...numberStyle } },
                  h(ProjectAmount, { money })))
            : h('div', { style: { ...muted, fontSize: 11.5 } },
                `Нет данных о расходе за ${periodText}`),
          apiShare !== null && !money.missing.length
            ? h('div', {
                style: { display: 'flex', height: 6, borderRadius: 3, overflow: 'hidden', background: DATA.track },
                role: 'img',
                'aria-label': `Доля API ${Math.round(apiShare || 0)}%, доля Codex ${Math.round(100 - (apiShare || 0))}%`,
              },
                h('div', { style: { width: `${apiShare || 0}%`, height: '100%', background: DATA.api } }),
                h('div', { style: { width: `${100 - (apiShare || 0)}%`, height: '100%', background: DATA.codex } }))
            : null,
          h('div', { style: { display: 'grid', gap: 2, fontSize: 11.5 } },
            h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline' } },
              h('span', { style: { width: 8, height: 8, borderRadius: 2, background: DATA.api, flexShrink: 0 } }),
              h('span', null, 'API'),
              h('span', { style: { marginLeft: 'auto', fontFamily: mono, ...numberStyle } },
                projectApiText(money))),
            h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline' } },
              h('span', { style: { width: 8, height: 8, borderRadius: 2, background: DATA.codex, flexShrink: 0 } }),
              h('span', null, 'Оценка Codex'),
              h('span', { style: { marginLeft: 'auto', fontFamily: mono, ...numberStyle } },
                projectCodexText(money))),
            h('div', { style: { ...muted, fontSize: 10.5 } }, `сессий за период: ${money.sessions ?? '—'}`)),
          costRows.length
            ? h('div', { style: { display: 'grid', gap: 1, marginTop: 2 } },
                h('div', { style: { ...sectionTitle, fontSize: 9.5 } }, 'Стоимость задач за всё время'),
                costRows.slice(0, 5).map(row => h('button', {
                  key: 'cost-' + row.item.id,
                  type: 'button',
                  className: 'ahp-btn',
                  onClick: () => props.onOpenCard(row.item),
                  title: 'Открыть задачу ' + row.item.id + ' · ' + projectMoneyTitle(row.cost),
                  style: {
                    display: 'flex', gap: 6, alignItems: 'baseline', width: '100%',
                    textAlign: 'left', padding: '2px 3px', borderRadius: 5, fontSize: 11.5,
                  },
                },
                  h('span', { style: { fontFamily: mono, fontSize: 10.5, ...muted, flexShrink: 0 } }, row.item.id),
                  h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 } },
                    row.item.title),
                  h('span', { style: { fontFamily: mono, ...numberStyle, flexShrink: 0 } },
                    h(ProjectAmount, { money: row.cost, passive: true, alignEnd: true })))),
                wipRows.length > 0
                  ? h('div', { style: { fontSize: 10.5, ...muted } },
                      'в незавершённых: ', h(ProjectAmount, { money: wipMoney }), ' · задач: ' + wipRows.length)
                  : h('div', { style: { fontSize: 10.5, ...muted } }, 'стоимость незавершённых: нет данных'))
            : h('div', { style: { fontSize: 10.5, ...muted } }, 'Расхода по задачам проекта нет')),

        h(PanelSection, {
          title: 'Последние события',
          dot: PROJECT_GREY,
          ariaLabel: 'Последние события проекта',
        },
          (project.events || []).length
            ? h('div', { style: { display: 'grid', gap: 2 } },
                (project.events || []).map((event, index) => h('div', {
                  key: 'event-' + index,
                  style: { display: 'flex', gap: 6, alignItems: 'baseline', fontSize: 11, minWidth: 0 },
                  title: event.detail || '',
                },
                  h('span', { style: { fontFamily: mono, fontSize: 10.5, ...muted, flexShrink: 0 } },
                    dateText(event.ts, { year: true })),
                  h('span', { style: { fontFamily: mono, fontSize: 10.5, ...muted, flexShrink: 0 } }, event.task),
                  h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } },
                    event.action))))
            : h('div', { style: { ...muted, fontSize: 11.5 } }, 'Событий в журнале нет')))
    }

    // ------------------------------------------------------------ аналитика

    // Акценты для данных. Цвет — только подсказка, рядом всегда стоит подпись,
    // поэтому диаграммы читаются и в светлой, и в тёмной теме.
    const DATA = {
      api: '#3b82c4',
      codex: '#8a6bbf',
      ok: '#2e9e6b',
      warn: '#c08a1e',
      danger: '#c0473b',
      track: 'var(--track)',
    }

    function sharePercent(part, whole) {
      if (typeof part !== 'number' || !whole) return ''
      return `${Math.round((part / whole) * 100)}%`
    }

    function points(value) {
      if (typeof value !== 'number' || !isFinite(value)) return '—'
      return `${value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} п.п.`
    }

    function pluralWord(count, one, few, many) {
      const abs = Math.abs(count) % 100
      const last = abs % 10
      if (abs > 10 && abs < 20) return many
      if (last > 1 && last < 5) return few
      return last === 1 ? one : many
    }

    function isoToday() {
      const now = new Date()
      return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
    }

    function isoDaysAgo(days) {
      const now = new Date()
      const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - days)
      return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
    }

    function untilText(iso) {
      if (!iso) return ''
      const moment = new Date(iso).getTime()
      if (!isFinite(moment)) return ''
      return duration(Math.max(0, Math.round((moment - Date.now()) / 1000)))
    }

    function PeriodTabs(props) {
      const options = [['1', '1 дн.'], ['7', '7 дн.'], ['30', '30 дн.'], ['90', '90 дн.'], ['all', 'всё']]
      return h('div', {
        role: 'group',
        'aria-label': 'Период аналитики',
        style: { display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: 3 },
      },
        options.map(([key, label]) => h('button', {
          key,
          type: 'button',
          className: 'ahp-btn',
          onClick: () => props.onChange(key),
          'aria-pressed': props.value === key ? 'true' : 'false',
          title: key === 'all' ? 'Всё время, пока есть журналы сессий' : `Расход за ${label}`,
          style: {
            border: '1px solid rgba(128,128,128,.32)', borderRadius: 7, cursor: 'pointer',
            font: 'inherit', padding: '3px 2px', fontSize: 11.5, textAlign: 'center',
            background: props.value === key ? 'rgba(128,128,128,.22)' : 'transparent',
            color: 'inherit',
            fontWeight: props.value === key ? 600 : 400,
            opacity: props.value === key ? 1 : 0.78,
          },
        }, label)))
    }

    // Стрелки и Home/End переключают вкладки. Tab ведёт к содержимому.
    function PanelTabs(props) {
      const currentIndex = Math.max(0, PANEL_TABS.findIndex(item => item.key === props.value))
      const tabId = (key) => `${props.idPrefix}-tab-${key}`
      const onKeyDown = (event) => {
        const key = event.key
        if (key !== 'ArrowLeft' && key !== 'ArrowRight' && key !== 'Home' && key !== 'End') return
        event.preventDefault()
        const nextIndex = key === 'Home' ? 0
          : key === 'End' ? PANEL_TABS.length - 1
          : (currentIndex + (key === 'ArrowRight' ? 1 : -1) + PANEL_TABS.length) % PANEL_TABS.length
        props.onChange(PANEL_TABS[nextIndex].key)
        const list = event.currentTarget.parentElement
        const buttons = list ? list.querySelectorAll('[role="tab"]') : []
        if (buttons[nextIndex]) buttons[nextIndex].focus()
      }
      return h('div', {
        role: 'tablist',
        className: 'ahp-tabs',
        'aria-label': 'Разделы рабочей панели',
      }, PANEL_TABS.map(({ key, label, title }) => h('button', {
        key,
        id: tabId(key),
        type: 'button',
        role: 'tab',
        className: 'ahp-tab',
        tabIndex: props.value === key ? 0 : -1,
        'aria-selected': props.value === key ? 'true' : 'false',
        'aria-controls': props.panelId,
        onClick: () => props.onChange(key),
        onKeyDown,
        title,
      }, label)))
    }

    // Переключатель внутри карточки: другой список в том же блоке — задачи
    // и планы (ждут меня · открытые · последние), экономика, лимиты и очередь.
    // Управление как у вкладок: клик, стрелки ←/→, Home/End, aria-selected.
    function SwitchTabs(props) {
      const tabs = props.tabs || []
      const statusKnown=props.taskKnown!==false
      const currentIndex = Math.max(0, tabs.findIndex(tab => tab.key === props.value))
      const onKeyDown = (event) => {
        const key = event.key
        if (key !== 'ArrowLeft' && key !== 'ArrowRight' && key !== 'Home' && key !== 'End') return
        event.preventDefault()
        if (!tabs.length) return
        const nextIndex = key === 'Home' ? 0
          : key === 'End' ? tabs.length - 1
          : (currentIndex + (key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length
        props.onChange(tabs[nextIndex].key)
        const list = event.currentTarget.parentElement
        const buttons = list ? list.querySelectorAll('[role="tab"]') : []
        if (buttons[nextIndex]) buttons[nextIndex].focus()
      }
      return h('div', {
        role: 'tablist',
        className: 'ahp-seg',
        'aria-label': props.ariaLabel,
      }, tabs.map(tab => h('button', {
        key: tab.key,
        type: 'button',
        role: 'tab',
        className: 'ahp-seg-btn',
        tabIndex: props.value === tab.key ? 0 : -1,
        'aria-selected': props.value === tab.key ? 'true' : 'false',
        'aria-controls': props.controls,
        title: tab.title || tab.label,
        onClick: () => props.onChange(tab.key),
        onKeyDown,
      },
        tab.dot
          ? h('span', {
              style: {
                width: 6, height: 6, borderRadius: 3, background: statusKnown?tab.dot:WORKFLOW_PALETTE.unknown,
                marginRight: 5, flexShrink: 0,
              },
            })
          : null,
        tab.label,
        typeof tab.count === 'number'
          ? h('span', { className: 'ahp-seg-count', title:statusKnown?undefined:'Текущее количество неизвестно' },statusKnown?String(tab.count):'—')
          : null)))
    }

    function SectionHead(props) {
      return h('div', { style: { display: 'flex', alignItems: 'baseline', gap: 8, minWidth: 0 } },
        h('div', { style: sectionTitle }, props.title),
        props.right ? h('div', { style: { marginLeft: 'auto', fontSize: 10.5, ...muted, textAlign: 'right' } }, props.right) : null)
    }

    // Карточка-раздел основной панели: тот же визуальный язык, что у свода —
    // рамка, цветная точка раздела и заголовок, а внутри строки и счётчики.
    function PanelSection(props) {
      return h('section', {
        style: { ...cardStyle, display: 'grid', gap: 4, flexShrink: 0, minWidth: 0 },
        id: props.id, tabIndex: props.id ? -1 : undefined, 'aria-label': props.ariaLabel || props.title,
      },
        h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, minWidth: 0 } },
          h('div', { style: { display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 } },
            props.dot
              ? h('span', { style: { width: 7, height: 7, borderRadius: 4, background: props.dot, flexShrink: 0 } })
              : null,
            h('h2', { style: { ...sectionTitle, margin: 0, textTransform: 'none', letterSpacing: 0, fontSize: 13 } }, props.title)),
          props.right
            ? h('div', { style: { display: 'flex', alignItems: 'baseline', gap: 8, flexShrink: 0 } }, props.right)
            : null),
        props.children)
    }

    // Итог периода: одна сумма в рублях и наглядная доля API и подписки Codex.
    function TotalCard(props) {
      const api = typeof props.apiRub === 'number' ? props.apiRub : null
      const codex = typeof props.codexRub === 'number' ? props.codexRub : null
      const known = (api || 0) + (codex || 0)
      const apiShare = known ? ((api || 0) / known) * 100 : 0
      const codexShare = known ? 100 - apiShare : 0
      const apiFallback = api === null && props.apiMap ? moneyMap(props.apiMap) : null
      const codexFallback = codex === null && props.codexPoints ? points(props.codexPoints) : null
      return h('section', {
        style: { ...cardStyle, display: 'grid', gap: 7 },
        'aria-label': 'Израсходовано за период',
      },
        h(SectionHead, { title: 'израсходовано', right: props.periodLabel }),
        h('div', { style: { display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' } },
          h('div', {
            style: { fontFamily: mono, fontSize: 26, lineHeight: 1.05, fontVariantNumeric: 'tabular-nums' },
            title: 'Оценка: API — по курсу ЦБ на дату каждой траты, Codex — по цене подписки',
          }, props.total !== null ? rubAmount(props.total) : '—'),
          props.total !== null ? h('span', { style: { fontSize: 10.5, ...muted } }, 'оценка') : null),
        known
          ? h('div', {
              style: { display: 'flex', height: 6, borderRadius: 3, overflow: 'hidden', background: DATA.track },
              role: 'img',
              'aria-label': `Доля API ${Math.round(apiShare)}%, доля Codex ${Math.round(codexShare)}%`,
            },
              h('div', { style: { width: `${apiShare}%`, height: '100%', background: DATA.api } }),
              h('div', { style: { width: `${codexShare}%`, height: '100%', background: DATA.codex } }))
          : null,
        h('div', { style: { display: 'grid', gap: 2, fontSize: 11.5 } },
          h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline' } },
            h('span', { style: { width: 8, height: 8, borderRadius: 2, background: DATA.api, flexShrink: 0 } }),
            h('span', null, 'API'),
            h('span', { style: { marginLeft: 'auto', fontFamily: mono, ...numberStyle } },
              api !== null ? rubAmount(api) : (apiFallback || '0'),
              apiShare ? ` · ${Math.round(apiShare)}%` : '')),
          h('div', { style: { display: 'flex', gap: 6, alignItems: 'baseline' } },
            h('span', { style: { width: 8, height: 8, borderRadius: 2, background: DATA.codex, flexShrink: 0 } }),
            h('span', null, 'Codex'),
            h('span', { style: { marginLeft: 'auto', fontFamily: mono, ...numberStyle } },
              codex !== null ? rubAmount(codex) : (codexFallback || '0'),
              codexShare ? ` · ${Math.round(codexShare)}%` : ''))),
        props.average !== null
          ? h('div', { style: { fontSize: 10.5, ...muted } }, `в среднем ${rubAmount(props.average)} в день`)
          : null,
        props.missing.length
          ? h('div', { style: { fontSize: 10.5, color: DATA.warn } },
              `не пересчитано в рубли: ${props.missing.join(', ')}`)
          : null)
    }

    function BudgetCard(props) {
      const budget = props.budget
      if (!budget || typeof budget.left_rub !== 'number') return null
      const cap = typeof budget.cap === 'number' ? budget.cap : null
      const spent = typeof budget.spent_rub === 'number' ? budget.spent_rub : null
      const usage = Number.isFinite(budget.percent) ? budget.percent
        : spent !== null && cap > 0 ? 100 * spent / cap : null
      const percent = Math.max(0, Math.min(100, usage || 0))
      const color = percent >= 100 ? DATA.danger : percent >= 80 ? DATA.warn : DATA.ok
      return h('section', {
        style: { ...cardStyle, display: 'grid', gap: 5 },
        'aria-label': 'Бюджет недели',
      },
        h(SectionHead, { title: 'Бюджет недели', right: `осталось ${rubAmount(budget.left_rub)}` }),
        usage !== null && h('div', { style: { height: 6, borderRadius: 3, background: DATA.track, overflow: 'hidden' } },
          h('div', { style: { width: `${percent}%`, height: '100%', background: color, opacity: 0.9 } })),
        h('div', { style: { display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 10.5, ...muted } },
          h('span', null, `потрачено ${spent !== null ? rubAmount(spent) : '—'}${cap ? ` из ${rubAmount(cap)}` : ''}`),
          h('span', { style: { fontFamily: mono } }, usage === null ? 'нет доли' : Math.round(usage) + '%')),
        h('div', { style: { fontSize: 10.5, ...muted } },
          'бюджет недели — расход API с начала календарной недели (Пн–Вс, МСК) по курсу ЦБ; лимит задан в config/budget.yaml'))
    }

    // График по дням: стопка «API + Codex» в рублях, средняя линия и пик.
    function DailyChart(props) {
      const days = props.days || []
      if (!days.length) return h('div', { style: { ...muted, fontSize: 11.5 } }, 'Нет данных за период.')
      const total = days.reduce((sum, day) => sum + (day.total || 0), 0)
      const average = total / days.length
      const best = days.reduce((top, day) => (!top || day.total > top.total ? day : top), null)
      const max = Math.max(1, ...days.map(day => day.total))
      const width = 300
      const height = 62
      const step = width / days.length
      const barWidth = Math.max(1.5, Math.min(18, step - 2))
      const plot = height - 10
      const averageY = plot - (average / max) * (plot - 4) + 2
      return h('div', { style: { display: 'grid', gap: 5 } },
        h('div', { style: { display: 'flex', gap: '3px 10px', flexWrap: 'wrap', fontSize: 11.5 } },
          h('span', null, h('strong', { style: { fontFamily: mono, ...numberStyle } }, rubAmount(total))),
          h('span', { style: muted }, `· в среднем ${rubAmount(average)} в день`),
          best && best.total > 0
            ? h('span', { style: muted }, `· пик ${shortDate(best.day)}: ${rubAmount(best.total)}`)
            : null),
        h('svg', {
          viewBox: `0 0 ${width} ${height}`,
          preserveAspectRatio: 'none',
          style: { width: '100%', height, display: 'block' },
          role: 'img',
          'aria-label': `Расход по дням: всего ${rubAmount(total)}, в среднем ${rubAmount(average)} в день`,
        },
          h('line', {
            x1: 0, x2: width, y1: averageY, y2: averageY,
            stroke: 'currentColor', strokeWidth: 0.7, strokeDasharray: '3 3', opacity: 0.35,
          }),
          days.map((day, index) => {
            const x = index * step + 1
            const api = Math.max(0, day.api || 0)
            const codex = Math.max(0, day.codex || 0)
            const apiHeight = (api / max) * (plot - 4)
            const codexHeight = (codex / max) * (plot - 4)
            const label = `${shortDate(day.day)}: ${rubAmount(day.total)}`
              + ` · API ${rubAmount(api)} · Codex ${rubAmount(codex)}`
              + (day.sessions ? ` · ${day.sessions} ${pluralWord(day.sessions, 'сессия', 'сессии', 'сессий')}` : '')
            return h('g', { key: day.day },
              apiHeight + codexHeight > 0
                ? h('rect', {
                    x, y: plot - apiHeight - codexHeight, width: barWidth, height: apiHeight + codexHeight,
                    fill: DATA.codex, opacity: 0.85, rx: 1,
                  }, h('title', null, label))
                : h('rect', {
                    x, y: plot - 1, width: barWidth, height: 1,
                    fill: 'currentColor', opacity: 0.18,
                  }, h('title', null, `${shortDate(day.day)}: расходов нет`)),
              apiHeight > 0
                ? h('rect', {
                    x, y: plot - apiHeight, width: barWidth, height: apiHeight,
                    fill: DATA.api, opacity: 0.9, rx: 1,
                  }, h('title', null, label))
                : null)
          }),
          h('line', {
            x1: 0, x2: width, y1: plot, y2: plot,
            stroke: 'currentColor', strokeWidth: 0.6, opacity: 0.2,
          })),
        h('div', { style: { display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 10.5, ...muted } },
          h('span', null, shortDate(days[0].day)),
          h('span', null, 'API + Codex'),
          h('span', null, shortDate(days[days.length - 1].day))))
    }

    // Строка расхода: подпись, сумма, доля и полоса. Кликабельные строки —
    // настоящие кнопки, чтобы работали Tab, Enter и Enter на клавиатуре.
    function SpendRow(props) {
      const ratio = Math.max(0, Math.min(1, props.ratio || 0))
      const content = [
        h('div', { key: 'top', style: { display: 'flex', gap: 7, alignItems: 'baseline', minWidth: 0, fontSize: 12 } },
          typeof props.rank === 'number'
            ? h('span', { style: { fontFamily: mono, fontSize: 10, opacity: 0.5, flexShrink: 0, minWidth: 13 } }, String(props.rank))
            : null,
          h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 } }, props.label),
          h('span', { style: { marginLeft: 'auto', fontFamily: mono, flexShrink: 0, fontSize: 11.5, ...numberStyle } }, props.value),
          props.share
            ? h('span', { style: { fontFamily: mono, flexShrink: 0, fontSize: 10.5, ...muted, minWidth: 30, textAlign: 'right' } }, props.share)
            : null),
        h('div', { key: 'bar', style: { height: 4, background: DATA.track, borderRadius: 2, overflow: 'hidden' } },
          h('div', {
            style: {
              width: `${ratio * 100}%`, height: '100%', borderRadius: 2,
              background: props.color || DATA.api, opacity: 0.85,
            },
          })),
        props.hint ? h('div', { key: 'hint', style: { fontSize: 10.5, ...muted } }, props.hint) : null,
      ]
      if (typeof props.onClick !== 'function') {
        return h('div', { style: { display: 'grid', gap: 2, padding: '1px 0' }, title: props.title || props.label }, content)
      }
      return h('button', {
        type: 'button',
        className: 'ahp-btn ahp-spend',
        onClick: props.onClick,
        title: props.title || props.label,
        'aria-label': props.title || props.label,
        style: {
          display: 'grid', gap: 2, width: '100%', textAlign: 'left', color: 'inherit',
          background: 'transparent', border: 0, cursor: 'pointer', font: 'inherit',
          padding: '3px 4px', margin: '0 -4px', borderRadius: 6,
        },
      }, content)
    }

    function CodexMeters(props) {
      const report = props.report
      const source = (report && report.sources || []).find(item => item.source === 'codex-plan')
      if (!source || source.status !== 'ok' || !(source.windows || []).length) return null
      const happ = report && report.vpn && report.vpn.happ ? report.vpn.happ : null
      const vpnOff = happ ? happ.listening !== true : false
      return h('section', {
        style: { ...cardStyle, display: 'grid', gap: 6 },
        'aria-label': 'Текущие окна лимита Codex',
      },
        h(SectionHead, { title: 'Лимит Codex сейчас', right: 'окна подписки' }),
        vpnOff ? h('div', {
          style: { fontSize: 11, color: DATA.danger, display: 'flex', gap: 5, alignItems: 'baseline' },
          title: 'Happ выключен: Codex недоступен. Окна показаны по последнему журналу и обновятся после включения VPN.',
        },
          h('span', { style: { fontWeight: 600 } }, 'Codex недоступен:'),
          h('span', null, 'Happ выключен — окна по последнему журналу')) : null,
        source.windows.map(window => {
          const used = typeof window.used_percent === 'number' ? window.used_percent : 0
          const left = Math.max(0, 100 - used)
          const color = used >= 95 ? DATA.danger : used >= 80 ? DATA.warn : DATA.ok
          const label = window.window_minutes === 300 ? '5 часов' : window.window_minutes === 10080 ? 'неделя' : `${window.window_minutes} мин`
          const reset = window.resets_at
            ? new Date(window.resets_at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
            : ''
          const leftText = untilText(window.resets_at)
          return h('div', { key: window.window, style: { display: 'grid', gap: 2 } },
            h('div', { style: { display: 'flex', gap: 8, fontSize: 12, alignItems: 'baseline' } },
              h('span', null, label),
              h('span', { style: { marginLeft: 'auto', fontFamily: mono, color: used >= 80 ? color : 'inherit' } }, `${used}%`),
              h('span', { style: { ...muted, fontSize: 10.5, minWidth: 54, textAlign: 'right' } }, `осталось ${left}%`)),
            h('div', {
              style: { height: 4, background: DATA.track, borderRadius: 2, overflow: 'hidden' },
              role: 'progressbar',
              'aria-valuenow': used,
              'aria-valuemin': 0,
              'aria-valuemax': 100,
              'aria-label': `Окно ${label}`,
            }, h('div', { style: { width: `${Math.min(100, used)}%`, height: '100%', background: color, opacity: 0.9 } })),
            reset
              ? h('div', { style: { fontSize: 10.5, ...muted } },
                  `сброс ${reset}${leftText ? ` · через ${leftText}` : ''}`)
              : null)
        }))
    }

    // Ёмкость оплаченного месяца Codex. Каждое окно даёт 100 п.п., поэтому
    // ёмкость считаем по фактическим окнам, а не по календарю: окна сбрасываются
    // и чаще недели, и «сгорело» — это неиспользованное в закрытых окнах.
    function CodexCapacity(props) {
      const control = props.economy && props.economy.control
      const codex = control && control.codex
      const capacity = codex && codex.capacity
      if (!capacity) return null
      const week = codex.week || {}
      const utilization = typeof capacity.utilization_percent === 'number' ? capacity.utilization_percent : 0
      const usedShare = Math.max(0, Math.min(100, utilization))
      const possible = typeof capacity.points_possible === 'number' ? capacity.points_possible : 0
      const used = typeof capacity.points_used === 'number' ? capacity.points_used : 0
      const lost = typeof capacity.points_lost === 'number' ? capacity.points_lost : 0
      const windows = typeof capacity.windows === 'number' ? capacity.windows : 0
      const normWindows = typeof capacity.norm_windows === 'number' ? capacity.norm_windows : null
      const days = capacity.days || 30
      const daysElapsed = capacity.days_elapsed || 0
      const daysLeft = typeof capacity.days_left === 'number'
        ? capacity.days_left
        : Math.max(0, days - daysElapsed)
      // Окон больше календарной нормы — сбросы шли чаще недели, ёмкости начислено больше.
      const extraWindows = normWindows !== null && windows > normWindows + 0.4
      const resetText = week.reset_at
        ? new Date(week.reset_at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
        : ''
      const resetLeft = untilText(week.reset_at)
      const leftText = capacity.until ? shortDate(capacity.until) : ''
      const observedNote = capacity.observed_from && capacity.observed_from !== capacity.start
        ? ` · журналы с ${shortDate(capacity.observed_from)}`
        : ''
      const percentText = `${utilization.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`
      const lostText = lost > 0 ? rubAmount(capacity.lost_rub) : '0 ₽'
      const windowsText = windows > 0
        ? `${windows} ${pluralWord(windows, 'окно', 'окна', 'окон')}`
        : 'ёмкость'
      return h('section', {
        style: { ...cardStyle, display: 'grid', gap: 6, borderColor: 'rgba(138,107,191,.45)' },
        'aria-label': 'Ёмкость оплаченного месяца Codex',
      },
        h(SectionHead, {
          title: 'Подписка Codex: ёмкость месяца',
          right: `${shortDate(capacity.start)}–${leftText}`,
        }),
        h('div', { style: { display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' } },
          h('span', { style: { fontFamily: mono, fontSize: 18, color: DATA.codex, ...numberStyle } }, lostText),
          h('span', { style: { fontSize: 11.5 } }, 'сгорело'),
          h('span', { style: { marginLeft: 'auto', fontSize: 10.5, ...muted } },
            `${windowsText} · ${rubAmount(capacity.possible_rub)}`)),
        h('div', {
          style: { position: 'relative', height: 7, borderRadius: 3, background: DATA.track, overflow: 'hidden' },
          title: `Использовано ${percentText} ёмкости из ${windowsText}; прожито ${daysElapsed} из ${days} дн.`,
        },
          h('div', { style: { width: `${usedShare}%`, height: '100%', background: DATA.codex, opacity: 0.9 } })),
        h('div', { style: { display: 'flex', gap: '2px 10px', flexWrap: 'wrap', fontSize: 10.5, ...muted } },
          h('span', null, `использовано ${points(used)} из ${points(possible)} (${percentText})`),
          h('span', null, `сгорело ${points(lost)}`),
          h('span', { title: `Прожито ${daysElapsed} из ${days} дн.` },
            `прожито ${daysElapsed}/${days} дн.${observedNote}`)),
        extraWindows
          ? h('div', { style: { fontSize: 10.5, ...muted } },
              `Окон ${windows} вместо ${String(normWindows).replace('.', ',')} по календарю: `
              + 'сбросы шли чаще недели, поэтому ёмкости начислено больше — это не перерасход.')
          : null,
        daysLeft > 0
          ? h('div', { style: { fontSize: 11 } },
              capacity.renewal === 'cancelled'
                ? `Продление отменено: подписка действует до ${leftText}, осталось ${daysLeft} `
                  + `${pluralWord(daysLeft, 'полный день', 'полных дня', 'полных дней')}; `
                  + 'после этой даты маршрут standard недоступен.'
                : `До продления ${leftText} осталось ${daysLeft} `
                  + `${pluralWord(daysLeft, 'полный день', 'полных дня', 'полных дней')}.`)
          : h('div', { style: { fontSize: 11, ...muted } },
              capacity.renewal === 'cancelled'
                ? 'Оплаченный период закончился — подписка Codex не действует, маршрут standard закрыт.'
                : 'Оплаченный месяц закончился — ёмкость закрыта.'),
        (week.used_percent !== undefined && week.used_percent !== null)
          ? h('div', { style: { fontSize: 10.5, ...muted } },
              `Окно недели ${week.used_percent}%`
              + (week.burn_rub ? ` · ${rubAmount(week.burn_rub)} сгорит` : '')
              + (resetText ? ` к сбросу ${resetText}` : '')
              + (resetLeft ? ` (через ${resetLeft})` : ''))
          : null)
    }

    // Стоимость строки (задачи, проекта, модели) в рублях: деньги API по курсу
    // каждого дня плюс израсходованные п.п. Codex по цене подписки.
    function rowRubValue(row, rates, daily, perPercent) {
      const rub = rubByDay(row.by_day, rates, daily, row.money)
      const codex = row.codex_week && typeof perPercent === 'number'
        ? row.codex_week * perPercent
        : null
      return {
        api: rub.any ? rub.amount : null,
        codex,
        missing: rub.missing,
        total: (rub.any ? rub.amount : 0) + (codex || 0),
      }
    }

    // Дни для графика: пропущенные дни — нули, чтобы столбики стояли по календарю.
    function buildChartDays(rows, limit, rates, daily, perPercent) {
      const byDay = new Map((rows || []).map(row => [row.day, row]))
      const result = []
      for (let offset = Math.max(0, limit - 1); offset >= 0; offset -= 1) {
        const key = isoDaysAgo(offset)
        const row = byDay.get(key) || {}
        const rub = rubOf(row.money, rates, key, daily)
        const api = rub.any ? rub.amount : 0
        const codex = row.codex_week && typeof perPercent === 'number'
          ? row.codex_week * perPercent
          : 0
        result.push({ day: key, api, codex, total: api + codex, sessions: row.sessions || 0 })
      }
      return result
    }

    function Analytics(props) {
      const [expandedTasks, setExpandedTasks] = React.useState(false)
      const [expandedProjects, setExpandedProjects] = React.useState(false)
      const [costQuery, setCostQuery] = React.useState('')
      const spend = props.spend
      if (!spend || !spend.periods) {
        return h('div', { style: { display: 'grid', gap: 6 } },
          h('div', null, 'Нет данных о расходах: storage/spend.json ещё не собран или не читается.'),
          h('div', { style: { ...small, fontFamily: mono } }, 'py -3 -B tools/spend.py --out storage/spend.json'))
      }
      const requested = props.period
      // Если сборщик ещё не знает выбранный период, честно показываем 30 дней
      // и пишем об этом, а не выдаём чужие цифры за запрошенные.
      const actualKey = spend.periods[requested] ? requested : '30'
      const period = spend.periods[actualKey]
      if (!period) {
        return h('div', { style: muted }, 'В storage/spend.json нет ни одного периода — пересоберите файл.')
      }
      const totals = period.totals || {}
      const moneyMapValue = totals.money || {}
      const hasApiMoney = Object.keys(moneyMapValue).length > 0
      const days = typeof period.days === 'number' && period.days > 0
        ? period.days
        : (requested === 'all' ? 0 : Number(actualKey) || 30)
      const apiRubInfo = rubByDay(period.by_day || [], props.rates, props.ratesDaily, moneyMapValue)
      const apiRub = apiRubInfo.any ? apiRubInfo.amount : null
      const codexPoints = totals.codex_week || 0
      const codexRub = codexPoints && typeof props.perPercent === 'number'
        ? codexPoints * props.perPercent
        : null
      const total = (apiRub !== null || codexRub !== null)
        ? (apiRub || 0) + (codexRub || 0)
        : null
      const missing = []
      if (hasApiMoney && apiRub === null) missing.push(`курс ${Object.keys(moneyMapValue).join('/')}`)
      if (codexPoints && codexRub === null) missing.push('цена п.п. Codex')
      const average = total !== null && days > 0 ? total / days : null
      const range = (() => {
        if (!days) {
          const first = (period.by_day || [])[0]
          return first ? `${shortDate(first.day)} — ${shortDate(isoToday())}` : 'всё время'
        }
        return `${shortDate(isoDaysAgo(days - 1))} — ${shortDate(isoToday())}`
      })()
      const periodLabel = !days ? 'всё время' : `${days} ${pluralWord(days, 'день', 'дня', 'дней')}`
      const tokensIn = (totals.tokens_in || 0) + (totals.cache_read || 0)
      const budget = (props.economy && props.economy.control && props.economy.control.budget) || null
      const sourceSessions = spend.sources
        ? (spend.sources.dsh.sessions || 0) + (spend.sources.codex.sessions || 0)
        : 0

      const withValue = (row) => ({ row, value: rowRubValue(row, props.rates, props.ratesDaily, props.perPercent) })
      const apiRows = (period.by_api_model || []).map(withValue)
        .sort((a, b) => b.value.total - a.value.total)
      const maxApi = Math.max(1, ...apiRows.map(item => item.value.total))
      const taskRows = (period.by_task || []).map(withValue)
        .sort((a, b) => b.value.total - a.value.total)
      const needle = costQuery.trim().toLowerCase()
      const found = taskRows.filter(({ row }) => [row.task, row.title, row.project].join(' ').toLowerCase().includes(needle))
      const topTasks = expandedTasks || needle ? found : found.slice(0, 7)
      const maxTask = Math.max(1, ...topTasks.map(item => item.value.total))
      const projectRows = (period.by_project || []).map(withValue)
        .sort((a, b) => b.value.total - a.value.total)
      const projects = expandedProjects ? projectRows : projectRows.slice(0, 5)
      const maxProject = Math.max(1, ...projects.map(item => item.value.total))
      // Доли внутри раздела считаем от суммы его строк: курс для строк без
      // by_day берётся запасной, и доля от общего итога могла превысить 100%.
      const taskTotal = taskRows.reduce((sum, item) => sum + item.value.total, 0)
      const projectTotal = projectRows.reduce((sum, item) => sum + item.value.total, 0)
      // Для «всё время» график показывает последние 90 дней: вся история в
      // 380 px превращается в частокол, а крайние 90 дней показывают динамику.
      const chartLimit = (() => {
        if (days > 0) return Math.max(1, Math.min(days, 90))
        const rows = period.by_day || []
        if (!rows.length) return 30
        const first = new Date(rows[0].day + 'T00:00:00')
        if (isNaN(first.getTime())) return 30
        const span = Math.floor((Date.now() - first.getTime()) / 86400000) + 1
        return Math.max(1, Math.min(span, 90))
      })()
      const chartRows = buildChartDays(period.by_day || [], chartLimit, props.rates, props.ratesDaily, props.perPercent)

      const metrics = [
        ['сессии', String(totals.sessions || 0), 'из журналов'],
        ['задачи', String(totals.tasks || 0), 'с номером'],
        ['создано', String(period.created || 0), 'карточек'],
        ['закрыто', String(period.closed || 0), 'карточек'],
        ['вход', tokens(tokensIn), tokens(totals.cache_read) + ' из кэша'],
        ['выход', tokens(totals.tokens_out || 0), ''],
      ]

      return h('div', { style: { display: 'grid', gap: 10 } },
        h(PeriodTabs, { value: requested, onChange: props.onPeriod }),
        h('div', { style: { display: 'flex', gap: 8, justifyContent: 'space-between', fontSize: 10.5, ...muted } },
          h('span', null, range),
          h('span', { style: { textAlign: 'right' } }, '₽ — оценка по курсу ЦБ и цене подписки')),
        actualKey !== requested
          ? h('div', { style: { fontSize: 10.5, color: DATA.warn } },
              `За выбранный период данных пока нет — показан ${periodLabel}.`)
          : null,

        h(TotalCard, {
          total,
          apiRub,
          codexRub,
          apiMap: hasApiMoney ? moneyMapValue : null,
          codexPoints,
          average,
          periodLabel,
          missing,
        }),
        h(BudgetCard, { budget }),
        taskTotal > 0 && taskRows[0]?.value.total > 0 && h('button', {
          type: 'button', className: 'ahp-btn', onClick: () => props.onTask(taskRows[0].row.task),
          style: { ...cardStyle, textAlign: 'left', display: 'grid', gap: 3, overflowWrap: 'anywhere' },
        }, h('span', { style: small }, 'Самая дорогая задача по оценке · ' + sharePercent(taskRows[0].value.total, taskTotal)),
        h('strong', null, taskRows[0].row.task + ' · ' + rubAmount(taskRows[0].value.total)),
        h('span', null, taskRows[0].row.title || 'Открыть детализацию')),
        h('details', { style: cardStyle },
          h('summary', null, 'Подписка Codex · остаток и окна'),
          h(CodexCapacity, { economy: props.economy }),
          h(CodexMeters, { report: props.report })),

        h('section', { style: { display: 'grid', gap: 5 } },
          h(SectionHead, {
            title: 'По дням',
            right: days > 1 ? `${chartRows.length} дн.` : 'за сутки',
          }),
          h(DailyChart, { days: chartRows })),

        taskRows.length
          ? h('section', { style: { display: 'grid', gap: 5 } },
              h(SectionHead, {
                title: 'Задачи',
                right: `${taskRows.length} ${pluralWord(taskRows.length, 'задача', 'задачи', 'задач')} · клик открывает`,
              }),
              h(SearchBox, { label: 'Найти расходы задачи', value: costQuery, onChange: setCostQuery }),
              needle && h('div', { style: small, role: 'status' }, found.length
                ? 'Найдено ' + found.length + ' · доли от всех задач за период' : 'Задачи не найдены'),
              topTasks.map((item, index) => h(SpendRow, {
                key: item.row.task,
                rank: index + 1,
                label: `${item.row.task} · ${item.row.title || ''}`,
                value: item.value.total > 0
                  ? rubAmount(item.value.total)
                  : (Object.keys(item.row.money || {}).length
                    ? moneyMap(item.row.money)
                    : tokens(item.row.tokens_in + item.row.tokens_out)),
                share: taskTotal && item.value.total ? sharePercent(item.value.total, taskTotal) : '',
                ratio: item.value.total / maxTask,
                hint: (item.row.status || '')
                  + (item.value.api !== null ? ` · API ${moneyMap(item.row.money)} ${rubAmount(item.value.api)}` : '')
                  + (item.row.codex_week
                    ? ` · Codex +${points(item.row.codex_week)}${item.value.codex ? ` ${rubAmount(item.value.codex)}` : ''}`
                    : ''),
                title: `Открыть ${item.row.task}: ${item.row.title || ''}`,
                onClick: () => props.onTask(item.row.task),
              })),
              !needle && taskRows.length > 7 && h('button', { type: 'button', className: 'ahp-action ahp-btn',
                onClick: () => setExpandedTasks(!expandedTasks) }, expandedTasks ? 'Свернуть задачи' : 'Все задачи · ' + taskRows.length))
          : h('section', { style: { display: 'grid', gap: 4 } },
              h(SectionHead, { title: 'Задачи' }),
              h('div', { style: { fontSize: 11.5, ...muted } }, 'За этот период расходы не связаны ни с одной задачей.')),

        projects.length
          ? h('section', { style: { display: 'grid', gap: 5 } },
              h(SectionHead, {
                title: 'Проекты',
                right: `${projectRows.length} ${pluralWord(projectRows.length, 'проект', 'проекта', 'проектов')}`,
              }),
              projects.map((item, index) => h(SpendRow, {
                key: item.row.project,
                rank: index + 1,
                label: item.row.project,
                value: item.value.total > 0
                  ? rubAmount(item.value.total)
                  : (Object.keys(item.row.money || {}).length
                    ? moneyMap(item.row.money)
                    : tokens(item.row.tokens_in + item.row.tokens_out)),
                share: projectTotal && item.value.total ? sharePercent(item.value.total, projectTotal) : '',
                ratio: item.value.total / maxProject,
                hint: `${item.row.sessions || 0} ${pluralWord(item.row.sessions || 0, 'сессия', 'сессии', 'сессий')}`
                  + (item.row.tasks ? ` · ${item.row.tasks} ${pluralWord(item.row.tasks, 'задача', 'задачи', 'задач')}` : '')
                  + (item.value.total > 0 && item.value.api !== null && item.value.codex
                    ? ` · API ${rubAmount(item.value.api)} · Codex ${rubAmount(item.value.codex)}`
                    : ''),
              })),
              projectRows.length > 5 && h('button', { type: 'button', className: 'ahp-action ahp-btn',
                onClick: () => setExpandedProjects(!expandedProjects) }, expandedProjects ? 'Свернуть проекты' : 'Все проекты · ' + projectRows.length))
          : null,

        apiRows.length
          ? h('section', { style: { display: 'grid', gap: 5 } },
              h(SectionHead, {
                title: 'По API и моделям',
                right: `${apiRows.length} ${pluralWord(apiRows.length, 'позиция', 'позиции', 'позиций')}`,
              }),
              apiRows.slice(0, 8).map((item, index) => {
                const billing = item.row.billing === 'plan' ? 'подписка' : 'API'
                return h(SpendRow, {
                  key: item.row.api + (item.row.model || ''),
                  rank: index + 1,
                  label: `${item.row.label}${item.row.model ? ` · ${item.row.model}` : ''}`,
                  value: item.value.total > 0
                    ? rubAmount(item.value.total)
                    : (Object.keys(item.row.money || {}).length
                      ? moneyMap(item.row.money)
                      : tokens(item.row.tokens_in + item.row.tokens_out)),
                  ratio: item.value.total / maxApi,
                  color: billing === 'подписка' ? DATA.codex : DATA.api,
                  hint: `${billing}`
                    + (item.row.sessions ? ` · ${item.row.sessions} ${pluralWord(item.row.sessions, 'сессия', 'сессии', 'сессий')}` : '')
                    + (item.value.api !== null ? ` · ${moneyMap(item.row.money)} ${rubAmount(item.value.api)}` : '')
                    + (item.row.codex_week
                      ? ` · Codex +${points(item.row.codex_week)}${item.value.codex ? ` ${rubAmount(item.value.codex)}` : ''}`
                      : '')
                    + ` · вход ${tokens(item.row.tokens_in + item.row.cache_read)} / выход ${tokens(item.row.tokens_out)}`,
                })
              }))
          : null,

        h('section', { style: { ...cardStyle, display: 'grid', gap: 6 } },
          h(SectionHead, { title: 'Активность', right: periodLabel }),
          h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '6px 8px' } },
            metrics.map(([label, value, hint]) => h('div', { key: label, style: { display: 'grid', gap: 1, minWidth: 0 } },
              h('div', { style: { fontSize: 10, ...muted } }, label),
              h('div', { style: { fontFamily: mono, fontSize: 13, ...numberStyle } }, value),
              hint ? h('div', { style: { fontSize: 9.5, ...muted, lineHeight: 1.25 } }, hint) : null)))),

        (spend.unattributed && spend.unattributed.sessions)
          ? h('details', { style: { ...cardStyle, fontSize: 11.5 } },
              h('summary', {
                className: 'ahp-summary',
                style: { cursor: 'pointer', display: 'flex', gap: 6, alignItems: 'baseline', flexWrap: 'wrap' },
              },
                h('span', { className: 'ahp-chevron', 'aria-hidden': 'true', style: { fontSize: 9, opacity: 0.6 } }, '▶'),
                h('span', { style: sectionTitle }, 'Без номера задачи'),
                h('span', { style: { ...muted, fontSize: 10.5 } },
                  `${spend.unattributed.sessions} ${pluralWord(spend.unattributed.sessions, 'сессия', 'сессии', 'сессий')} · ${moneyMap(spend.unattributed.money)}`)),
              h('div', { style: { display: 'grid', gap: 4, marginTop: 6 } },
                h('div', { style: muted },
                  'Эти суммы уже входят в проекты и в итог, но не попали в карточки: номер задачи не нашёлся. '
                  + 'Связь появляется сама из журнала команд; вручную: spend.py link <сессия> T-XXXX.'),
                (spend.unattributed.entries || []).slice(0, 10).map(entry => h('div', {
                  key: entry.id,
                  style: { display: 'flex', gap: 6, alignItems: 'baseline', opacity: 0.78 },
                },
                  h('span', { style: { fontFamily: mono, fontSize: 10.5, flexShrink: 0 } }, String(entry.id || '').slice(-8)),
                  h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, entry.title || entry.model || ''),
                  h('span', { style: { marginLeft: 'auto', fontFamily: mono, flexShrink: 0, ...numberStyle } },
                    typeof entry.money === 'number'
                      ? usdLike(entry.money, entry.currency, { digits: 3 })
                      : tokens(entry.tokens_in + entry.tokens_out))))))
          : null,

        h('div', { style: { fontSize: 10.5, ...muted } },
          [
            spend.sources
              ? `источники: DSH ${spend.sources.dsh.sessions} · Codex ${spend.sources.codex.sessions} · всего ${sourceSessions} ${pluralWord(sourceSessions, 'сессия', 'сессии', 'сессий')}`
              : '',
            spend.generated_at
              ? `собрано ${new Date(spend.generated_at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}`
              : '',
          ].filter(Boolean).join(' · ')),
      )
    }

    function rowValue(row) {
      const moneyTotal = Object.values(row.money || {}).reduce((sum, value) => sum + (Number(value) || 0), 0)
      return moneyTotal > 0 ? moneyTotal : ((row.tokens_in || 0) + (row.cache_read || 0) + (row.tokens_out || 0))
    }

    // ------------------------------------------------------------ панель

    function extractText(result) {
      if (typeof result === 'string') return result
      if (!result || typeof result !== 'object') return ''
      if (typeof result.text === 'string') return result.text
      const inner = result.value && typeof result.value === 'object' ? result.value : null
      if (inner && typeof inner.text === 'string') return inner.text
      const bytes = result.data || (inner && inner.data)
      if (bytes) {
        try {
          return new TextDecoder('utf-8').decode(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes))
        } catch (error) {
          return ''
        }
      }
      return ''
    }

    function resultField(result, name) {
      if (!result || typeof result !== 'object') return undefined
      if (result[name] !== undefined) return result[name]
      const inner = result.value && typeof result.value === 'object' ? result.value : null
      return inner ? inner[name] : undefined
    }

    // Чтение файла постранично: workspaceFiles.read отдаёт не больше страницы
    // строк, а storage/spend.json больше одной страницы. Читаем до eof, но с
    // потолком 2000 страниц (100 тыс. строк), чтобы не зациклиться на сбое.
    async function readWholeFile(remote, sessionId, path, pageLimit = 2000) {
      const parts = []
      let offset = 1
      for (let page = 0; page < pageLimit; page += 1) {
        const result = await Promise.resolve(remote.workspaceFiles.read(sessionId, path, { offset }))
        const text = extractText(result)
        const lines = Number(resultField(result, 'lines')) || 0
        if (text) parts.push(text)
        const eof = resultField(result, 'eof')
        if (!lines || eof !== false) return parts.join('\n')
        offset += lines
      }
      throw new Error('превышен лимит страниц')
    }


    function RulesView({ remote, sessionId, onOpenFile }) {
      const [query, setQuery] = React.useState('')
      const [preset, setPreset] = React.useState('base')
      const [category, setCategory] = React.useState('')
      const [selected, setSelected] = React.useState(RULE_TOKEN_PRESETS.base)
      const [calculatorOpen, setCalculatorOpen] = React.useState(false)
      const [revision, refresh] = React.useState(0)
      const [measurements, setMeasurements] = React.useState(null)
      const [calls, setCalls] = React.useState('100')
      const [cached, setCached] = React.useState('0')
      const [inputPrice, setInputPrice] = React.useState('')
      const [cachePrice, setCachePrice] = React.useState('')

      React.useEffect(() => {
        if (!calculatorOpen) return
        let active = true
        setMeasurements(null)
        Promise.all(selected.map(async path => {
          try {
            const content = await readWholeFile(remote, sessionId, path, 50)
            if (!content.trim()) throw new Error('нет текста')
            if (path === 'AGENTS.md' && !content.includes('Local AI Hub')) throw new Error('другая рабочая папка')
            return { path, tokens: estimateRuleTokens(content) }
          } catch (error) {
            return { path, tokens: null }
          }
        })).then(rows => {
          if (active) setMeasurements({ selected, revision, rows })
        })
        return () => { active = false }
      }, [remote, sessionId, selected, revision, calculatorOpen])

      const rows = measurements?.selected === selected && measurements.revision === revision
        ? measurements.rows : null
      const total = rows?.reduce((sum, row) => row.tokens
        ? [sum[0] + row.tokens[0], sum[1] + row.tokens[1]] : sum, [0, 0])
      const format = (value) => value.toLocaleString('ru-RU')
      const range = ([min, max], formatter = format) => min === max
        ? formatter(min) : formatter(min) + '–' + formatter(max)
      const missing = rows?.filter(row => !row.tokens).length || 0
      const measured = rows && rows.length - missing
      const requestCount = Number(calls)
      const cacheShare = Number(cached) / 100
      const validTraffic = calls !== '' && Number.isSafeInteger(requestCount) && requestCount >= 0
        && requestCount <= 1000000 && cached !== '' && cacheShare >= 0 && cacheShare <= 1
      const validRate = price => price.trim() !== '' && Number.isFinite(Number(price)) && Number(price) >= 0
      const validPrice = (cacheShare === 1 || validRate(inputPrice)) && (cacheShare === 0 || validRate(cachePrice))
      const usd = (value) => value.toLocaleString('ru-RU', { style: 'currency', currency: 'USD', maximumFractionDigits: 5 })
      const normal = (text) => text.toLocaleLowerCase('ru-RU').replace(/ё/g, 'е')
      const terms = normal(query.trim()).split(/\s+/).filter(Boolean)
      const groups = RULE_GROUPS.filter(([title]) => !category || category === title).map(([title, rules]) => [
        title, rules.filter(rule => terms.every(word => normal([title, ...rule].join(' ')).includes(word))),
      ]).filter(([, rules]) => rules.length)
      const count = groups.reduce((sum, [, rules]) => sum + rules.length, 0)

      const sourceButton = (path) => h('button', {
        key: path, type: 'button', className: 'ahp-link ahp-rules-source',
        onClick: () => onOpenFile(path), title: 'Открыть ' + path,
      }, path.split('/').pop())
      const numberField = (label, value, setter, extra) => h('label', { className: 'ahp-rules-field' },
        h('span', null, label),
        h('input', { type: 'number', min: 0, value, onChange: event => setter(event.target.value), ...extra }))

      return h('section', { className: 'ahp-rules' },
        h('div', { className: 'ahp-rules-intro' },
          h('h2', null, 'Принципы работы'),
          h('p', null, 'От цели до проверенного результата. Точные правила и их источники ниже.'),h('div',{className:'ahp-rule-flow'},['Цель','План','Задача','Исполнение','Проверка'].map((x,i)=>h('span',{key:x},h('i',null,i+1),x)))),
        h(SearchBox, { value: query, onChange: setQuery, label: 'Поиск по правилам и источникам' }),
        h('details', { className: 'ahp-rules-budget', style: { order: 2 }, onToggle: event => setCalculatorOpen(event.currentTarget.open) },
          h('summary', null,
            h('strong', null, 'Бюджет инструкций'),
            measured ? h('span', null, '≈ ' + range(total) + (missing ? ' токенов · частично' : ' токенов для выбранных файлов')) : null),
          h('div', { className: 'ahp-rules-budget-body' },
            h('p', null, 'Оценка условного запроса, содержащего целиком выбранные документы. Это не фактический контекст агента и не счёт.'),
            h('label', { className: 'ahp-rules-field' },
              h('span', null, 'Набор документов'),
              h('select', {
                value: preset,
                onChange: event => {
                  const key = event.target.value
                  setPreset(key)
                  setSelected(RULE_TOKEN_PRESETS[key])
                },
              },
                h('option', { value: 'base' }, 'Вход в AI-Hub'),
                h('option', { value: 'developer' }, 'Разработчик'),
                h('option', { value: 'coordinator' }, 'Координатор с приёмкой'),
                preset === 'custom' ? h('option', { value: 'custom', disabled: true }, 'Свой набор') : null)),
            h('details', { className: 'ahp-rules-docs' },
              h('summary', null, 'Документы (' + selected.length + ')'),
              h('div', { className: 'ahp-rules-doc-list' },
                RULE_TOKEN_FILES.map(path => {
                  const row = rows?.find(item => item.path === path)
                  return h('div', { key: path, className: 'ahp-rules-doc' },
                    h('label', null,
                      h('input', { type: 'checkbox', checked: selected.includes(path), onChange: event => {
                        const checked = event.target.checked
                        setPreset('custom')
                        setSelected(previous => checked ? [...previous, path] : previous.filter(item => item !== path))
                      } }),
                      h('span', null, path)),
                    row ? h('span', { style: small }, row.tokens ? '≈ ' + range(row.tokens) : 'нет доступа') : null)
                }))),
            h('div', { className: 'ahp-rules-measure', role: 'status' },
              !selected.length ? 'Выберите документы для расчёта.'
                : !rows ? 'Читаю выбранные документы…'
                : !measured ? 'Документы недоступны в текущем контуре. Проверьте подключение панели.'
                : '≈ ' + range(total) + ' входных токенов. Прочитано ' + measured + ' из ' + rows.length + ' документов.',
              rows && missing ? h('span', null, 'Показана только доступная часть; полную стоимость определить нельзя.') : null,
              h('button', {
                type: 'button', className: 'ahp-link', disabled: !selected.length,
                onClick: () => refresh(value => value + 1),
              }, 'Перечитать документы')),
            h('div', { className: 'ahp-rules-fields' },
              numberField('Запросов за период', calls, setCalls, { step: 1, max: 1000000 }),
              numberField('Доля токенов из кэша, %', cached, setCached, { step: 'any', max: 100 }),
              numberField('Вход, $ за 1 млн', inputPrice, setInputPrice, { step: 'any', placeholder: 'Ваш тариф' }),
              numberField('Из кэша, $ за 1 млн', cachePrice, setCachePrice, { step: 'any', placeholder: 'Ваш тариф' })),
            measured && missing === 0 && validTraffic ? h('div', { className: 'ahp-rules-result', 'aria-live': 'polite' },
              h('strong', null, '≈ ' + range(total.map(value => value * requestCount)) + ' токенов за период'),
              h('span', null, validPrice
                ? '≈ ' + range(ruleInputCost(total, requestCount, cacheShare, Number(inputPrice), Number(cachePrice)), usd)
                : 'Укажите тарифы для оценки стоимости.')) : null,
            h('details', { className: 'ahp-rules-method' },
              h('summary', null, 'Как читать оценку'),
              h('p', null, 'Диапазон рассчитан локально по числу кириллических, латинских и прочих символов. Точное число зависит от токенизатора модели. В расчёт входят целые выбранные файлы. Системные инструкции ИИ-клиента и правила вне набора могут увеличить фактический вход.'),
              h('p', null, 'Запросы — вызовы модели, включая повторы с инструментами. Цена учитывает только входные токены и заданную долю кэша. Подписка учитывается отдельно по окнам и лимитам.'),
              h('p', null, 'Фактический вход может включать историю, инструменты и системные инструкции. Выходные токены, вызовы инструментов и цены подписки в эту оценку не входят.')))),
        h(FilterBar, { value: category, onChange: setCategory, label: 'Тема правил',
          entries: [['', 'Все'], ...RULE_GROUPS.map(([title]) => [title, title])] }),
        h('div', { style: small, role: 'status' }, groups.length + ' ' + pluralWord(groups.length, 'категория', 'категории', 'категорий') + ' · ' + count + ' ' + pluralWord(count, 'правило', 'правила', 'правил')),
        h('div',{className:'ahp-rule-grid'},groups.map(([title, rules]) => h('details', {
          key: title + (terms.length || category ? ':search' : ''), className: 'ahp-rules-category',
          open: terms.length || category ? true : undefined,
        },
          h('summary', null, h('strong', null, title), h('span', null, rules.length)),
          h('div', { className: 'ahp-rules-list' }, rules.map(([name, description, ...sources]) =>
            h('article', { key: name },
              h('h3', null, name),
              h('p', null, description),
              h('div', { className: 'ahp-rules-sources' }, sources.map(sourceButton)))))))),
        !count ? h('p', null, 'Совпадений нет. Попробуйте другое слово или имя файла.') : null)
    }

    const RULE_TOKEN_FILES = [...new Set([
      ...Object.values(RULE_TOKEN_PRESETS).flat(),
      ...RULE_GROUPS.flatMap(([, rules]) => rules.flatMap(rule => rule.slice(2))),
    ])]

    export function preferredStatusTab(tabs,selected){
      if(tabs.some(t=>t.key===selected))return selected
      return tabs.find(t=>Number.isFinite(t.count)&&t.count>0)?.key||tabs.at(-1)?.key||''
    }

    function BalancesPanel(props) {
      const { sessionId } = props
      const uidRef = React.useRef(null)
      if (!uidRef.current) {
        panelInstanceSeq += 1
        uidRef.current = `ahp-panel-${panelInstanceSeq}`
      }
      const panelId = `${uidRef.current}-content`
      const [state, setState] = React.useState({ status: 'loading', tasksReadStatus:'loading' })
      const [taskClock,setTaskClock]=React.useState(Date.now)
      const taskFlight=React.useRef(null)
      const [view, setView] = React.useState({ name: 'coordination' })
      const systemDetails = React.useRef(null)
      const [agentSection, setAgentSection] = React.useState(null)
      const agentHubRef = React.useRef(null), returnToAgents = React.useRef(false)
      React.useEffect(() => {
        if (view.name === 'list' && returnToAgents.current) {
          returnToAgents.current = false
          const hub = agentHubRef.current
          hub?.scrollIntoView({ block: 'nearest' })
          hub?.querySelector('[data-agent-section=agents]')?.focus()
        }
      }, [view.name])
      const [period, setPeriod] = React.useState('30')
      const [copied, setCopied] = React.useState('')
      const [folderBusy, setFolderBusy] = React.useState('')
      const [folderNote, setFolderNote] = React.useState('')
      // Выбранный переключатель задач и планов. Пустая строка — «как удобнее
      // сейчас»: открываем вкладку, которая ждёт владельца, иначе работу.
      const [query, setQuery] = React.useState('')
      const [runningOnly, setRunningOnly] = React.useState(false)
      const [projectScope, setProjectScope] = React.useState('')
      const [taskTab, setTaskTab] = React.useState('')
      const [planTab, setPlanTab] = React.useState('')

      // T-9000: у файлов панели разная скорость. Задачи меняются на каждую
      // команду hub.py и лежат в маленьком storage/tasks.json — их опрашиваем
      // часто, чтобы статус доезжал до экрана за пару секунд. Тяжёлый
      // storage/spend.json (~347 КБ, ~13 тыс. строк) пересобирается заданием
      // «AI-Hub balances» раз в 2 минуты, поэтому перечитывать его каждые 15 с
      // бессмысленно: он читается не чаще раза в минуту.
      const TASKS_POLL_MS = 4000
      const CORE_POLL_MS = 15000
      const SPEND_POLL_MS = 60000

      const spendReadAtRef = React.useRef(0)

      const readJson = (remote, path) => readWholeFile(remote, sessionId, path)
        .then(text => {
          return text ? JSON.parse(text) : null
        })

      // Быстрый опрос снимка задач и планов: оба раздела живут в одном
      // небольшом storage/tasks.json, поэтому смена статуса плана появляется
      // без ожидания balances/spend и без перезагрузки панели.
      const loadTasks = React.useCallback(() => {
        if(taskFlight.current)return taskFlight.current
        const remote = props.remote || props.ctx?.remote
        if (!remote || !remote.workspaceFiles) {
          setState(prev=>({...prev,tasksReadStatus:'unavailable'}));return Promise.resolve()
        }
        let deadline
        const timeout=new Promise((_,reject)=>{deadline=setTimeout(()=>reject(new Error('Task snapshot timeout')),7000)})
        const read=Promise.race([readJson(remote,'storage/tasks.json'),timeout])
          .then(tasksData=>{
            if(!validTaskSnapshot(tasksData))throw Error('Invalid task snapshot')
            setState(prev=>Date.parse(prev.tasksData?.generated_at)>Date.parse(tasksData.generated_at)?
              {...prev,tasksReadStatus:'unavailable'}:{...prev,tasksData,tasksReadStatus:'ok'})
          }).catch(()=>setState(prev=>({...prev,tasksReadStatus:'unavailable'})))
          .finally(()=>{clearTimeout(deadline);taskFlight.current=null;setTaskClock(Date.now())})
        taskFlight.current=read;return read
      }, [sessionId])

      // Every view subscribes only to the data it renders. Task freshness remains independent.
      const viewSources = {
        coordination: ['tasks','goals'], goals: ['tasks','goals'], list: ['tasks','goals','balances','economy','agents','attention','queue','spend'],
        task: ['tasks','economy','attention','queue','spend'], projects: ['tasks','projects','economy'],
        project: ['tasks','projects','economy','spend'], analytics: ['balances','economy','spend'],
        capabilities: ['agents','projects'], agent: ['agents'], rules: [],
      }
      const coreFlights = React.useRef(new Map())
      const loadCore = React.useCallback((options) => {
        const opts = options || {}, wanted = new Set(opts.sources || [])
        const withSpend = wanted.has('spend') && opts.withSpend === true
        if (!opts.silent) setState(prev => ({ ...prev, status: prev.report ? 'refreshing' : 'loading' }))
        const remote = props.remote || props.ctx?.remote
        if (!remote || !remote.workspaceFiles) {
          setState(prev=>({ ...prev, status: 'error', detail: 'нет доступа к файлам рабочей папки' }))
          return Promise.resolve()
        }
        const once = (path, reader) => {
          if(coreFlights.current.has(path))return coreFlights.current.get(path)
          let deadline
          const timeout=new Promise((_,reject)=>{deadline=setTimeout(()=>reject(Error('Panel source timeout')),7000)})
          const request=Promise.race([Promise.resolve().then(reader),timeout]).finally(()=>{clearTimeout(deadline);if(coreFlights.current.get(path)===request)coreFlights.current.delete(path)})
          coreFlights.current.set(path,request);return request
        }
        const read = (source, fallback) => {
          if (source==='spend'?!withSpend:!wanted.has(source))return Promise.resolve(undefined)
          const path='storage/'+source+'.json'
          return once(path,()=>readJson(remote,path)).catch(error=>source==='balances'?{__error:error}:fallback)
        }
        return Promise.all([
          read('balances',null), read('spend',undefined), read('economy',null), read('agents',null),
          read('attention',null), read('queue',null), read('projects',null), read('goals',null),
          once('storage/version.json',()=>readJson(remote,'storage/version.json')).catch(()=>null),
          once('VERSION',()=>readWholeFile(remote,sessionId,'VERSION')).catch(()=>''),
        ]).then(([balances, spend, economy, agentsData, attention, queue, projectsData, goalsData, versionData, versionText]) => {
          // Only requested sources update state; missing unrequested reads never masquerade as failures.
          if (withSpend) spendReadAtRef.current = Date.now()
          setState(prev=>{
            const next = {...prev,status:'ok',loadedAt:Date.now(),versionData:versionData||prev.versionData||null,
              versionCurrent:String(versionText||'').trim()||prev.versionCurrent||''}
            if(balances!==undefined){next.noBalances=!balances||Boolean(balances.__error);next.report=next.noBalances?null:balances}
            for(const [key,value] of Object.entries({economy,agentsData,attention,queue,spend}))if(value!==undefined)next[key]=value
            if(projectsData!==undefined){next.projectsData=projectsData||prev.projectsData||null;next.projectsReadStatus=projectsData?'ok':'unavailable'}
            if(goalsData!==undefined)next.goalsData=goalsData
            return next
          })
        }).catch(error=>setState(prev=>({...prev,status:'error',detail:String(error && error.message || error)})))
      }, [sessionId])

      const selectedSources=viewSources[view.name]||viewSources.list
      const refreshView = React.useCallback((force=false,silent=true)=>{
        const withSpend=force||Date.now()-spendReadAtRef.current>=SPEND_POLL_MS
        return Promise.all([selectedSources.includes('tasks')?loadTasks():Promise.resolve(),
          loadCore({sources:selectedSources,withSpend,silent})])
      }, [view.name,loadCore,loadTasks])
      const loadAll=React.useCallback(()=>refreshView(true,false),[refreshView])
      const manualRefreshRef=React.useRef(props.refresh)
      React.useEffect(()=>{
        const changed=manualRefreshRef.current!==props.refresh
        manualRefreshRef.current=props.refresh
        if(changed&&!document.hidden)refreshView(true,false)
      },[props.refresh,refreshView])
      React.useEffect(() => {
        if(!document.hidden)refreshView(false,false)
        const tasksTimer = selectedSources.includes('tasks')?setInterval(() => {
          if (!document.hidden) loadTasks()
        }, TASKS_POLL_MS):null
        const coreTimer = setInterval(() => {
          if (!document.hidden)loadCore({sources:selectedSources,silent:true,
            withSpend:Date.now()-spendReadAtRef.current>=SPEND_POLL_MS})
        }, CORE_POLL_MS)
        const onVisible = () => {
          if (document.hidden) return
          setTaskClock(Date.now());refreshView()
        }
        document.addEventListener('visibilitychange', onVisible)
        return () => {
          if(tasksTimer!==null)clearInterval(tasksTimer)
          clearInterval(coreTimer)
          document.removeEventListener('visibilitychange', onVisible)
        }
      }, [refreshView,loadTasks,loadCore])

      const report = state.report
      const spend = state.spend
      const queue = state.queue
      // Версия и обновление: VERSION читается из корня рабочей папки, результат
      // проверки — storage/version.json (tools/version.py). Если файлов нет,
      // панель просто не показывает метку.
      const versionCurrent = state.versionCurrent || ''
      const versionInfo = state.versionData || null
      const versionUpdate = !!(versionInfo && versionInfo.update_available && versionInfo.latest)
      const versionTitle = versionUpdate
        ? `Доступно обновление ${versionInfo.latest} (сейчас ${versionCurrent}). Нажмите, чтобы открыть выпуск.`
        : (versionCurrent ? `Версия AI-Hub ${versionCurrent}` : 'Версия AI-Hub')
      const openVersion = () => {
        try {
          if (versionInfo && versionInfo.url) { const u = new URL(versionInfo.url); if(u.protocol === 'https:' && u.hostname === 'github.com') window.open(u.href, '_blank', 'noopener,noreferrer') }
        } catch {}
      }
      const waiting = Array.isArray(queue?.waiting) ? queue.waiting : []
      const waitingByTask = new Map(waiting.map(item => [item.id, item]))
      const taskSource=lastKnownTaskSnapshot(state.tasksData||report||{},state.tasksReadStatus)
      const tasksSourceTime=Date.parse(taskSource.generated_at)
      const taskKnown=taskSnapshotFresh(taskSource,Math.max(taskClock,Date.now()))
      React.useEffect(()=>{
        if(state.tasksReadStatus!=='ok'||!Number.isFinite(tasksSourceTime))return
        const remaining=tasksSourceTime+TASK_SNAPSHOT_TTL-Date.now()+1
        if(remaining<=0)return
        const timer=setTimeout(()=>setTaskClock(Date.now()),remaining)
        return()=>clearTimeout(timer)
      },[tasksSourceTime,state.tasksReadStatus])
      const taskReading=state.tasksReadStatus==='loading'&&!state.tasksData
      const taskIssue=state.tasksReadStatus==='unavailable'?'Не удалось обновить задачи и планы.':taskReading?'Загрузка задач и планов…':'Снимок задач и планов устарел.'
      const taskNotice=taskIssue+(state.tasksData||report?.tasks?' Показаны последние доступные данные. Текущие статусы неизвестны.':' Текущие статусы неизвестны.')
      const tasksSourceLabel = 'Снимок статусов: ' + (Number.isFinite(tasksSourceTime)
        ? new Date(tasksSourceTime).toLocaleString('ru-RU') : 'время неизвестно')
      const tasks = (taskSource.tasks && taskSource.tasks.items) || []
      const providedOpen = taskSource.open_tasks?.items || []
      const openTasks = Array.from(new Map([...tasks.filter(item =>
        ['RUNNING', 'REVIEW', 'BLOCKED', 'PLANNING', 'WAITING_APPROVAL', 'QUEUED', 'DEFERRED'].includes(item.status)), ...providedOpen]
        .map(item => [item.id, item])).values())
      const plans = (taskSource.plans && taskSource.plans.items) || []
      const pausedSnapshot = taskSource.plans?.paused?.items || []
      // Вкладка «Все»: полный список, включая закрытые планы; старый снимок может быть неполным.
      const recentPlanSource = taskSource.plans?.recent || {}
      const recentPlans = (Array.isArray(recentPlanSource.items) && recentPlanSource.items.length
        ? recentPlanSource.items
        : plans.concat(pausedSnapshot))
        .slice()
        .sort((a, b) => String(b.created || '').localeCompare(String(a.created || ''))
          || String(b.id || '').localeCompare(String(a.id || '')))
      const recentPlansTotal = Number(recentPlanSource.total) || recentPlans.length
      // Полный снимок может содержать PAUSED за пределами короткой секции paused.items.
      const pausedPlans = Array.from(new Map([...pausedSnapshot, ...recentPlans]
        .filter(item => item.status === 'PAUSED').map(item => [item.id, item])).values())
      const pausedPlansTotal = Math.max(Number(taskSource.plans?.paused?.total) || 0, pausedPlans.length)
      // Планы, которые стоят именно из-за владельца: остальным нужен агент.
      const { owner: ownerPlans, active: activePlans, working: workingPlans, waiting: eventPlans, cards: planCardsById, ownerTotal: ownerPlansTotal } = partitionPlanCards(taskSource)
      const workGoalMarkers=goalWorkMarkers(state.goalsData,[...new Map([...recentPlans,...pausedPlans,...plans].map(p=>[p.id,p])).values()]);
      const projectCountsKnown=taskKnown&&Number.isInteger(taskSource.open_tasks?.total)&&openTasks.length===taskSource.open_tasks.total;
      const spendTasks = (spend && spend.tasks) || {}
      const economy = state.economy || null
      const rates = (economy && economy.control && economy.control.rates) || {}
      const ratesDaily = (() => {
        const block = economy && economy.control && economy.control.rates_daily
        if (!block || !block.days) return null
        return { ...block, dates: Object.keys(block.days).sort() }
      })()
      const perPercent = economy && economy.control && economy.control.codex
        && typeof economy.control.codex.per_percent_rub === 'number'
        ? economy.control.codex.per_percent_rub
        : null
      const producedAt = report && report.generated_at ? new Date(report.generated_at) : null
      const produced = producedAt && !isNaN(producedAt.getTime()) ? producedAt.toLocaleTimeString() : ''
      const ageMinutes = producedAt && !isNaN(producedAt.getTime())
        ? Math.max(0, Math.round((Date.now() - producedAt.getTime()) / 60000))
        : null
      const ageText = ageMinutes === null ? ''
        : ageMinutes < 1 ? 'только что'
        : ageMinutes < 60 ? `${ageMinutes} мин назад`
        : ageMinutes < 1440 ? `${Math.floor(ageMinutes / 60)} ч ${ageMinutes % 60} мин назад`
        : `${Math.floor(ageMinutes / 1440)} дн. назад`
      // Сбор идёт каждые 2 минуты: если файл старше 5 минут, задание планировщика не отработало.
      const stale = ageMinutes !== null && ageMinutes > 5
      const refreshed = state.loadedAt ? new Date(state.loadedAt).toLocaleTimeString() : ''
      const spending = spend && spend.generated_at ? new Date(spend.generated_at).toLocaleTimeString() : ''

      const copyCommand = async command => {
        try {
          await navigator.clipboard.writeText(command)
          setCopied('Скопировано')
          setTimeout(() => setCopied(current => current === 'Скопировано' ? '' : current), 1800)
          return true
        } catch {
          setCopied('Скопируйте вручную · ' + command)
          return false
        }
      }

      // Кнопки «папка» открывают каталог задач или планов в проводнике Windows.
      // Абсолютный путь берём у workspaceFiles.stat, а не собираем из
      // относительного пути. Для каталога нельзя просить action: 'reveal':
      // Windows Explorer тогда делает /select каталога и открывает его родителя
      // (корень рабочей папки). Без action каталог открывается сам.
      const openWorkspaceFolder = (kind, seedPath, fallbackName) => {
        if (folderBusy) return
        const remote = props.remote || props.ctx?.remote
        if (!remote || !remote.workspaceFiles || !remote.workspaceFiles.stat
          || !remote.session || !remote.session.openWorkspacePath) {
          setFolderNote('открытие папки недоступно')
          return
        }
        setFolderBusy(kind)
        setFolderNote('')
        Promise.resolve(remote.workspaceFiles.stat(sessionId, seedPath)).then(result => {
          const absolutePath = resultField(result, 'absolutePath')
          if (!absolutePath) throw new Error('нет абсолютного пути')
          const separator = absolutePath.includes('\\') ? '\\' : '/'
          let folder = absolutePath.slice(0, absolutePath.lastIndexOf(separator))
          if (fallbackName) {
            // storage/tasks.json → корень рабочей папки → tasks/
            const storage = folder
            folder = `${storage.slice(0, storage.lastIndexOf(separator))}${separator}${fallbackName}`
          }
          return Promise.resolve(remote.session.openWorkspacePath({ path: folder }))
            .then(response => {
              if (response && response.ok === false) throw new Error('хост отказал')
            })
            .catch(() => {
              copyCommand(folder)
              setFolderNote('путь скопирован')
            })
        }).catch(() => {
          setFolderNote('не удалось открыть папку')
        }).then(() => setFolderBusy(''))
      }

      const openCard = (item) => {
        if (!item) return
        try {
          props.openTask(item)
        } catch (error) {
          // Открытие карточки недоступно — остаётся копирование командой.
        }
      }

      const openStats = (item) => setView({ name: 'task', id: item.id, from: 'panel' })
      const openProject = (project) => setView({ name: 'project', id: project.id })
      // Деталь задачи из карточки проекта возвращает туда же, откуда пришли.
      const openProjectTask = (item) => setView({
        name: 'task', id: item.id, from: 'projects', projectId: view.id,
      })
      // Документ (профиль, навык, знание) открывается тем же механизмом, что
      // и карточка: панель передаёт путь, хост открывает файл в боковой панели.
      const openFile = (filePath) => {
        if (filePath) openCard({ path: filePath })
      }
      const agentsData = state.agentsData || null
      const updates = recentCapabilities(Array.isArray(agentsData?.capabilities) ? agentsData.capabilities : [])
      const agentById = (id) => ((agentsData && agentsData.agents) || []).find(agent => agent.id === id) || null
      const agentCurrent = view.name === 'agent' ? agentById(view.id) : null
      const projectsData = state.projectsData || null
      const projectCurrent = view.name === 'project'
        ? ((projectsData && projectsData.projects) || []).find(item => item.id === view.id) || null
        : null
      // T-9000: пятая вкладка — «Проекты». Карточка проекта помнит, из какого
      // раздела её открыли, а деталь задачи — из какого проекта.
      const activeTab = view.name === 'coordination' ? 'coordination'
        : view.name === 'goals' ? 'goals'
        : view.name === 'rules' ? 'rules'
        : view.name === 'capabilities' ? 'capabilities'
        : view.name === 'analytics' ? 'analytics'
        : view.name === 'task' ? (view.from === 'agents' ? 'panel' : (view.from || 'panel'))
        : view.name === 'agent' ? 'panel'
        : view.name === 'projects' || view.name === 'project' ? 'projects'
        : 'panel'
      const activeTabLabel = (PANEL_TABS.find(item => item.key === activeTab) || PANEL_TABS[0]).label
      const showTab = (tab) => setView({ name: tab === 'panel' ? 'list' : tab })
      const showRules = view.name === 'rules'
      // В детали показываем отдельную строку с названием: подпись вкладки
      // говорит, где мы, а «Задача», «Агент · имя» и «Проект · имя» — что именно открыто.
      const detailTitle = view.name === 'task' ? 'Задача'
        : view.name === 'agent' ? (agentCurrent ? `Агент · ${agentCurrent.name}` : 'Агент')
        : view.name === 'project' ? (projectCurrent ? `Проект · ${projectCurrent.title || projectCurrent.id}` : 'Проект')
        : ''
      const backTarget = view.name === 'agent' ? { name: 'list' }
        : view.name === 'task' && view.from === 'analytics' ? { name: 'analytics' }
        : view.name === 'task' && view.from === 'agents' ? (view.agentId ? { name: 'agent', id: view.agentId } : { name: 'list' })
        : view.name === 'task' && view.from === 'projects' ? { name: 'project', id: view.projectId }
        : view.name === 'project' ? { name: 'projects' }
        : { name: 'list' }
      const backTitle = view.name === 'agent' ? 'Назад к агентам'
        : view.name === 'task' && view.from === 'analytics' ? 'Назад к аналитике расходов'
        : view.name === 'task' && view.from === 'agents' ? 'Назад к агенту'
        : view.name === 'task' && view.from === 'projects' ? 'Назад к проекту'
        : view.name === 'project' ? 'Назад к проектам'
        : 'Назад к рабочей панели'
      // После возврата кнопка «←» исчезает: фокус отдаём активной вкладке,
      // иначе клавиатурному пользователю начинать обход панели заново.
      const backTab = backTarget.name === 'analytics' ? 'panel'
        : backTarget.name === 'projects' || backTarget.name === 'project' ? 'projects'
        : 'panel'
      const goBack = () => {
        if ((view.name === 'agent' || view.from === 'agents') && backTarget.name === 'list') {
          returnToAgents.current = true
          setAgentSection('agents')
        }
        setView(backTarget)
        try {
          const tab = document.getElementById(`${uidRef.current}-tab-${backTab}`)
          if (tab && tab.focus) tab.focus()
        } catch (error) { /* фокус — улучшение, а не условие работы */ }
      }

      const cardFor = (id) => {
        const fromList = tasks.concat(openTasks).find(item => item.id === id)
        if (fromList) return fromList
        const spendTask = spendTasks[id]
        if (spendTask) {
          return {
            id, title: spendTask.title, status: spendTask.status, project: spendTask.project,
            created: spendTask.created, open: spendTask.open, path: spendTask.path,
          }
        }
        const card = spend && spend.cards ? spend.cards[id] : null
        if (card) {
          return { id, title: card.title, status: card.status, project: card.project, created: card.created, path: '' }
        }
        const queued = waiting.find(item => item.id === id)
        return queued ? { ...queued, status: 'QUEUED' } : null
      }

      const recentTotal = Number(taskSource.tasks && taskSource.tasks.total) || tasks.length
      const openTotal = Number(taskSource.open_tasks && taskSource.open_tasks.total) || openTasks.length
      const plansTotal = Number(taskSource.plans && taskSource.plans.total) || plans.length
      // Задачи, которые ждут владельца, — не «в работе» (T-9000): согласование
      // постановки (WAITING_APPROVAL) и приёмка результата (REVIEW). Это одна
      // вкладка переключателя, а не отдельная карточка (T-9000).
      const waitingTasks = openTasks.filter(item => item.status === 'WAITING_APPROVAL')
      const reviewTasks = openTasks.filter(item => item.status === 'REVIEW')
      // На согласовании идут первыми: с них начинается работа, приёмка — после.
      const ownerTasks = waitingTasks.concat(reviewTasks)
      const deferredTasks = openTasks.filter(item => item.status === 'DEFERRED')
        .sort((a, b) => String(b.created || '').localeCompare(String(a.created || ''))
          || String(b.id || '').localeCompare(String(a.id || '')))
      const eventTasks = openTasks.filter(t=>workflowBucket(taskWorkflowState(t))==='waiting')
      const activeTasks = openTasks.filter(item => taskWorkflowState(item)==='running')
      const workingTasks = activeTasks

      const ownerWaiting = ownerTasks.length + ownerPlans.length
      const ownerTasksHint = ownerTasks.length
        ? `${ownerTasks.length} ${pluralWord(ownerTasks.length, 'задача', 'задачи', 'задач')}`
          + (reviewTasks.length
            ? (waitingTasks.length ? ` (${reviewTasks.length} на приёмке)` : ' на приёмке')
            : '')
        : ''
      const ownerWaitingHint = [
        ownerTasksHint,
        ownerPlans.length ? `${ownerPlans.length} ${pluralWord(ownerPlans.length, 'план', 'плана', 'планов')}` : '',
      ].filter(Boolean).join(' · ') || 'ничего не ждут'
      const ownerKindsHint = [
        waitingTasks.length ? `${waitingTasks.length} на согласовании` : '',
        reviewTasks.length ? `${reviewTasks.length} на приёмке` : '',
      ].filter(Boolean).join(' · ')
      // Вкладки задач и планов доступны даже при нулевом счётчике.
      const taskTabs = [
        { key: 'waiting', label: 'Ждут меня', count: ownerTasks.length,
          dot: OWNER_WAITING_COLOR, title: 'Показать: задачи, ждущие вашего решения' },
        { key: 'active', label: 'В работе', count: activeTasks.length,
          dot: WORKFLOW_PALETTE.running, title: 'Только выполняемые задачи RUNNING без ожидания события' },

        { key: 'event', label: 'В ожидании', count: eventTasks.length, dot: WORKFLOW_PALETTE.waiting, title: 'Ожидают события, срока, запуска или устранения блокировки' },
        { key: 'deferred', label: 'Отложенные', count: deferredTasks.length,
          dot: WORKFLOW_PALETTE.deferred, title: 'Показать: отложенные задачи' },
        { key: 'recent', label: 'Все', count: recentTotal,
          dot: WORKFLOW_PALETTE.terminal, title: 'Все задачи, включая закрытые' },
      ]
      const taskTabValue = preferredStatusTab(taskTabs,taskTab==='pending'?'event':taskTab)
      const cards = new Map([...tasks, ...openTasks].map(item => [item.id, item]))
      const currentSignals=attentionState(state.attention,cards,Boolean(taskSource.tasks||taskSource.open_tasks))
      const signals=taskKnown?currentSignals:{...currentSignals,details:new Map(),alerts:currentSignals.alerts.filter(x=>x.kind==='money')}
      const scopeOptions = [...new Set([...openTasks, ...plans, ...tasks, ...recentPlans, ...pausedPlans]
        .map(item => item.project).filter(Boolean))].sort()
      const scope = scopeOptions.includes(projectScope) ? projectScope : ''
      const taskSelection = taskTabValue === 'waiting' ? ownerTasks
        : taskTabValue === 'event' ? eventTasks
        : taskTabValue === 'deferred' ? deferredTasks
        : taskTabValue === 'recent' ? tasks
        : activeTasks
      const taskEmptyText = taskTabValue === 'waiting' ? 'Задач, ждущих вашего решения, нет'
        : taskTabValue === 'event' ? 'Нет задач в ожидании'
        : taskTabValue === 'deferred' ? 'Отложенных задач нет'
        : taskTabValue === 'recent' ? 'Задач пока нет'
        : 'Нет задач в работе'
      // Явное ожидание события отличается от паузы и решения владельца.
      const planTabs = [
        { key: 'waiting', label: 'Ждут меня', count: ownerPlansTotal,
          dot: OWNER_WAITING_COLOR, title: 'Планы, ждущие вашего решения' },
        { key: 'open', label: 'В работе', count: workingPlans.length,
          dot: WORKFLOW_PALETTE.running, title: 'Планы со связанной задачей в работе' },
        { key: 'event', label: 'В ожидании', count: eventPlans.length, dot:WORKFLOW_PALETTE.waiting, title:'Ожидают события, срока или следующего шага' },
        { key: 'paused', label: 'Отложенные', count: pausedPlansTotal,
          dot: WORKFLOW_PALETTE.deferred, title: 'Планы на паузе' },
        { key: 'recent', label: 'Все', count: recentPlansTotal,
          dot: WORKFLOW_PALETTE.terminal, title: 'Все планы, включая завершённые и отменённые' },
      ]
      const planTabValue = preferredStatusTab(planTabs,planTab)
      const planSelection = planTabValue === 'waiting' ? ownerPlans
        : planTabValue === 'event' ? eventPlans
        : planTabValue === 'paused' ? pausedPlans
        : planTabValue === 'recent' ? recentPlans
        : workingPlans
      const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
      const searching = terms.length > 0 || Boolean(scope)
      const matches = rows => Array.from(new Map(rows.map(row => [row.id, row])).values()).filter(row => {
        const value = [row.id, row.title, row.project, row.status].join(' ').toLowerCase()
        return (!scope || row.project === scope) && terms.every(term => value.includes(term))
      })
      const taskRowsToShow = searching ? matches([...tasks, ...openTasks]) : taskSelection
      const planRowsToShow = searching ? matches([...recentPlans, ...pausedPlans, ...plans]) : planSelection
      const jump = name => {
        setQuery('')
        setProjectScope('')
        setRunningOnly(name === 'work' && workingTasks.length > 0)
        if (name === 'work') setTaskTab('active')
        if (name === 'owner') {
          if (!ownerWaiting) return
          if (ownerTasks.length) setTaskTab('waiting')
          else { setPlanTab('waiting'); name = 'plans' }
        }
        const target = ['work', 'owner'].includes(name) ? 'tasks' : name
        if ((target === 'budget' || target === 'quota') && systemDetails.current) systemDetails.current.open = true
        requestAnimationFrame(() => {
          const section = document.getElementById(panelId + '-' + target)
          section?.focus({ preventScroll: true })
          section?.scrollIntoView({ block: 'start' })
        })
      }
      const planRowsTotal = planTabs.find(tab => tab.key === planTabValue).count

      return h(TaskFreshness.Provider,{value:{known:taskKnown,at:tasksSourceTime}},h('div', {
        className: 'ahp-board', 'data-page': activeTab,'data-task-freshness':taskKnown?'known':taskReading?'loading':'unknown',
        style: { display: 'flex', flexDirection: 'column', height: '100%', boxSizing: 'border-box', minHeight: 0, padding: '12px 14px', gap: 10, fontSize: 13, lineHeight: 1.45 },
      },
        h('style', { key: 'panel-css' }, PANEL_CSS),
        h('nav', { className: 'ahp-topnav', 'aria-label': 'Рабочая панель' },
          h(PanelTabs, {
            value: activeTab,
            onChange: showTab,
            idPrefix: uidRef.current,
            panelId: report || state.tasksData || state.noBalances || showRules ? panelId : undefined,
          }),
          versionCurrent
            ? h('button', {
                type: 'button',
                className: 'ahp-chip ahp-btn',
                onClick: openVersion,
                title: versionTitle,
                'aria-label': versionTitle,
                style: {
                  marginLeft: 'auto', padding: '1px 8px', fontSize: 10.5,
                  color: versionUpdate ? '#c08a1e' : 'inherit',
                  opacity: versionUpdate ? 1 : 0.62,
                  fontVariantNumeric: 'tabular-nums',
                },
              }, `v${versionCurrent}${versionUpdate ? ' ↑' : ''}`)
            : null),

        detailTitle
          ? h('div', { style: { display: 'flex', alignItems: 'center', gap: 6, minWidth: 0, flexShrink: 0 } },
              h('button', {
                type: 'button',
                className: 'ahp-btn',
                onClick: goBack,
                title: backTitle,
                'aria-label': backTitle,
                style: { fontSize: 14, padding: '0 3px' },
              }, '←'),
              h('strong', { style: { fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, detailTitle))
          : null,

        selectedSources.includes('balances') && report && stale && h('div', {
          style: { fontSize: 11.5, color: '#c0473b', flexShrink: 0 },
          title: 'Балансы собирает задание планировщика «AI-Hub balances»',
        }, `Балансы устарели: собраны ${ageText}. Задание «AI-Hub balances» должно обновлять их каждые 2 минуты.`),

        activeTab !== 'coordination' && !showRules && state.status === 'loading' && h('div', { role: 'status', style: muted }, 'Загружаю данные панели…'),
        activeTab !== 'coordination' && !showRules && state.status === 'error' && h('div', { role: 'alert', style: { opacity: 0.85 } },
          'Файл недоступен: ', state.detail,
          h('div', { style: { marginTop: 6, ...muted, fontFamily: mono, fontSize: 11.5 } }, 'py -3 -B tools/balances.py --out storage/balances.json')),

        (activeTab === 'goals' || activeTab === 'coordination' || report || state.tasksData || state.noBalances || showRules || projectsData) && h('div', {
          id: panelId,
          role: 'tabpanel',
          'aria-label': detailTitle ? `${activeTabLabel} · ${detailTitle}` : activeTabLabel,
          'aria-busy': !showRules && state.status === 'refreshing' ? 'true' : undefined,
          key: view.name + (view.id || ''), className: 'ahp-scroll' + (view.name === 'list' ? ' ahp-dashboard' : ''),
          style: { display: 'flex', flexDirection: 'column', gap: 10, flex: 1, minHeight: 0, overflowY: 'auto', marginTop: -2 },
        },
          view.name === 'goals' && h(GoalsView, {
            data:state.goalsData,known:taskKnown,cards:new Map([...tasks,...openTasks,...plans,...pausedPlans,...recentPlans].map(c=>[c.id,c])),
            onOpenCard:openCard,onCopy:copyCommand,
          }),
          view.name === 'coordination' && h(Coordination, {
            tasks: taskSource, tasksLoading: taskReading, openCard, readObservation: props.readObservation, goalMarkers:goalPlanMarkers(state.goalsData),
          }),
          view.name==='rules' && h('details', {
            style: { ...cardStyle, fontSize: 12, flexShrink: 0, order: 5 } },
            h('summary', { style: { cursor: 'pointer' } }, 'Что обновляется вместе с пультом'),
            h('p', null, 'Общее · интерфейс, справка и сборщики данных из пакета кода.'),
            h('p', null, 'Личное · проекты, состав агентов, расписания, инструкции и лимиты. Они остаются в вашей папке.'),
            h('span', { style: small }, 'Состав пакета · config/product-files.json')),
          view.name === 'list' && h(React.Fragment, null,
            !taskKnown&&h('div',{className:'ahp-task-freshness','data-task-warning':'yes',role:'status',style:{flexShrink:0,border:'1px solid #8798ad66',borderRadius:9,background:'#172538',padding:'8px 11px',color:'#d3dce8',fontSize:12,overflowWrap:'anywhere'}},taskNotice),
            h(PulseStrip, { taskKnown,
              workingTasks: workingTasks.length,
              ownerWaiting,
              ownerWaitingHint,
              budget: economy && economy.control ? economy.control.budget : null,
              codex: economy && economy.control ? economy.control.codex : null,
              vpn: report && report.vpn,
              onWork: () => jump('work'), onOwner: () => jump('owner'),
              onBudget: () => jump('budget'), onQuota: () => jump('quota'),
            }),
            h(Attention, { info: signals, cards, scope, onOpen: openCard, onCopy: copyCommand, onMoney: () => jump('budget') }),
            h('div', { className: 'ahp-search' },
              h('input', { type: 'search', value: query, placeholder: 'Поиск по задачам и планам',
                'aria-label': 'Поиск по номеру, названию, проекту или статусу',
                onChange: event => setQuery(event.target.value),
                onKeyDown: event => { if (event.key === 'Escape') setQuery('') } }),
              searching && h('button', { type: 'button', className: 'ahp-btn', onClick: () => { setQuery(''); setProjectScope('') } }, 'Сбросить')),
            scopeOptions.length > 1 && h('select', { value: scope, 'aria-label': 'Проект задач и планов',
              style: { ...cardStyle, font: 'inherit', fontSize: 12, color: 'inherit', padding: 6, maxWidth: '100%' },
              onChange: e => setProjectScope(e.target.value) },
              h('option', { value: '' }, 'Все проекты'), scopeOptions.map(name => h('option', { key: name, value: name }, name))),
            searching && h('div', { role: 'status', style: small },
              'В снимке · задач ' + taskRowsToShow.length + ' · планов ' + planRowsToShow.length),
            !state.tasksData && !report?.tasks && h('div', { role: 'status' }, 'Снимок задач и планов недоступен.'),
            // Один блок «Задачи» с переключателями сверху (T-9000): вместо
            // отдельных карточек «Нужно от вас», «В работе» и «Последние
            // задачи» — вкладки, а строки выбранной вкладки видны целиком.
            h(PanelSection, {
              id: panelId + '-tasks', title: 'Задачи',
              dot: '#3b82c4',
              ariaLabel: 'Задачи: ждут меня, в работе, все',
              right: h('button', {
                type: 'button',
                className: 'ahp-link',
                onClick: () => openWorkspaceFolder(
                  'tasks',
                  tasks.length ? tasks[0].path : 'storage/tasks.json',
                  tasks.length ? '' : 'tasks',
                ),
                title: 'Открыть папку tasks в проводнике',
                'aria-label': 'Открыть папку tasks',
                style: { ...muted, fontSize: 10.5 },
              }, folderBusy === 'tasks' ? '…' : 'папка'),
            },
              !searching && h(SwitchTabs, {
                tabs: taskTabs,taskKnown,
                value: taskTabValue,
                onChange: key => { setRunningOnly(false); setTaskTab(key) },
                ariaLabel: 'Что показать в задачах',
                controls: `${uidRef.current}-task-list`,
              }),
              taskKnown && !searching && taskTabValue === 'active' && runningOnly && h('button', {
                className: 'ahp-btn ahp-action', type: 'button', onClick: () => setRunningOnly(false),
              }, 'В работе · ' + workingTasks.length),
              h('div', { style: { ...muted, fontSize: 10.5 } }, tasksSourceLabel),
              folderNote ? h('div', { style: { ...muted, fontSize: 10.5 } }, folderNote) : null,
              searching || !taskKnown ? null : taskTabValue === 'waiting' && ownerTasks.length
                ? h('div', { style: { ...muted, fontSize: 10.5 } },
                    `${ownerKindsHint} — откройте карточку: в ней указано действие, согласование или приёмка.`)
                : taskTabValue === 'recent' && recentTotal > tasks.length
                  ? h('div', { style: { ...muted, fontSize: 10.5 } },
                      `показано ${tasks.length} из ${recentTotal} — остальные в папке tasks`)
                  : null,
              h('div', {
                id: `${uidRef.current}-task-list`,
                role: 'tabpanel',
                'aria-label': 'Список задач',
                className: 'ahp-list',
              },
                taskRowsToShow.length
                  ? taskRowsToShow.map(item => h('div', { key: 'task-' + item.id },
                      h(TaskRow, { item, spendTask: spendTasks[item.id], rates, perPercent, ratesDaily,
                        onOpen: openCard, onStats: openStats, goalTitles:workGoalMarkers.get(item.id), queueReason: item.status === 'QUEUED' ? waitingByTask.get(item.id)?.reason : null }),
                      h(TaskContext, { info: signals.details.get(item.id) })))
                  : h('div', { style: { ...muted, fontSize: 11.5, padding: '1px 0' } }, searching ? 'Совпадений нет' : !taskKnown?'Нет подтверждённого списка':taskEmptyText)),
              !searching && !runningOnly && taskTabValue === 'active' && openTotal > openTasks.length
                ? h('div', { style: { ...muted, fontSize: 10.5, paddingLeft: 3 } },
                    `ещё ${openTotal - openTasks.length} — в папке tasks`)
                : null),

            // Планы в одном блоке (T-9000): очередь решений, отложенные на
            // паузе и архив последних (T-9000). Строки выбранной вкладки видны
            // целиком — обрезки нет.
            h(PanelSection, {
              id: panelId + '-plans', title: 'Планы',
              dot: OWNER_WAITING_COLOR,
              ariaLabel: 'Планы: ждут меня, в работе, отложенные, все',
              right: h('button', {
                type: 'button',
                className: 'ahp-link',
                onClick: () => openWorkspaceFolder(
                  'plans',
                  (plans[0] || pausedPlans[0] || {}).path || 'plans/INDEX.md',
                ),
                title: 'Открыть папку plans в проводнике',
                'aria-label': 'Открыть папку plans',
                style: { ...muted, fontSize: 10.5 },
              }, folderBusy === 'plans' ? '…' : 'папка'),
            },
              !searching && h(SwitchTabs, {
                tabs: planTabs,taskKnown,
                value: planTabValue,
                onChange: setPlanTab,
                ariaLabel: 'Какие планы показать',
                controls: `${uidRef.current}-plan-list`,
              }),
              !searching && planTabValue === 'recent'
                ? h('div', { style: { ...muted, fontSize: 10.5 } },
                    `всего ${recentPlansTotal} ${pluralWord(recentPlansTotal, 'план', 'плана', 'планов')} · свежие сверху`)
                : null,
              h('div', {
                id: `${uidRef.current}-plan-list`,
                role: 'tabpanel',
                'aria-label': 'Список планов',
                className: 'ahp-list',
              },
                planRowsToShow.length
                  ? planRowsToShow.map(item => h(PlanRow, {
                      key: 'plan-' + item.id, item, onOpen: openCard, goalTitles:workGoalMarkers.get(item.id), workflow:planWorkflowState(item,planCardsById),
                    }))
                  : h('div', { style: { ...muted, fontSize: 11.5, padding: '1px 0' } },
                      searching ? 'Совпадений нет' : !taskKnown?'Нет подтверждённого списка':planTabValue === 'waiting' ? 'Планов, ждущих вашего решения, нет'
                        : planTabValue === 'event' ? 'Нет планов в ожидании'
                        : planTabValue === 'paused' ? 'Отложенных планов нет'
                        : planTabValue === 'recent' ? 'Планов пока нет'
                        : 'Открытых планов нет')),
              !searching && planRowsTotal > planRowsToShow.length
                ? h('div', { style: { ...muted, fontSize: 10.5, paddingLeft: 3 } },
                    `ещё ${planRowsTotal - planRowsToShow.length} — в папке plans`)
                : null),

            h('section', { className: 'ahp-agent-hub', ref: agentHubRef, 'aria-label': 'Агенты и автоматизации' },
              h(RoleStrip,{tasks:taskSource,openCard,renderTeam:model=>{
                const roleGroups=groupedAgentActivity(model)
                const active=[...roleGroups.values()].filter(g=>g.active.some(x=>x.state==='active'&&!x.stale&&!x.r.dotSourceLost))
                const other=[...roleGroups.values()].filter(g=>!active.includes(g)&&g.active.length)
                const teamCount=Array.isArray(agentsData?.agents)?agentsData.agents.length:null
                return h(React.Fragment,null,
                  h('div',{className:'ahp-agent-head'},h('div',{className:'ahp-team-summary',role:'status'},h('strong',null,'Агенты'),
                    h('span',{className:taskKnown||active.length?'ahp-team-count':undefined},taskKnown?active.length+' работают':active.length?active.length+' независимых сигналов':'Нет подтверждённой связи с карточками'),other.length>0&&h('span',null,taskKnown?other.length+' с другими/сохранёнными сигналами':other.length+' с непроверенными карточками'),
                    agentSection!=='agents'&&active.length>0&&h('span',{className:'ahp-team-names'},active.map(g=>g.name).join(' · ')),model.statusText&&h('span',null,model.statusText)),
                    h('div',{className:'ahp-agent-controls',role:'group','aria-label':'Подробнее по агентам'},
                      [['agents','Команда',teamCount],['auto','Автоматизации',Array.isArray(agentsData?.autotasks)?agentsData.autotasks.length:null],['issues','Проверить',Array.isArray(agentsData?.autotasks)?agentsData.autotasks.filter(item=>['attention','stale','unknown'].includes(item.status)).length:null]]
                        .filter(([key,,count])=>key!=='issues'||count>0||agentSection==='issues').map(([key,label,count])=>h('button',{key,type:'button',className:'ahp-btn ahp-agent-toggle','data-agent-section':key,'aria-expanded':agentSection===key,'aria-controls':panelId+'-agent-details','data-agent-warning':key==='issues'&&count>0?'yes':undefined,onClick:()=>setAgentSection(old=>old===key?null:key)},label,count===null?null:h('span',{className:'ahp-agent-count'},count))))),
                  h('div',{id:panelId+'-agent-details',className:'ahp-agent-details',hidden:!agentSection},agentSection&&(agentsData?h(AgentsView,{key:agentSection,data:agentsData,embedded:true,initialSection:agentSection,roleGroups,openCard,onOpenAgent:id=>setView({name:'agent',id}),onCopy:copyCommand,onOpenFile:openFile}):h(React.Fragment,null,h('div',{className:'ahp-agent-empty'},'Снимок команды недоступен. Обновите панель.'),agentSection==='agents'&&[...roleGroups.values()].map(g=>h(AgentActivity,{key:g.id,group:g,openCard,showName:true}))))))
              }})),
            h('details', { className: 'ahp-system', ref: systemDetails },
              h('summary', null, 'Бюджет, лимиты и справка'),
              h('div', { className: 'ahp-system-grid' },
                state.noBalances && h('div', { role: 'status', style: small }, 'Балансы недоступны. Проверьте сборщик balances.'),
                h(VpnStrip, { vpn: report && report.vpn }),
                updates.length > 0 && h('button', { type: 'button', className: 'ahp-btn ahp-action',
                  style: { textAlign: 'left', fontSize: 12, flexShrink: 0 },
                  onClick: () => setView({ name: 'capabilities', recent: true }) },
                  'Что нового за 14 дней · ' + updates.length + '  →  ' + updates[0].label),
                h(MoneyBlock, { id: panelId + '-budget', report, economy }),
                h(CodexBlock, { id: panelId + '-quota', report, economy }),
                h(ModelsBlock, { economy }),
              )),
          ),

          view.name === 'task' && !taskKnown&&h('div',{role:'status',className:'ahp-task-freshness','data-task-warning':'yes',style:{fontSize:12,color:'#d3dce8'}},taskNotice),
          view.name === 'task' && h(TaskDetail, {
            taskId: view.id,
            spend,
            rates,
            ratesDaily,
            perPercent,
            card: cardFor(view.id),
            receipt: state.attention?.receipts?.[view.id],
            attention: signals.details.get(view.id),
            queued: waitingByTask.get(view.id),
            queueUpdatedAt: queue?.updated_at,
            lastRun: queue?.last?.task === view.id ? queue.last : null,
            onOpenCard: openCard,
            onCopy: copyCommand,
          }),

          ['projects','project'].includes(view.name)&&state.projectsReadStatus==='unavailable'&&h('p',{role:'status',style:{color:'#f5bd59',margin:0}},'Снимок проектов не обновился. Показаны последние доступные данные, актуальные значения неизвестны.'),
          view.name === 'projects' && h(ProjectsView, {
            data: projectsData, openTasks, countsKnown:projectCountsKnown,
            period,
            onPeriod: setPeriod,
            rates,
            ratesDaily,
            perPercent,
            onOpenProject: openProject,
          }),

          view.name === 'project' && (projectCurrent
            ? h(ProjectView, {
                project: projectCurrent,
                tasks, openTasks, countsKnown:projectCountsKnown, planCardsById, livePlans:[...recentPlans,...pausedPlans,...plans],
                spend,
                rates,
                ratesDaily,
                perPercent,
                period,
                onPeriod: setPeriod,
                onOpenCard: openCard,
                onOpenFile: openFile,
                onCapabilities: () => setView({ name: 'capabilities', project: projectCurrent.id }),
                onStats: openProjectTask,
                onCopy: copyCommand,
              })
            : h('div', { style: { ...cardStyle, display: 'grid', gap: 4 } },
                h('div', { style: { fontSize: 12 } }, 'Проект не найден в storage/projects.json'),
                h('div', { style: { ...muted, fontSize: 11 } },
                  'Возможно, файл ещё не собран или проект переименован.'),
                h('code', { style: { fontFamily: mono, fontSize: 11 } },
                  'py -3 -B tools/projects.py --out storage/projects.json'))),

          showRules && h(RulesView, { remote: props.remote || props.ctx?.remote, sessionId, onOpenFile: openFile }),

          view.name === 'analytics' && h(Analytics, {
            spend,
            report,
            economy,
            rates,
            ratesDaily,
            perPercent,
            period,
            onPeriod: setPeriod,
            onTask: (id) => setView({ name: 'task', id, from: 'analytics' }),
          }),

          view.name === 'capabilities' && h(Capabilities, {
            data: agentsData, projects: projectsData?.projects || [], initialProject: view.project,
            initialRecent: view.recent, onCopy: copyCommand, onOpenFile: openFile,
          }),
          view.name === 'agent' && (agentCurrent
            ? h(AgentDetail, {
                agent: agentCurrent,
                autotasks: (agentsData && agentsData.autotasks) || [],
                onOpenTask: (id) => setView({ name: 'task', id, from: 'agents', agentId: view.id }),
                onCopy: copyCommand,
                onOpenFile: openFile,
              })
            : h('div', { style: { ...cardStyle, fontSize: 12 } }, 'Агент не найден в storage/agents.json')),
        ),

        !showRules && h('footer', { className: 'ahp-data-footer' },
          h('div', { className: 'ahp-data-timing' },
            selectedSources.includes('balances') && produced ? `собрано ${produced}${ageText ? ` (${ageText})` : ''}` : '',
            selectedSources.includes('spend') && spending ? `· расходы ${spending}` : '',
            refreshed ? `· обновлено ${refreshed} · ${selectedSources.includes('tasks')?'задачи 4 с, ':''}данные вкладки 15 с` : '',
            h('button', {
              type: 'button',
              className: 'ahp-link',
              onClick: loadAll,
              title: 'Обновить данные текущей вкладки; балансы собираются каждые 2 минуты',
              'aria-label': 'Обновить панель',
              style: { fontSize: 11 },
            }, state.status === 'refreshing' ? 'обновляю…' : 'обновить'),
            copied ? h('span', { role: 'status', style: { overflowWrap: 'anywhere', userSelect: 'text' } }, copied) : null),
        )
      ))
         }


     export {BalancesPanel,PlanRow};
