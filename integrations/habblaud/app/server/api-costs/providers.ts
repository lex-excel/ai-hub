// Балансы трёх API-провайдеров и разбор их ответов (united). Только чтение публичных счётов по ключу:
// запросы уходят на api.deepseek.com, api.openai.com и api.z.ai. Тела ответов и ключи не логируются:
// в снимок офиса попадают только сумма, валюта и короткая причина, если баланс недоступен.
import type { ApiBalance, ApiCreditAnchor, ApiProvider } from '../../shared/types';

export const API_ORDER: readonly ApiProvider[] = ['deepseek', 'openai', 'zai'];

export const API_LABELS: Record<ApiProvider, string> = {
  deepseek: 'DeepSeek API',
  openai: 'Codex API',
  zai: 'Zcode API',
};

/** Запрос JSON с ограничением времени; ключ идёт только в заголовке. */
export type HttpGet = (url: string, headers: Record<string, string>, timeoutMs: number) => Promise<{ status: number; json: unknown }>;

const DEEPSEEK_BALANCE = 'https://api.deepseek.com/user/balance';
const OPENAI_CREDITS = 'https://api.openai.com/v1/dashboard/billing/credit_grants';
const OPENAI_COSTS = 'https://api.openai.com/v1/organization/costs';
const ZAI_ACCOUNT = 'https://api.z.ai/api/biz/account/query-customer-account-report';
const ZAI_QUOTA = 'https://api.z.ai/api/monitor/usage/quota/limit';

/** Всё, что нужно для остатка OpenAI: Admin-ключ и опорный остаток от владельца. */
export interface OpenAiOptions {
  /** Admin-ключ (sk-admin-…): читает расход организации. Без него остаётся только опорный остаток. */
  adminKey?: string;
  /** Остаток, который владелец видел на платформе; от него вычитается расход. */
  anchor?: ApiCreditAnchor;
}

function num(v: unknown): number | undefined {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() && Number.isFinite(Number(v))) return Number(v);
  return undefined;
}

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v.trim() ? v.trim() : undefined;
}

function rec(v: unknown): Record<string, unknown> | undefined {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : undefined;
}

/** Строка времени (ISO или epoch в мс/с) в epoch ms. */
function toMs(v: unknown): number | undefined {
  const n = num(v);
  if (n !== undefined) return n < 1e12 ? Math.round(n * 1000) : Math.round(n);
  const s = str(v);
  if (!s) return undefined;
  const t = Date.parse(s);
  return Number.isNaN(t) ? undefined : t;
}

/** Снимок одного баланса без служебных полей. */
export type BalanceBody = Pick<
  ApiBalance,
  'status' | 'amount' | 'currency' | 'granted' | 'toppedUp' | 'quota' | 'detail' | 'estimated' | 'asOf'
>;

/** `/user/balance` DeepSeek: берём валюту USD, если она есть, иначе первую. */
export function parseDeepSeekBalance(raw: unknown): BalanceBody | undefined {
  const o = rec(raw);
  const list = Array.isArray(o?.balance_infos) ? o.balance_infos : undefined;
  if (!list?.length) return undefined;
  const infos = list.map(rec).filter((i): i is Record<string, unknown> => !!i);
  const pick = infos.find((i) => str(i.currency)?.toUpperCase() === 'USD') ?? infos[0];
  if (!pick) return undefined;
  const amount = num(pick.total_balance);
  if (amount === undefined) return undefined;
  const body: BalanceBody = { status: 'ok', amount, currency: (str(pick.currency) ?? 'USD').toUpperCase() };
  const granted = num(pick.granted_balance);
  const toppedUp = num(pick.topped_up_balance);
  if (granted !== undefined) body.granted = granted;
  if (toppedUp !== undefined) body.toppedUp = toppedUp;
  if (o?.is_available === false) body.detail = 'счёт недоступен для вызовов';
  return body;
}

/** Старый `credit_grants` OpenAI: остаток в total_available. */
export function parseOpenAiCredits(raw: unknown): BalanceBody | undefined {
  const o = rec(raw);
  if (!o) return undefined;
  const amount = num(o.total_available) ?? num(o.total_paid_available);
  if (amount === undefined) return undefined;
  return { status: 'ok', amount, currency: 'USD' };
}

/**
 * `/v1/organization/costs` OpenAI: сумма amount.value по всем дневным корзинам.
 * Пустой список корзин — 0 (расхода нет); неизвестный формат — undefined.
 */
export function parseOpenAiCosts(raw: unknown): number | undefined {
  const o = rec(raw);
  const buckets = Array.isArray(o?.data) ? o.data : undefined;
  if (!buckets) return undefined;
  let total = 0;
  for (const bucket of buckets) {
    const results = Array.isArray(rec(bucket)?.results) ? (rec(bucket)?.results as unknown[]) : [];
    for (const item of results) {
      const amount = rec(rec(item)?.amount);
      const value = num(amount?.value);
      if (value === undefined) continue;
      if ((str(amount?.currency) ?? 'usd').toLowerCase() !== 'usd') continue;
      total += value;
    }
  }
  return Math.round(total * 100) / 100;
}

/** Дата и время для подписи карточки: 30.11, 15:30. */
function stamp(ms: number): string {
  try {
    return new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }).format(new Date(ms));
  } catch {
    return new Date(ms).toISOString().slice(0, 16).replace('T', ' ');
  }
}

function usd(v: number): string {
  return `$${v.toFixed(2)}`;
}

/**
 * Остаток OpenAI. Сначала пробуем старый credit_grants (отдаёт реальный остаток, если OpenAI разрешает ключу),
 * иначе считаем: опорный остаток владельца − расход с его даты по Admin API.
 */
async function fetchOpenAi(key: string, opts: OpenAiOptions, get: HttpGet, timeoutMs: number): Promise<BalanceBody> {
  const credits = await get(OPENAI_CREDITS, { Authorization: `Bearer ${key}` }, timeoutMs).catch(() => undefined);
  if (credits?.status === 200) {
    const body = parseOpenAiCredits(credits.json);
    if (body) return body;
  }
  const closed = credits?.status === 401 || credits?.status === 403 || credits?.status === 404;
  const anchor = opts.anchor;
  if (!anchor) {
    return {
      status: 'unsupported',
      detail: `${closed ? 'OpenAI отдаёт остаток только браузеру' : `OpenAI не ответил (${credits?.status ?? '—'})`}; укажите остаток на карточке`,
    };
  }
  // Расход считаем от даты опорного остатка; корзины дневные, поэтому начало — этот же момент.
  const url = `${OPENAI_COSTS}?start_time=${Math.floor(anchor.asOf / 1000)}&bucket_width=1d&limit=180`;
  const costs = await get(url, { Authorization: `Bearer ${opts.adminKey ?? key}` }, timeoutMs).catch(() => undefined);
  if (costs?.status === 200) {
    const spent = parseOpenAiCosts(costs.json);
    if (spent !== undefined) {
      return {
        status: 'ok',
        amount: Math.max(0, Math.round((anchor.balanceUSD - spent) * 100) / 100),
        currency: 'USD',
        estimated: true,
        asOf: anchor.asOf,
        detail: `${usd(anchor.balanceUSD)} на ${stamp(anchor.asOf)} − расход ${usd(spent)} по Admin API`,
      };
    }
  }
  const code = rec(rec(costs?.json)?.error)?.code;
  let why = 'расход не прочитан (HTTP ' + (costs?.status ?? '—') + ')';
  if (code === 'unsupported_country_region_territory') {
    why = 'OpenAI не обслуживает регион исходящего соединения';
    if (!opts.adminKey) why += '; офис не нашёл OPENAI_ADMIN_KEY';
  } else if (costs?.status === 401 || costs?.status === 403) {
    why = !opts.adminKey
      ? 'офис не нашёл Admin-ключ OpenAI (OPENAI_ADMIN_KEY)'
      : 'OpenAI отклонил запрос расходов с Admin-ключом (HTTP ' + costs.status + ')';
  }
  return {
    status: 'ok',
    amount: Math.round(anchor.balanceUSD * 100) / 100,
    currency: 'USD',
    estimated: true,
    asOf: anchor.asOf,
    detail: `${usd(anchor.balanceUSD)} на ${stamp(anchor.asOf)}; автообновление недоступно: ${why}`,
  };
}

/** Отчёт по счёту Z.AI: availableBalance (или balance) в валюте ключа. */
export function parseZaiAccount(raw: unknown, currency = 'USD'): BalanceBody | undefined {
  const o = rec(raw);
  const data = rec(o?.data);
  const amount = num(data?.availableBalance) ?? num(data?.balance);
  if (amount === undefined) return undefined;
  const body: BalanceBody = { status: 'ok', amount, currency };
  const frozen = num(data?.frozenBalance);
  if (frozen !== undefined && frozen > 0) body.detail = `заморожено ${frozen.toFixed(2)}`;
  return body;
}

/**
 * Квота Coding Plan Z.AI (`/api/monitor/usage/quota/limit`): список лимитов с usage/currentValue.
 * Сеть 5 часов — number 5, неделя — number 7; проценты считаем от usage.
 */
export function parseZaiQuota(raw: unknown): NonNullable<ApiBalance['quota']> | undefined {
  const o = rec(raw);
  const data = rec(o?.data);
  const limits = Array.isArray(data?.limits) ? data.limits : undefined;
  if (!limits?.length) return undefined;
  const quota: NonNullable<ApiBalance['quota']> = {};
  for (const item of limits) {
    const l = rec(item);
    if (!l) continue;
    const number = num(l.number);
    const total = num(l.usage);
    const used = num(l.currentValue);
    if (number === undefined || !total || used === undefined) continue;
    const pct = Math.min(100, Math.max(0, Math.round((used / total) * 100)));
    const resetsAt = toMs(l.nextResetTime ?? l.resetTime ?? l.resetsAt);
    const win = number === 5 ? 'fiveHour' : number === 7 ? 'sevenDay' : undefined;
    if (!win) continue;
    quota[win] = resetsAt !== undefined ? { usedPct: pct, resetsAt } : { usedPct: pct };
  }
  return quota.fiveHour || quota.sevenDay ? quota : undefined;
}

/** Баланс Z.AI: сначала отчёт по счёту, затем квота плана (денет может не быть — план остаётся). */
async function fetchZai(key: string, get: HttpGet, timeoutMs: number): Promise<BalanceBody> {
  const bearer = { Authorization: `Bearer ${key}` };
  const account = await get(ZAI_ACCOUNT, bearer, timeoutMs).catch(() => undefined);
  if (account?.status === 200) {
    const body = parseZaiAccount(account.json);
    if (body) return body;
  }
  // Квота Coding Plan: заголовок с полным ключом без Bearer (так его читает ZCode).
  const quotaRes = await get(ZAI_QUOTA, { Authorization: key }, timeoutMs).catch(() => undefined);
  if (quotaRes?.status === 200) {
    const quota = parseZaiQuota(quotaRes.json);
    if (quota) return { status: 'ok', quota, detail: 'квота плана Z.AI' };
  }
  if (account?.status === 200 || quotaRes?.status === 200) {
    return { status: 'unsupported', detail: 'Z.AI не вернул баланс' };
  }
  return { status: 'error', detail: `нет ответа Z.AI (${account?.status ?? quotaRes?.status ?? '—'})` };
}

/** Один баланс провайдера по ключу. */
export async function fetchBalance(
  provider: ApiProvider,
  key: string,
  get: HttpGet,
  timeoutMs: number,
  openai: OpenAiOptions = {},
): Promise<BalanceBody> {
  if (provider === 'zai') return fetchZai(key, get, timeoutMs);
  if (provider === 'openai') return fetchOpenAi(key, openai, get, timeoutMs);
  const res = await get(DEEPSEEK_BALANCE, { Authorization: `Bearer ${key}` }, timeoutMs).catch(() => undefined);
  if (!res) return { status: 'error', detail: 'нет связи' };
  if (res.status === 200) {
    return parseDeepSeekBalance(res.json) ?? { status: 'unsupported', detail: 'не удалось разобрать ответ' };
  }
  return { status: 'error', detail: `HTTP ${res.status}` };
}
