import { copyText, h } from './dom';
import { BRAND } from './brand';

interface Task {
  id: string;
  title?: string;
  project?: string;
  stage: string;
  status: string;
  assignee: string;
  history: { at: string; label: string }[];
  sourceAt: number;
}

const groups = [
  { label: 'Нужно решение', stages: ['WAITING_APPROVAL', 'FAILED'], tone: 'action' },
  { label: 'Ошибки и блокировки', stages: ['BLOCKED'], tone: 'action' },
  { label: 'В работе и на проверке', stages: ['RUNNING', 'REVIEW'], tone: 'active' },
  { label: 'План и очередь', stages: ['PLANNING', 'QUEUED'], tone: 'neutral' },
  { label: 'Отложены', stages: ['DEFERRED'], tone: 'muted' },
  { label: 'Архив', stages: ['COMPLETED', 'CANCELLED'], tone: 'muted' },
] as const;

interface Plan { id: string; stage: string; sourceAt: number }

/** Сервер ответил не тем, что ждёт клиент: сборки клиента и сервера разошлись (см. доску задач). */
class BoardShapeError extends Error {}

export function showHubTasks(taskId?: string, view: 'tasks' | 'plans' = 'tasks'): void {
  const isPlans = view === 'plans';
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
  const dialog = h('dialog', { class: 'hub-tasks', attrs: { 'aria-labelledby': 'hub-tasks-title' } },
    h('header', {},
      h('h2', { text: isPlans ? `Планы ${BRAND}` : `Задачи ${BRAND}`, attrs: { id: 'hub-tasks-title' } }),
      h('button', { class: 'ui-btn', type: 'button', text: 'Закрыть', on: { click: () => dialog.close() } }),
    ),
    h('div', { class: 'hub-tasks__tools' }, search,
      h('button', { class: 'ui-btn', type: 'button', text: 'Обновить', on: { click: () => void load() } }),
    ),
    status, list,
  );
  const controller = new AbortController();
  let tasks: Task[] = [];
  let plans: Plan[] = [];
  let fingerprint: string | undefined;
  let loading = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function render() {
    const query = search.value.trim().toLocaleLowerCase('ru');
    list.replaceChildren();
    if (isPlans) {
      for (const plan of plans) {
        if (!plan.id.toLowerCase().includes(query)) continue;
        list.append(h('p', { text: [plan.id, plan.stage, formatSource(plan.sourceAt)].filter(Boolean).join(' · ') }));
      }
      return;
    }
    for (const group of groups) {
      const items = tasks.filter(task => group.stages.some(stage => stage === task.stage) &&
        [task.id, task.title, task.project].join(' ').toLocaleLowerCase('ru').includes(query));
      if (!items.length) continue;
      const section = h('details', { class: 'hub-tasks__group', attrs: {
        open: !!query || group.tone !== 'muted', 'data-tone': group.tone,
      } }, h('summary', { text: group.label + ' · ' + items.length }));
      for (const task of items) {
        const caption = [task.project, task.status, task.assignee, formatSource(task.sourceAt)].filter(Boolean).join(' · ');
        const row = h('details', { class: 'hub-tasks__row', attrs: { open: task.id === taskId } },
          h('summary', {}, h('strong', { text: [task.id, task.title].filter(Boolean).join(' · ') }),
            h('span', { text: caption })),
        );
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
  }

  function showEmpty() {
    status.textContent = list.childElementCount ? '' : isPlans ? 'Планы не найдены.' : 'Задачи не найдены.';
  }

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
      if (controller.signal.aborted) return;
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
      list.replaceChildren();
      status.textContent = error instanceof BoardShapeError
        ? 'Сборка офиса и сервера разошлась: сервер отвечает по старой версии. Запросы повторяются — список обновится сам.'
        : `Нет связи с ${BRAND}. Повторяем подключение…`;
    } finally {
      loading = false;
      if (!controller.signal.aborted) timer = setTimeout(() => void load(), 5000);
    }
  }

  search.addEventListener('input', () => {
    if (fingerprint === undefined) return;
    render();
    showEmpty();
  });
  dialog.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    dialog.close();
  });
  dialog.addEventListener('close', () => { clearTimeout(timer); controller.abort(); dialog.remove(); }, { once: true });
  document.body.append(dialog);
  dialog.showModal();
  void load();
}
