import { h } from './dom';

interface WorkPage {
  tasks: {
    task: string;
    startedAt?: number;
    finishedAt?: number;
    status?: 'start' | 'done' | 'error';
    summary?: string;
    chatUrl?: string;
    messages: { role: 'user' | 'assistant'; text: string }[];
  }[];
  nextOffset: number | null;
}

const status = { start: 'В работе', done: 'Завершена', error: 'Ошибка' };
const date = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Europe/Moscow' });

export function showWorkHistory(id: string, replaying = false): void {
  const title = h('h2', { text: 'История работы' });
  const items = h('div', {});
  const state = h('p', { attrs: { role: 'status' } });
  const more = h('button', { type: 'button', class: 'ui-btn', text: 'Показать ещё', hidden: true });
  const close = h('button', { type: 'button', class: 'ui-btn', text: 'Закрыть' });
  const dialog = h('dialog', { attrs: { 'aria-label': 'История работы' } }, title, items, state, more, close);
  dialog.style.cssText = 'width:min(42rem,90vw);max-height:85vh;overflow:auto;padding:1.25rem;color:#f3f4fb;background:#181d29;border:1px solid #58647d;border-radius:12px';
  const controller = new AbortController();
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { controller.abort(); dialog.remove(); }, { once: true });
  let offset = 0;
  async function load(): Promise<void> {
    more.hidden = true;
    state.textContent = 'Загрузка…';
    try {
      const response = await fetch(`./api/agents/${encodeURIComponent(id)}?workHistory=${offset}`, {
        cache: 'no-store', signal: controller.signal,
      });
      if (response.status === 404) {
        state.textContent = 'История этого персонажа больше недоступна.';
        return;
      }
      if (!response.ok) throw new Error(String(response.status));
      const page: WorkPage = await response.json();
      for (const task of page.tasks) {
        const timestamp = task.startedAt ?? task.finishedAt;
        const label = [timestamp === undefined ? '' : date.format(timestamp), task.status ? status[task.status] : task.summary, task.task]
          .filter(Boolean).join(' · ');
        const content = h('details', {}, h('summary', { text: label }));
        content.style.cssText = 'padding:.55rem 0;border-bottom:1px solid #384158;overflow-wrap:anywhere';
        if (task.startedAt !== undefined && task.finishedAt !== undefined) {
          content.append(h('p', { text: 'Завершение · ' + date.format(task.finishedAt) }));
        }
        if (task.status && task.summary) content.append(h('p', { text: task.summary }));
        for (const message of task.messages) {
          const text = h('p', { text: message.text });
          text.style.whiteSpace = 'pre-wrap';
          content.append(h('strong', { text: message.role === 'user' ? 'Вы' : 'Ответ в чате' }), text);
        }
        if (task.chatUrl) content.append(h('a', { text: 'Открыть исходный чат', attrs: { href: task.chatUrl } }));
        items.append(content);
      }
      state.textContent = items.childElementCount ? '' : 'Записей пока нет.';
      if (page.nextOffset !== null) {
        offset = page.nextOffset;
        more.textContent = 'Показать ещё';
        more.hidden = false;
      }
    } catch {
      if (controller.signal.aborted) return;
      state.textContent = 'Не удалось загрузить историю.';
      more.textContent = 'Повторить';
      more.hidden = false;
    }
  }
  more.addEventListener('click', () => { void load(); });
  document.body.append(dialog);
  dialog.showModal();
  if (replaying) state.textContent = 'История сессии недоступна при просмотре записи офиса.';
  else void load();
}

