// История расходов по клику на карточку баланса (united): строки по задачам и проектам из локальных
// журналов сессий. Данные берутся у офиса (GET /api/spend), наружу ничего не уходит.
import type { ApiCreditState, ApiProvider, SpendEntry, SpendReport } from '../../../shared/types';
import { h, setText } from './dom';
import { formatInt, formatUSD } from './format';

const PROVIDER_LABEL: Record<ApiProvider, string> = {
  deepseek: 'DeepSeek API',
  openai: 'Codex API',
  zai: 'Zcode API',
};

const PERIODS = [7, 30, 90] as const;

/** Подпись итогов: деньги показываем только для API-биллинга. */
function summaryText(report: SpendReport): string {
  const tokens = formatInt(report.totals.tokensIn + report.totals.tokensOut);
  const groups = report.totals.tasks > 0 ? `${formatInt(report.totals.tasks)} задач` : `${formatInt(report.rows.length)} проектов`;
  const parts = [`${report.days} дн.`, groups, `${tokens} токенов`];
  if (report.billing === 'api' && report.totals.costUSD !== undefined) parts.push(`≈${formatUSD(report.totals.costUSD)}`);
  return parts.join(' · ');
}

function dateText(at: number): string {
  try {
    return new Date(at).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: '2-digit' });
  } catch {
    return '';
  }
}

/** Тот же ключ строки, что и в группировке на сервере (задача → проект → сессия). */
function rowKeyOf(e: SpendEntry): string {
  return e.taskId ? `task:${e.taskId}` : e.project ? `project:${e.project}` : `session:${e.id}`;
}

/** Дата и время опорного остатка: «30.11, 15:30». */
function stampText(at: number): string {
  try {
    return new Date(at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

/**
 * Остаток OpenAI вводит владелец: API-ключу OpenAI остаток не отдаёт (только браузеру), Admin API знает лишь
 * расход. Сохранённый остаток офис хранит в data/api-credit.json и вычитает из него расход.
 */
function createCreditEditor(): { el: HTMLElement; load: () => void } {
  const input = h('input', {
    class: 'api-spend__credit-input',
    type: 'number',
    attrs: { min: '0', step: '0.01', inputmode: 'decimal', placeholder: 'например 18.40', 'aria-label': 'Остаток на счёте, USD' },
  });
  const status = h('span', { class: 'api-spend__credit-status', role: 'status' });
  const save = h('button', { class: 'ui-btn', type: 'button', text: 'Сохранить остаток', on: { click: () => void submit() } });
  const el = h(
    'div',
    { class: 'api-spend__credit' },
    h('div', { class: 'api-spend__credit-row' }, h('label', { class: 'api-spend__credit-label', text: 'Остаток на счёте, USD' }), input, save),
    h('p', {
      class: 'api-spend__credit-hint',
      text: 'OpenAI не отдаёт остаток по API-ключу. Укажите сумму с platform.openai.com → Billing: офис вычтет из неё расход и обновит карточку.',
    }),
    status,
  );

  async function load(): Promise<void> {
    try {
      const res = await fetch('./api/credit', { cache: 'no-store' });
      if (!res.ok) return;
      const data = (await res.json()) as { credit?: ApiCreditState };
      const anchor = data.credit?.openai;
      if (anchor) {
        input.value = anchor.balanceUSD.toFixed(2);
        setText(status, `сохранён ${stampText(anchor.asOf)}`);
      } else setText(status, 'остаток не указан');
    } catch {
      // офис без API остатков — форма просто не подскажет сохранённое значение
    }
  }

  async function submit(): Promise<void> {
    const raw = input.value.trim().replace(',', '.');
    const value = Number(raw);
    if (!raw || !Number.isFinite(value) || value < 0) {
      setText(status, 'Введите число, например 18.40');
      return;
    }
    save.disabled = true;
    try {
      const res = await fetch('./api/credit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider: 'openai', balanceUSD: value }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const data = (await res.json()) as { credit?: ApiCreditState };
      const anchor = data.credit?.openai;
      setText(status, anchor ? `Сохранено: ${formatUSD(anchor.balanceUSD)} на ${stampText(anchor.asOf)}. Карточка обновится.` : 'Сохранено.');
    } catch {
      setText(status, 'Не удалось сохранить. Повторите.');
    } finally {
      save.disabled = false;
    }
  }

  return { el, load };
}

/** Открывает окно истории расходов провайдера. */
export function showApiSpend(provider: ApiProvider): void {
  let days: number = 30;
  const label = PROVIDER_LABEL[provider];
  const summary = h('p', { class: 'api-spend__summary', role: 'status', text: 'Загрузка…' });
  const list = h('div', { class: 'api-spend__list' });
  const note = h('p', { class: 'api-spend__note' });
  const periodButtons = PERIODS.map((d) =>
    h('button', {
      class: 'ui-btn api-spend__period',
      type: 'button',
      text: `${d} дн.`,
      attrs: { 'data-days': String(d) },
      on: {
        click: () => {
          days = d;
          void load();
        },
      },
    }),
  );
  const refresh = h('button', { class: 'ui-btn', type: 'button', text: 'Обновить', on: { click: () => void load() } });
  const credit = provider === 'openai' ? createCreditEditor() : null;
  const dialog = h(
    'dialog',
    { class: 'api-spend', attrs: { 'aria-labelledby': 'api-spend-title' } },
    h(
      'header',
      {},
      h('h2', { text: `Расходы · ${label}`, attrs: { id: 'api-spend-title' } }),
      h('button', { class: 'ui-btn', type: 'button', text: 'Закрыть', on: { click: () => dialog.close() } }),
    ),
    h('div', { class: 'api-spend__tools' }, ...periodButtons, refresh),
    credit ? credit.el : null,
    summary,
    list,
    note,
  );
  const controller = new AbortController();

  function markPeriod(): void {
    for (const b of periodButtons) b.classList.toggle('is-active', Number(b.dataset.days) === days);
  }

  function render(report: SpendReport): void {
    setText(summary, summaryText(report));
    list.replaceChildren();
    if (!report.rows.length) {
      list.append(h('p', { class: 'api-spend__empty', text: 'За этот период сессий не найдено.' }));
    }
    // Сессии внутри строки: по клику видно, какие именно задачи (названия сессий) сколько стоили.
    const byRow = new Map<string, SpendEntry[]>();
    for (const entry of report.entries) {
      const key = rowKeyOf(entry);
      const items = byRow.get(key);
      if (items) items.push(entry);
      else byRow.set(key, [entry]);
    }
    for (const items of byRow.values()) items.sort((a, b) => (b.costUSD ?? 0) - (a.costUSD ?? 0) || b.at - a.at);
    for (const row of report.rows.slice(0, 120)) {
      const meta = [row.taskId ? row.project : undefined, `${row.sessions} сесс.`, dateText(row.at)].filter(Boolean).join(' · ');
      const nums = h(
        'div',
        { class: 'api-spend__nums' },
        h('span', { text: `${formatInt(row.tokensIn)} вх / ${formatInt(row.tokensOut)} вых` }),
        row.costUSD !== undefined ? h('strong', { class: 'api-spend__cost', text: `≈${formatUSD(row.costUSD)}` }) : null,
      );
      const main = h('div', { class: 'api-spend__main' }, h('strong', { text: row.label }), h('span', { class: 'api-spend__meta', text: meta }));
      const items = byRow.get(row.key) ?? [];
      if (items.length > 1) {
        const details = h('details', { class: 'api-spend__sessions' }, h('summary', { text: `Сессии · ${items.length}` }));
        for (const entry of items.slice(0, 25)) {
          const money = entry.costUSD !== undefined ? ` · ≈${formatUSD(entry.costUSD)}` : '';
          details.append(
            h(
              'div',
              { class: 'api-spend__session' },
              h('span', { class: 'api-spend__session-title', text: entry.title ?? 'Без названия', title: entry.title ?? '' }),
              h('span', { class: 'api-spend__session-nums', text: `${formatInt(entry.tokensIn)} вх / ${formatInt(entry.tokensOut)} вых${money}` }),
            ),
          );
        }
        main.append(details);
      }
      list.append(h('div', { class: 'api-spend__row' }, main, nums));
    }
    if (report.rows.length > 120) list.append(h('p', { class: 'api-spend__empty', text: `… и ещё ${report.rows.length - 120} строк` }));
    setText(
      note,
      report.billing === 'api'
        ? 'Стоимость — оценка по прайсу DeepSeek (пиковые цены) по локальным журналам сессий. Точный остаток — в карточке баланса.'
        : 'Подписка: деньги за сессии не списываются. Показаны токены из локальных журналов сессий.',
    );
  }

  async function load(): Promise<void> {
    markPeriod();
    setText(summary, 'Загрузка…');
    note.textContent = '';
    try {
      const res = await fetch(`./api/spend?provider=${provider}&days=${days}`, { cache: 'no-store', signal: controller.signal });
      if (!res.ok) throw new Error(String(res.status));
      render((await res.json()) as SpendReport);
    } catch {
      if (!controller.signal.aborted) setText(summary, 'Не удалось получить историю расходов. Нажмите «Обновить» для повтора.');
    }
  }

  dialog.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    dialog.close();
  });
  dialog.addEventListener('close', () => {
    controller.abort();
    dialog.remove();
  }, { once: true });
  document.body.append(dialog);
  dialog.showModal();
  void load();
  credit?.load();
}
