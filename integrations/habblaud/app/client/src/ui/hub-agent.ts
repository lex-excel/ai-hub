// Данные роли AI-Hub в карточке агента офиса: роль, миссия, что делает и чего не
// делает, навыки, знания, задачи в зоне и автодействия. Источник — storage/agents.json,
// который собирает tools/agents.py для раздела «Агенты» панели Harness (единый
// контракт). Клиент только показывает готовые данные и ничего не разбирает сам.
import { h, setHidden, setText } from './dom';
import { showHubTasks } from './hub-tasks';

interface HubSkill {
  name: string;
  title: string;
  description: string;
  level: string;
  cost: string;
  path: string;
}

interface HubKnowledge {
  name: string;
  title: string;
  type: string;
  updated: string;
  description: string;
  path: string;
}

interface HubTask {
  id: string;
  status: string;
  project?: string;
  title?: string;
}

interface HubHistoryItem {
  at: string;
  label: string;
  task?: string;
  title?: string;
  detail?: string;
}

interface HubAutoTask {
  id: string;
  name: string;
  what: string;
  whenText: string;
  status: string;
  statusLabel: string;
  lastRun: string;
  lastText: string;
  nextRun: string;
  check: string;
  source: string;
}

interface HubAgentPage {
  generatedAt: string;
  stale: boolean;
  agent: {
    id: string;
    name: string;
    role: string;
    title: string;
    roomLabel: string;
    mission: string;
    does: string[];
    doesNot: string[];
    profile: string;
    skills: HubSkill[];
    knowledge: HubKnowledge[];
    tasks: { open: HubTask[]; recent: HubTask[]; total: number };
    history: HubHistoryItem[];
  };
  autotasks: HubAutoTask[];
}

const TASK_STATUS: Record<string, string> = {
  RUNNING: 'В работе', REVIEW: 'На проверке', WAITING_APPROVAL: 'Ждёт согласования',
  BLOCKED: 'Заблокирована', DEFERRED: 'Отложена', QUEUED: 'В очереди', PLANNING: 'Планирование',
  COMPLETED: 'Завершена', FAILED: 'Ошибка', CANCELLED: 'Отменена',
};

const AUTO_TONE: Record<string, string> = {
  ok: '#2e9e6b', attention: '#c08a1e', stale: '#c08a1e', unknown: '#8b98b3',
};

const ROLE_PATH = /^ai-hub-role-([a-z0-9-]+)$/i;
const day = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', timeZone: 'Europe/Moscow' });
const moment = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Moscow',
});

/** Дата из storage/agents.json: локальное «2026-12-06T17:59:00» или ISO с зоной. */
function when(value: string): string {
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? moment.format(parsed) : value;
}

function whenDay(value: string): string {
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? day.format(parsed) : value;
}

const MUTED = 'color:var(--ui-muted)';
const LINE = 'display:flex;gap:6px;align-items:baseline;min-width:0';

function section(title: string, extra = ''): { el: HTMLElement; extra: HTMLElement } {
  const extraEl = h('span', { class: 'ui-sec__extra', text: extra });
  const el = h(
    'section',
    { class: 'ui-sec' },
    h('div', { class: 'ui-sec__head' }, h('h3', { class: 'ui-sec__title', text: title }), extraEl),
  );
  return { el, extra: extraEl };
}

function dot(color: string): HTMLElement {
  return h('span', {
    attrs: { 'aria-hidden': 'true' },
    style: `width:6px;height:6px;border-radius:3px;flex:none;margin-top:5px;background:${color}`,
  });
}

function textItem(label: string, color: string): HTMLElement {
  return h('li', { style: `${LINE};margin:0 0 3px` }, dot(color), h('span', { style: 'font-size:11.5px', text: label }));
}

function list(items: string[], color: string): HTMLElement {
  return h('ul', { style: 'list-style:none;margin:0;padding:0' }, ...items.map((item) => textItem(item, color)));
}

function emptyLine(label: string): HTMLElement {
  return h('p', { style: `margin:0;font-size:11px;${MUTED}`, text: label });
}

export class HubAgentPanel {
  readonly el: HTMLElement;
  private role = '';
  private request = 0;
  private page: HubAgentPage | null = null;
  private state: 'idle' | 'loading' | 'ready' | 'missing' = 'idle';
  private rendered = '';
  private body: HTMLElement;
  private note: HTMLElement;
  private retry: HTMLButtonElement;

  constructor() {
    this.body = h('div', {});
    this.note = h('p', { style: `margin:0 0 6px;font-size:10.5px;${MUTED}`, attrs: { role: 'status' } });
    this.retry = h('button', {
      class: 'ui-btn ui-btn--sm', type: 'button', text: 'Обновить',
      on: { click: () => { if (this.role) void this.load(this.role, true); } },
    });
    this.el = h('div', { hidden: true }, this.note, this.body, h('div', { style: 'margin-top:6px' }, this.retry));
    setHidden(this.el, true);
  }

  /** Вызывается на каждом render карточки: данные подгружаются при смене роли. */
  sync(agentId: string | undefined): void {
    const role = agentId ? ROLE_PATH.exec(agentId)?.[1] : undefined;
    if (!role) {
      this.role = '';
      this.request++;
      this.page = null;
      this.state = 'idle';
      this.rendered = '';
      this.body.replaceChildren();
      setHidden(this.el, true);
      return;
    }
    setHidden(this.el, false);
    if (this.role !== role) {
      this.role = role;
      void this.load(role);
    }
    this.render();
  }

  /** Повторная загрузка без сброса показанных данных: «Обновить». */
  reload(): void {
    if (this.role) void this.load(this.role, true);
  }

  private async load(role: string, keep = false): Promise<void> {
    const req = ++this.request;
    if (!keep) {
      this.page = null;
      this.state = 'loading';
      this.rendered = '';
      this.render();
    }
    try {
      const response = await fetch(`./api/ai-hub/agents/${encodeURIComponent(role)}`, { cache: 'no-store' });
      if (req !== this.request) return;
      if (!response.ok) {
        this.page = null;
        this.state = 'missing';
        this.rendered = '';
        this.render();
        return;
      }
      this.page = await response.json() as HubAgentPage;
      if (req !== this.request) return;
      this.state = 'ready';
      this.render();
    } catch {
      if (req !== this.request) return;
      this.page = null;
      this.state = 'missing';
      this.rendered = '';
      this.render();
    }
  }

  private render(): void {
    if (this.state === 'loading') {
      setText(this.note, 'Загрузка данных роли…');
      setHidden(this.note, false);
      return;
    }
    if (this.state === 'missing' || !this.page) {
      setText(this.note, 'Данные роли недоступны: нет storage/agents.json или офис не видит хаба.');
      setHidden(this.note, false);
      return;
    }
    const page = this.page;
    const key = `${page.generatedAt}|${page.stale}|${page.agent.id}|${page.autotasks.map((a) => a.id + a.status + a.lastRun).join(',')}`;
    if (key !== this.rendered) {
      this.rendered = key;
      this.build(page);
    }
    const staleNote = page.stale
      ? `Данные панели устарели (обновлено ${when(page.generatedAt)}). Обновляет задание «AI-Hub tasks».`
      : `Данные панели на ${when(page.generatedAt)}`;
    setText(this.note, staleNote);
    setHidden(this.note, false);
  }

  private build(page: HubAgentPage): void {
    const agent = page.agent;
    const sections: HTMLElement[] = [];

    const role = section('Роль AI-Hub', [agent.title, agent.roomLabel].filter(Boolean).join(' · '));
    if (agent.mission) role.el.append(h('p', { style: 'margin:0 0 7px;font-size:12px', text: agent.mission }));
    if (agent.does.length) {
      role.el.append(h('p', { style: `margin:0 0 3px;font-size:10.5px;${MUTED}`, text: 'Что делает' }));
      role.el.append(list(agent.does, '#2e9e6b'));
    }
    if (agent.doesNot.length) {
      role.el.append(h('p', { style: `margin:7px 0 3px;font-size:10.5px;${MUTED}`, text: 'Чего не делает' }));
      role.el.append(list(agent.doesNot, '#c0473b'));
    }
    if (!agent.mission && !agent.does.length && !agent.doesNot.length) {
      role.el.append(emptyLine('Описание роли не найдено.'));
    }
    sections.push(role.el);

    const skills = section('Навыки', agent.skills.length ? String(agent.skills.length) : 'нет');
    if (agent.skills.length) {
      const chips = h('div', { style: 'display:flex;flex-wrap:wrap;gap:4px' });
      for (const skill of agent.skills) {
        chips.append(h('span', {
          title: [skill.description, skill.level && `уровень ${skill.level}`, skill.cost && `цена ${skill.cost}`]
            .filter(Boolean).join('\n'),
          style: 'padding:2px 6px;border:1px solid var(--ui-line);border-radius:6px;font-size:11px;max-width:100%;overflow:hidden;text-overflow:ellipsis',
        }, h('strong', { text: skill.name }), skill.level ? h('span', { style: MUTED, text: ` · ${skill.level}` }) : null));
      }
      skills.el.append(chips);
    } else skills.el.append(emptyLine('Навыки не привязаны'));
    sections.push(skills.el);

    const knowledge = section('Знания', agent.knowledge.length ? String(agent.knowledge.length) : 'нет');
    if (agent.knowledge.length) {
      const rows = h('div', { style: 'display:grid;gap:4px' });
      for (const doc of agent.knowledge) {
        rows.append(h('div', { style: 'display:grid;gap:1px;min-width:0' },
          h('div', { style: `${LINE};justify-content:space-between` },
            h('strong', { style: 'font-size:11.5px', text: doc.title || doc.name }),
            h('span', { style: `font-size:9.5px;white-space:nowrap;${MUTED}`, text: [doc.type, doc.updated && whenDay(doc.updated)].filter(Boolean).join(' · ') })),
          doc.description ? h('span', { style: `font-size:10px;${MUTED}`, text: doc.description }) : null));
      }
      knowledge.el.append(rows);
    } else knowledge.el.append(emptyLine('Знания не привязаны'));
    sections.push(knowledge.el);

    const tasks = section('Задачи в зоне', `открытых: ${agent.tasks.total}`);
    if (agent.tasks.open.length) {
      const rows = h('div', { style: 'display:grid;gap:3px' });
      for (const task of agent.tasks.open) {
        rows.append(h('button', {
          class: 'ui-btn', type: 'button',
          title: `${task.id} — открыть доску задач`,
          style: 'display:flex;gap:6px;align-items:baseline;width:100%;text-align:left;padding:2px 3px;background:none;border:0',
          on: { click: () => showHubTasks(task.id) },
        },
          h('span', { style: 'font-family:var(--font-mono,monospace);font-size:10.5px;white-space:nowrap', text: task.id }),
          h('span', { style: `font-size:10px;white-space:nowrap;${MUTED}`, text: TASK_STATUS[task.status] ?? task.status }),
          task.title ? h('span', { style: 'font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap', text: task.title }) : null));
      }
      tasks.el.append(rows);
    } else if (agent.tasks.recent.length) {
      const last = agent.tasks.recent[0]!;
      tasks.el.append(h('button', {
        class: 'ui-btn', type: 'button',
        style: 'display:flex;gap:6px;align-items:baseline;padding:2px 3px;background:none;border:0;font:inherit;color:inherit;text-align:left',
        title: 'Открыть доску задач',
        on: { click: () => showHubTasks(last.id) },
      },
        h('span', { style: `font-size:11px;${MUTED}`, text: 'последняя работа:' }),
        h('span', { style: 'font-family:var(--font-mono,monospace);font-size:10.5px', text: last.id }),
        h('span', { style: `font-size:10px;${MUTED}`, text: TASK_STATUS[last.status] ?? last.status })));
    } else tasks.el.append(emptyLine('Задач в зоне нет'));
    sections.push(tasks.el);

    const history = section('Журнал AI-Hub', agent.history.length ? `${agent.history.length} за 30 дн.` : 'нет');
    if (agent.history.length) {
      const rows = h('ol', { style: 'list-style:none;margin:0;padding:0;display:grid;gap:3px', attrs: { 'aria-label': 'Журнал действий роли' } });
      for (const event of agent.history) {
        rows.append(h('li', { style: 'display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 7px;align-items:baseline;font-size:11px' },
          h('time', { style: `font-family:var(--font-mono,monospace);font-size:9.5px;white-space:nowrap;${MUTED}`, text: whenDay(event.at) }),
          h('div', { style: 'min-width:0' },
            h('span', { style: 'font-weight:600', text: event.label || '—' }),
            event.task ? h('span', { style: MUTED, text: ` · ${event.task}` }) : null,
            event.title ? h('span', { style: MUTED, text: ` · ${event.title}` }) : null)));
      }
      history.el.append(rows);
    } else history.el.append(emptyLine('Событий за 30 дней нет'));
    sections.push(history.el);

    const auto = section('Автодействия', page.autotasks.length ? String(page.autotasks.length) : 'нет');
    if (page.autotasks.length) {
      const rows = h('div', { style: 'display:grid;gap:6px' });
      for (const item of page.autotasks) {
        const tone = AUTO_TONE[item.status] ?? AUTO_TONE.unknown!;
        rows.append(h('div', { style: 'display:grid;gap:2px;padding:4px 0;border-top:1px solid var(--ui-line)' },
          h('div', { style: `${LINE};justify-content:space-between` },
            h('span', { style: 'display:flex;gap:5px;align-items:baseline;min-width:0' },
              dot(tone),
              h('strong', { style: 'font-size:11.5px', text: item.name })),
            h('span', { style: `font-size:10px;white-space:nowrap;color:${tone}`, text: item.statusLabel || item.status })),
          item.what ? h('span', { style: `font-size:10.5px;${MUTED}`, text: item.what }) : null,
          h('span', { style: `font-size:10px;${MUTED}`, text: [
            item.whenText,
            item.lastRun && `последний: ${when(item.lastRun)}${item.lastText ? ` (${item.lastText})` : ''}`,
            item.nextRun && `следующий: ${when(item.nextRun)}`,
          ].filter(Boolean).join(' · ') }),
          item.check ? h('code', { style: 'font-size:9.5px;overflow-wrap:anywhere;color:var(--ui-muted)', text: item.check }) : null));
      }
      auto.el.append(rows);
    } else auto.el.append(emptyLine('К агенту не привязано автоматических действий'));
    sections.push(auto.el);

    this.body.replaceChildren(...sections);
  }
}
