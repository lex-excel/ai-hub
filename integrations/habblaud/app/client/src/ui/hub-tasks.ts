import { copyText, h } from './dom';
import { boardPulse, type PulseFilter } from './hub-pulse';

interface Task {
  id: string;
  title?: string;
  project?: string;
  stage: string;
  effectiveStage?: string;
  status: string;
  assignee: string;
  history: { at: string; label: string }[];
  sourceAt: number;
}

const groups = [
  { label: 'Ждут меня', stages: ['WAITING_APPROVAL','REVIEW'], tone: 'action' },
  { label: 'Ошибки', stages: ['FAILED'], tone: 'error' },
  { label: 'В работе', stages: ['RUNNING'], tone: 'active' },
  { label: 'В ожидании', stages: ['WAITING_EVENT','PLANNING','QUEUED','BLOCKED'], tone: 'waiting' },
  { label: 'Отложенные', stages: ['DEFERRED'], tone: 'muted' },
  { label: 'Архив', stages: ['COMPLETED', 'CANCELLED'], tone: 'muted' },
  { label: 'Неизвестный статус', stages: ['UNKNOWN'], tone: 'neutral' },
] as const;

export function taskBoardStatus(task: Pick<Task,'stage'|'effectiveStage'|'status'>): string {
  return (task.effectiveStage??task.stage)==='DEFERRED'?task.status.replace(/^Отложенные(?=\s*·|$)/,'Отложена'):task.status;
}
interface Plan { id: string; stage: string; status?: string; sourceAt: number }

/** Сервер ответил не тем, что ждёт клиент: сборки клиента и сервера разошлись (см. доску задач). */
class BoardShapeError extends Error {}

export function showHubTasks(taskId?: string, view: 'tasks' | 'plans' = 'tasks'): void {
  const isPlans = view === 'plans';
  const opener = document.activeElement;
  const existing = document.querySelector<HTMLDialogElement>('.hub-tasks[open]');
  if (existing) { existing.focus(); return; }
  const formatSource = (value: number) => Number.isFinite(value)
    ? 'Карточка обновлена ' + new Date(value).toLocaleString('ru-RU')
    : '';
  const search = h('input', { type: 'search', attrs: {
    'aria-label': isPlans ? 'Поиск планов' : 'Поиск задач',
    placeholder: isPlans ? 'Номер плана' : 'Номер, название или проект',
  } });
  search.value = taskId ?? '';
  const status = h('p', { role: 'status' });
  const list = h('div', {});
  const pulse = h('section', { class: 'hub-pulse', attrs: { 'aria-label': 'Пульс AI-Hub' } });
  const dialog = h('dialog', { class: 'hub-tasks', attrs: { 'aria-labelledby': 'hub-tasks-title' } },
    h('header', {},
      h('h2', { text: isPlans ? `Планы AI-Hub` : `Задачи AI-Hub`, attrs: { id: 'hub-tasks-title' } }),
      h('button', { class: 'ui-btn', type: 'button', text: 'Закрыть', on: { click: () => dialog.close() } }),
    ),
    h('div', { class: 'hub-tasks__tools' }, search,
      h('button', { class: 'ui-btn', type: 'button', text: 'Обновить', on: { click: () => void load() } }),
    ),
    status, isPlans ? null : pulse, list,
  );
  const controller = new AbortController();
  let tasks: Task[] = [];
  let plans: Plan[] = [];
  let fingerprint: string | undefined;
  let loading = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let filter: PulseFilter = 'all';
  let checkedAt = '';
  const expanded = new Map<string, boolean>();
  const expandedGroups = new Map<string, boolean>();
  const filters = h('div', { class: 'hub-pulse__filters', role: 'group', attrs: { 'aria-label': 'Фильтр задач' } });
  const recent = h('div', { class: 'hub-pulse__recent' });
  const buttons = new Map<PulseFilter, HTMLButtonElement>();
  const tabs: [PulseFilter, string][] = [['all', 'Все'], ['decision', 'Ждут меня'],
    ['issues', 'Проблемы'], ['active', 'В работе'], ['wait','В ожидании'], ['deferred', 'Отложенные']];
  for (const [key, label] of tabs) {
    const button = h('button', { class: 'ui-btn', type: 'button', text: label, on: { click: () => {
      filter = key; search.value = ''; render();
    } } });
    filters.append(button);
    buttons.set(key, button);
  }
  const heading = h('div', { class: 'hub-pulse__head' }, h('strong', { text: 'Пульс AI-Hub' }),
    h('small', { text: 'Из карточек · не имитация работы' }));
  pulse.append(heading, filters, recent);
  pulse.hidden = true;

  function renderPulse() {
    const summary = boardPulse(tasks);
    for (const [key, label] of tabs) {
      const button = buttons.get(key)!;
      button.textContent = key === 'all' ? label : label + ' · ' + summary.counts[key];
      button.setAttribute('aria-pressed', String(filter === key));
    }
    if (recent.dataset.ids === summary.recent.map(t => [t.id, t.status, t.sourceAt]).join()) return;
    recent.dataset.ids = summary.recent.map(t => [t.id, t.status, t.sourceAt]).join();
    recent.replaceChildren(h('small', { text: 'Недавно обновлялись' }));
    for (const task of summary.recent) {
      recent.append(h('button', { class: 'ui-btn', type: 'button', text: task.id + ' · ' + taskBoardStatus(task),
        title: task.title, on: { click: () => {
          filter = 'all'; search.value = task.id;
          expanded.set(task.id, true); render();
          const target = list.querySelector('details[data-task="' + task.id + '"] > summary');
          if (target instanceof HTMLElement) { target.focus(); target.scrollIntoView({ block: 'nearest' }); }
        } } }));
    }
    recent.hidden = !summary.recent.length;
  }

  function render() {
    const query = search.value.trim().toLocaleLowerCase('ru');
    const active = document.activeElement;
    const focused = active?.matches('details[data-task] > summary') ? active.parentElement?.getAttribute('data-task') : null;
    list.replaceChildren();
    if (!isPlans) renderPulse();
    if (isPlans) {
      for (const plan of plans) {
        if (!plan.id.toLowerCase().includes(query)) continue;
        list.append(h('p', { text: [plan.id, plan.status??plan.stage, formatSource(plan.sourceAt)].filter(Boolean).join(' · ') }));
      }
      return;
    }
    for (const group of groups) {
      const items = tasks.filter(task => group.stages.some(stage => stage === (task.effectiveStage??task.stage)) &&
        boardPulse.matches(task.effectiveStage??task.stage, filter) &&
        [task.id, task.title, task.project].join(' ').toLocaleLowerCase('ru').includes(query));
      if (!items.length) continue;
      const section = h('details', { class: 'hub-tasks__group', attrs: {
        open: !!query || filter !== 'all' || (expandedGroups.get(group.label) ?? group.tone !== 'muted'), 'data-tone': group.tone,
      } }, h('summary', { text: group.label + ' · ' + items.length }));
      section.querySelector('summary')?.addEventListener('click', () => expandedGroups.set(group.label, !section.open));
      for (const task of items) {
        const caption = [task.project, taskBoardStatus(task), task.assignee, formatSource(task.sourceAt)].filter(Boolean).join(' · ');
        const row = h('details', { class: 'hub-tasks__row', attrs: { open: expanded.get(task.id) ?? task.id === taskId, 'data-task': task.id } },
          h('summary', {}, h('strong', { text: [task.id, task.title].filter(Boolean).join(' · ') }),
            h('span', { text: caption })),
        );
        row.querySelector('summary')?.addEventListener('click', () => expanded.set(task.id, !row.open));
        if (/^T-\d{4,}$/.test(task.id)) {
          // Команда переносима: запускается из корня хаба, где лежит tools/hub.py.
          const command = "py -3 -B tools/hub.py task context " + task.id;
          const feedback = h('span', { role: 'status' });
          const manual = h('input', { attrs: { hidden: true, readonly: true, 'aria-label': 'Команда открытия задачи' } });
          manual.value = command;
          const copy = h('button', { class: 'ui-btn', type: 'button', text: 'Скопировать вход для ИИ',
            on: { click: async () => {
              const copied = await copyText(command);
              manual.hidden = copied;
              feedback.textContent = copied ? 'Команда скопирована.' : 'Скопируйте выделенную команду.';
              if (!copied) {
                manual.focus();
                manual.select();
              }
            } },
          });
          row.append(h('div', { class: 'hub-tasks__tools' }, copy, feedback, manual));
        }
        if (task.history.length) {
          const history = h('ol', { attrs: { 'aria-label': 'История задачи' } });
          for (const event of task.history) {
            history.append(h('li', {}, h('time', { text: event.at }), ' ', event.label));
          }
          row.append(history);
        } else row.append(h('p', { text: 'Событий по задаче пока нет.' }));
        section.append(row);
      }
      list.append(section);
    }
    if (focused && /^T-\d{4,}$/.test(focused)) list.querySelector<HTMLElement>('details[data-task="' + focused + '"] > summary')?.focus({ preventScroll: true });
    showEmpty();
  }

  function showEmpty() {
    const empty = list.childElementCount ? '' : isPlans ? 'Планы не найдены. ' : 'Нет задач по этому фильтру. ';
    const next = empty + (checkedAt ? 'Проверено в ' + checkedAt : '');
    if (status.textContent !== next) status.textContent = next;
  }

  function schedule(): void {
    clearTimeout(timer);
    if (!controller.signal.aborted) timer = setTimeout(() => {
      if (!document.hidden) void load(); else schedule();
    }, 10_000);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) void load(); }, { signal: controller.signal });
  async function load() {
    if (loading || controller.signal.aborted) return;
    loading = true;
    clearTimeout(timer);
    try {
      const response = await fetch('./api/ai-hub/tasks?view=' + view, { cache: 'no-store',
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]) });
      if (!response.ok) throw new Error(String(response.status));
      const board = await response.json() as { plans?: Plan[]; tasks?: Task[] };
      const rows = isPlans ? board.plans : board.tasks;
      // Сервер старой сборки не знает параметр view и отвечает только задачами: это рассинхрон
      // сборки клиента и сервера, а не потеря связи с хабом. Такую ошибку надо показать отдельно.
      if (!Array.isArray(rows)) throw new BoardShapeError();
      if (!isPlans && (rows as Task[]).some(task => !task || !/^T-\d{4,}$/.test(task.id) || !Array.isArray(task.history)))
        throw new BoardShapeError();
      if (controller.signal.aborted) return;
      checkedAt = new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
      pulse.hidden = isPlans;
      const next = JSON.stringify(rows);
      if (next !== fingerprint) {
        fingerprint = next;
        plans = board.plans ?? [];
        tasks = board.tasks ?? [];
        render();
      }
      showEmpty();
    } catch (error) {
      if (controller.signal.aborted) return;
      fingerprint = undefined;
      checkedAt = '';
      pulse.hidden = true;
      list.replaceChildren();
      status.textContent = error instanceof BoardShapeError
        ? 'Сборка офиса и сервера разошлась: сервер отвечает по старой версии. Запросы повторяются — список обновится сам.'
        : `Нет связи с AI-Hub. Повторяем подключение…`;
    } finally {
      loading = false;
      schedule();
    }
  }

  search.addEventListener('input', () => {
    if (fingerprint === undefined) return;
    filter = 'all';
    render();
  });
  dialog.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    dialog.close();
  });
  dialog.addEventListener('close', () => { clearTimeout(timer); controller.abort(); dialog.remove(); if (opener instanceof HTMLElement && opener.isConnected) opener.focus(); }, { once: true });
  document.body.append(dialog);
  dialog.showModal();
  void load();
}
