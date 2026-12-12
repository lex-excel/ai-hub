import { h } from './dom';

interface JournalEntry {
  at: string;
  label: string;
  task?: string;
  title?: string;
}

interface JournalPage {
  generatedAt: string;
  stale: boolean;
  agent: { id: string; name: string; history: JournalEntry[] };
}

const date = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Europe/Moscow' });
const ROLE_PATH = /^ai-hub-role-([a-z0-9-]+)$/i;

function moment(value: string): string {
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? date.format(parsed) : value;
}

/**
 * Журнал AI-Hub для роли хаба: действия из журнала, как в разделе «Агенты» панели
 * (storage/agents.json, tools/agents.py). Это единственная история роли в офисе:
 * прежняя история переходов работы больше не показывается.
 */
export function showRoleHistory(id: string, replaying = false): void {
  const role = ROLE_PATH.exec(id)?.[1];
  const title = h('h2', { text: 'Журнал AI-Hub' });
  const subtitle = h('p', { role: 'status', style: 'margin:0 0 .5rem;color:#aab3c7' });
  const items = h('div', {});
  const close = h('button', { type: 'button', class: 'ui-btn', text: 'Закрыть' });
  const dialog = h('dialog', { attrs: { 'aria-label': 'Журнал AI-Hub' } }, title, subtitle, items, close);
  dialog.style.cssText = 'width:min(42rem,90vw);max-height:85vh;overflow:auto;padding:1.25rem;color:#f3f4fb;background:#181d29;border:1px solid #58647d;border-radius:12px';
  const controller = new AbortController();
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { controller.abort(); dialog.remove(); }, { once: true });

  async function load(): Promise<void> {
    subtitle.textContent = 'Загрузка…';
    try {
      const response = await fetch(`./api/ai-hub/agents/${encodeURIComponent(role!)}`, {
        cache: 'no-store', signal: controller.signal,
      });
      if (response.status === 404) {
        subtitle.textContent = 'Журнал этой роли недоступен: нет данных в storage/agents.json.';
        return;
      }
      if (!response.ok) throw new Error(String(response.status));
      const page = await response.json() as JournalPage;
      for (const entry of page.agent.history) {
        const label = [moment(entry.at), entry.label, entry.task, entry.title].filter(Boolean).join(' · ');
        const row = h('div', {}, h('strong', { text: label }));
        row.style.cssText = 'padding:.55rem 0;border-bottom:1px solid #384158;overflow-wrap:anywhere';
        row.style.fontSize = '.92rem';
        items.append(row);
      }
      subtitle.textContent = items.childElementCount
        ? `Действия роли за 30 дней${page.stale ? ' · данные панели устарели' : ''}`
        : 'Записей пока нет.';
    } catch {
      if (controller.signal.aborted) return;
      subtitle.textContent = 'Не удалось загрузить журнал.';
    }
  }

  document.body.append(dialog);
  dialog.showModal();
  if (!role) subtitle.textContent = 'Журнал AI-Hub доступен только для ролей хаба.';
  else if (replaying) subtitle.textContent = 'Журнал недоступен при просмотре записи офиса.';
  else void load();
}
