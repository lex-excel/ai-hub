// Балансы API и история расходов для шапки офиса (united). Раз в несколько минут читает ключи из .env хаба,
// опрашивает три провайдера (DeepSeek, OpenAI, Z.AI) и отдаёт снимок в OfficeSnapshot.apiBalances.
// История расходов считается по локальным журналам сессий и кэшируется на минуту.
import type { ApiBalance, ApiCreditState, ApiProvider, SpendReport } from '../../shared/types';
import { log } from '../log';
import { readHubTaskBoard } from '../ai-hub';
import type { CreditStore } from './credit';
import { readApiKeys } from './env';
import { API_LABELS, API_ORDER, fetchBalance, type HttpGet } from './providers';
import { buildReport } from './spend';

/** Сколько живёт отчёт по истории расходов (локальное чтение, без сети). */
const REPORT_TTL_MS = 60_000;
/** Сколько живёт список названий задач AI-Hub. */
const TITLES_TTL_MS = 60_000;

export interface ApiCostsOptions {
  /** Путь к .env хаба (обычно <HABBLAUD_AI_HUB>/.env). */
  envPath?: string;
  /** Период обновления балансов; по умолчанию 5 минут. */
  ttlMs?: number;
  /** Папки CODEX_HOME: в каждой ищем sessions/. */
  codexDirs: readonly string[];
  /** Каталог снимков сессий DSH (DeepSeek). */
  dshDir?: string;
  /** Данные ZCode и карта sessionId → cwd из источника офиса. */
  zcode?: { home: string; pathOf: (sessionId: string) => string | undefined };
  /** Каталог карточек задач AI-Hub (…/tasks). */
  tasksDir?: string;
  /** Опорный остаток OpenAI (data/api-credit.json): без него остаток Codex API не показать. */
  credit?: CreditStore;
  now?: () => number;
  onChange?: () => void;
  /** Подмена HTTP для тестов. */
  get?: HttpGet;
}

/** GET JSON с таймаутом: ключ уходит только в заголовке, тело ответа нигде не сохраняется. */
const httpGet: HttpGet = async (url, headers, timeoutMs) => {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const res = await fetch(url, { headers, signal: ac.signal });
    let json: unknown;
    try {
      json = await res.json();
    } catch {
      json = undefined;
    }
    return { status: res.status, json };
  } finally {
    clearTimeout(timer);
  }
};

export class ApiCosts {
  private state: ApiBalance[];
  private timer: ReturnType<typeof setInterval> | null = null;
  private refreshing: Promise<void> | null = null;
  private readonly now: () => number;
  private readonly get: HttpGet;
  private reports = new Map<string, { at: number; report: SpendReport }>();
  private titles?: { at: number; map: Map<string, string> };
  private stopped = false;

  constructor(private readonly opts: ApiCostsOptions) {
    this.now = opts.now ?? Date.now;
    this.get = opts.get ?? httpGet;
    this.state = API_ORDER.map((provider) => ({
      provider,
      label: API_LABELS[provider],
      status: 'noKey',
      detail: 'данные ещё не получены',
      fetchedAt: this.now(),
    }));
  }

  /** Снимок для OfficeSnapshot: три записи в постоянном порядке. */
  balances(): ApiBalance[] {
    return this.state;
  }

  /** Опорные остатки, указанные владельцем (сейчас только OpenAI). */
  creditState(): Promise<ApiCreditState> {
    return this.opts.credit?.read() ?? Promise.resolve({});
  }

  /** Владелец указал остаток OpenAI: сохранить и сразу пересчитать карточку. */
  async setOpenAiCredit(balanceUSD: number, asOf?: number): Promise<ApiCreditState> {
    if (!this.opts.credit) throw new Error('credit store is not configured');
    const state = await this.opts.credit.setOpenAi(balanceUSD, asOf);
    if (this.refreshing) await this.refreshing;
    await this.refresh();
    return state;
  }

  start(): void {
    if (this.timer || this.stopped) return;
    void this.refresh();
    this.timer = setInterval(() => void this.refresh(), this.opts.ttlMs ?? 5 * 60_000);
    this.timer.unref?.();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }

  /** Обновить балансы (без наложения запросов; вызывается ещё и таймером). */
  refresh(): Promise<void> {
    this.refreshing ??= this.readBalances()
      .catch((err) => {
        log.warnOnce('api-costs:refresh', `API-балансы: сбой обновления (${String(err).slice(0, 120)}).`);
      })
      .finally(() => {
        this.refreshing = null;
      });
    return this.refreshing;
  }

  private async readBalances(): Promise<void> {
    if (this.stopped) return;
    const keys = await readApiKeys(this.opts.envPath);
    const credit = (await this.opts.credit?.read()) ?? {};
    const at = this.now();
    const next: ApiBalance[] = [];
    for (const provider of API_ORDER) {
      const key = provider === 'deepseek' ? keys.deepseek : provider === 'openai' ? keys.openai : keys.zai;
      const base: ApiBalance = { provider, label: API_LABELS[provider], status: 'noKey', fetchedAt: at };
      if (!key) {
        // Остаток OpenAI владелец указал сам — его показываем даже без ключа, расход обновлять нечем.
        if (provider === 'openai' && credit.openai) {
          next.push({
            ...base,
            status: 'ok',
            amount: credit.openai.balanceUSD,
            currency: 'USD',
            estimated: true,
            asOf: credit.openai.asOf,
            detail: 'остаток на дату ввода; ключ OpenAI не заполнен — расход не обновляется',
          });
        } else {
          base.detail = 'ключ не заполнен в .env хаба';
          next.push(base);
        }
        continue;
      }
      try {
        const body = await fetchBalance(provider, key, this.get, 12_000, {
          adminKey: keys.openaiAdmin,
          anchor: credit.openai,
        });
        next.push({ ...base, ...body });
      } catch {
        next.push({ ...base, status: 'error', detail: 'нет связи с провайдером' });
      }
    }
    if (this.stopped) return;
    if (JSON.stringify(next) === JSON.stringify(this.state)) return;
    this.state = next;
    this.opts.onChange?.();
  }

  /** История расходов провайдера за `days` дней (кэш на минуту). */
  async report(providerRaw: string, days: number): Promise<SpendReport> {
    const provider = providerRaw as ApiProvider;
    if (!API_ORDER.includes(provider)) throw new Error('unknown provider');
    const key = `${provider}:${days}`;
    const cached = this.reports.get(key);
    const now = this.now();
    if (cached && now - cached.at < REPORT_TTL_MS) return cached.report;
    const report = await buildReport(
      provider,
      days,
      {
        dshDir: this.opts.dshDir,
        codexDirs: this.opts.codexDirs,
        zcode: this.opts.zcode,
        now: this.now,
      },
      provider === 'deepseek' ? 'api' : 'plan',
      await this.taskTitles(),
    );
    this.reports.set(key, { at: now, report });
    return report;
  }

  /** Названия задач AI-Hub для строк истории (T-XXXX из карточки). */
  private async taskTitles(): Promise<Map<string, string>> {
    const now = this.now();
    if (this.titles && now - this.titles.at < TITLES_TTL_MS) return this.titles.map;
    const map = new Map<string, string>();
    if (this.opts.tasksDir) {
      try {
        for (const task of await readHubTaskBoard(this.opts.tasksDir)) {
          if (task.title) map.set(task.id, task.title);
        }
      } catch {
        // хаб недоступен — останутся номера задач
      }
    }
    this.titles = { at: now, map };
    return map;
  }
}
