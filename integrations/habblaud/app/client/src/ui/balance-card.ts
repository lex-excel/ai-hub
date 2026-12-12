// Карточка баланса API в шапке офиса (united): сумма остатка и короткое состояние. Клик открывает историю расходов.
// Чистые функции (formatBalance, balanceNote) тестируются без DOM: ui/balance-card.test.ts.
import type { ApiBalance, ApiProvider } from '../../../shared/types';
import { h, setAttr, setText, setTitle, setVariant } from './dom';
import { relativeTime } from './format';

export interface BalanceRefs {
  el: HTMLButtonElement;
  name: HTMLElement;
  amount: HTMLElement;
  note: HTMLElement;
}

/** Деньги с валютой провайдера; при неизвестной валюте — число и код. */
export function formatMoney(amount: number, currency = 'USD'): string {
  try {
    return new Intl.NumberFormat('ru-RU', { style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(amount);
  } catch {
    return `${amount.toFixed(2)} ${currency}`;
  }
}

/** Сколько процентов осталось в окне квоты (100 − израсходовано). */
export function quotaLeft(usedPct: number): number {
  return Math.min(100, Math.max(0, 100 - Math.round(usedPct)));
}

/** Крупная строка карточки: остаток на счёте или прочерк, если денег нет. */
export function formatBalance(b: Pick<ApiBalance, 'status' | 'amount' | 'currency' | 'estimated'>): string {
  if (b.status !== 'ok' || b.amount === undefined) return '—';
  const money = formatMoney(b.amount, b.currency);
  // Расчётный остаток (опорная сумма минус расход) помечаем «≈», чтобы не путать с ответом API.
  return b.estimated ? `≈ ${money}` : money;
}

/** Подпись под суммой: состояние счёта или окно квоты. */
export function balanceNote(
  b: Pick<ApiBalance, 'status' | 'amount' | 'quota' | 'estimated'> & { provider?: ApiProvider },
): string {
  if (b.status === 'noKey') return 'нужен ключ';
  // У OpenAI остаток не читается по ключу: подсказываем, что сумму вводит владелец, а не «нет данных».
  if (b.status === 'unsupported') return b.provider === 'openai' ? 'укажите остаток' : 'нет данных';
  if (b.status === 'error') return 'нет связи';
  const parts: string[] = [];
  parts.push(b.amount !== undefined ? (b.estimated ? 'оценка' : 'остаток') : 'квота плана');
  const q = b.quota;
  if (q?.fiveHour) parts.push(`5 ч ${quotaLeft(q.fiveHour.usedPct)}%`);
  else if (q?.sevenDay) parts.push(`нед. ${quotaLeft(q.sevenDay.usedPct)}%`);
  return parts.join(' · ');
}

/** Подсказка карточки: провайдер, состояние, возраст снимка. */
export function balanceTitle(b: ApiBalance, now = Date.now()): string {
  const lines = [b.label, balanceNote(b)];
  if (b.detail) lines.push(b.detail);
  if (b.fetchedAt) lines.push(`обновлено ${relativeTime(b.fetchedAt, now)}`);
  lines.push('Нажмите, чтобы открыть историю расходов.');
  return lines.join('\n');
}

export function createBalanceCard(onOpen: (provider: ApiProvider) => void): { el: HTMLButtonElement; refs: BalanceRefs } {
  const name = h('span', { class: 'ui-balance__name' });
  const amount = h('span', { class: 'ui-balance__amount' });
  const note = h('span', { class: 'ui-balance__note' });
  const el = h(
    'button',
    { class: 'ui-balance', type: 'button', attrs: { 'data-provider': '' }, on: { click: () => onOpen(el.dataset.provider as ApiProvider) } },
    name,
    amount,
    note,
  );
  return { el, refs: { el, name, amount, note } };
}

export function updateBalanceCard(refs: BalanceRefs, b: ApiBalance, now: number): void {
  refs.el.dataset.provider = b.provider;
  setVariant(refs.el, 'is-', b.status);
  setText(refs.name, b.label);
  setText(refs.amount, formatBalance(b));
  setText(refs.note, balanceNote(b));
  setTitle(refs.el, balanceTitle(b, now));
  setAttr(refs.el, 'aria-label', `${b.label}: ${formatBalance(b)}, ${balanceNote(b)}`);
}
