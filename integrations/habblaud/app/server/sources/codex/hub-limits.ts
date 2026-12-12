// Лимиты Codex из снимка сборщика AI-Hub (united, T-0203): в офисе те же числа, что на рабочей панели.
//
// Источник один и тот же: <hub>/storage/balances.json, запись `source: 'codex-plan'`. Её пишет сборщик хаба
// (tools/balances.py) раз в 2 минуты, спрашивая живой `codex app-server`; панель читает тот же файл через
// storage/economy.json. Офис файл только читает: ни сети, ни ключей, ни app-server.
//
// Почему не журналы: `~/.codex/sessions` хранят последний token_count.rate_limits и обновляются, только пока
// идёт сессия. После 11:26 в них 48 %/7 %, тогда как app-server в 18:25 отдаёт 87 %/29 % — офис показывал
// устаревшую карточку (T-0203). Журналы остаются запасной ветвью (source 'codex'): пока снимка нет или
// сборщик не смог спросить app-server (`status !== 'ok'`), офис работает как раньше.
import { readFile as readFileNode } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import type { AccountUsage, UsageWindow } from '../../../shared/types';
import type { AccountsService } from '../../accounts/service';
import { toEpochMs } from '../../accounts/usage';
import { log } from '../../log';
import { defaultCodexHome } from './accounts';

/** Порог устаревания, если сборщик не прислал свой (тот же, что у панели). */
export const HUB_STALE_MINUTES = 10;
/** Как часто перечитывать снимок. Сборщик пишет раз в 2 минуты, чаще нет смысла. */
export const HUB_REFRESH_MS = 60_000;

/** `window_minutes` окна снимка → janela do plano (как в rollout.ts). */
const WINDOW_BY_MINUTES: Record<number, 'fiveHour' | 'sevenDay'> = { 300: 'fiveHour', 10080: 'sevenDay' };

type WindowKey = 'fiveHour' | 'sevenDay';

function rec(v: unknown): Record<string, unknown> | undefined {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : undefined;
}

function num(v: unknown): number | undefined {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() && Number.isFinite(Number(v))) return Number(v);
  return undefined;
}

/** Окно записи снимка {window_minutes, used_percent, resets_at} → janela do plano. */
function hubWindow(raw: unknown, now: number): { key: WindowKey; window: UsageWindow } | undefined {
  const r = rec(raw);
  if (!r) return undefined;
  const minutes = num(r.window_minutes);
  const key = minutes === undefined ? undefined : WINDOW_BY_MINUTES[minutes];
  if (!key) return undefined;
  const used = num(r.used_percent);
  if (used === undefined) return undefined;
  const resets = toEpochMs(r.resets_at);
  // Окно уже сбросилось после сбора: старый процент к новой сессии не относится. Показываем 0 % и НЕ
  // повторяем прежний resetsAt (он относится к закрытому окну) — так же делает route.fresh_windows в хабе.
  if (resets !== undefined && resets <= now) return { key, window: { utilization: 0 } };
  const window: UsageWindow = { utilization: Math.min(100, Math.max(0, used)) };
  if (resets !== undefined) window.resetsAt = resets;
  return { key, window };
}

/**
 * `storage/balances.json` → uso do Codex (source 'hub', `fetchedAt` = `as_of`). undefined, когда снимка нет,
 * запись `codex-plan` не `ok` (app-server не ответил) или в ней нет ни одного окна: тогда работает журнал.
 */
export function hubCodexUsage(raw: unknown, now: number): AccountUsage | undefined {
  const root = rec(raw);
  const sources = Array.isArray(root?.sources) ? root.sources : [];
  const plan = sources.map(rec).find((s) => s?.source === 'codex-plan');
  if (!plan || plan.status !== 'ok') return undefined;
  const fetchedAt = toEpochMs(plan.as_of) ?? toEpochMs(root?.generated_at);
  if (fetchedAt === undefined) return undefined;
  const usage: AccountUsage = { source: 'hub', fetchedAt };
  for (const item of Array.isArray(plan.windows) ? plan.windows : []) {
    const parsed = hubWindow(item, now);
    if (parsed) usage[parsed.key] = parsed.window;
  }
  if (!usage.fiveHour && !usage.sevenDay) return undefined;
  const staleMinutes = num(plan.stale_after_minutes);
  usage.staleAfterMs = (staleMinutes !== undefined && staleMinutes > 0 ? staleMinutes : HUB_STALE_MINUTES) * 60_000;
  return usage;
}

export interface HubCodexLimitsOptions {
  accounts: AccountsService;
  /** Корень хаба (HABBLAUD_AI_HUB). Без него снимок не читается: источник просто не включается. */
  hubDir?: string;
  home: string;
  env?: NodeJS.ProcessEnv;
  now?: () => number;
  /** Период перечитывания снимка (60 с). */
  intervalMs?: number;
  /** Чтение файла (тесты подменяют, чтобы не трогать диск). */
  readFile?: (path: string) => Promise<string>;
}

/**
 * Поллер снимка хаба: раз в минуту читает <hub>/storage/balances.json и кладёт проценты Codex в
 * AccountsService как origem 'hub'. Снимок без `ok` (или без файла) снимает эту origem: карточка честно
 * возвращается к журналам.
 */
export class HubCodexLimits {
  private timer: ReturnType<typeof setInterval> | null = null;
  private stopped = false;
  private refreshing: Promise<void> | null = null;
  private readonly now: () => number;
  private readonly readFile: (path: string) => Promise<string>;

  constructor(private readonly opts: HubCodexLimitsOptions) {
    this.now = opts.now ?? Date.now;
    this.readFile = opts.readFile ?? ((path) => readFileNode(path, 'utf8'));
  }

  start(): void {
    if (this.timer || this.stopped || !this.opts.hubDir) return;
    void this.refresh();
    this.timer = setInterval(() => void this.refresh(), this.opts.intervalMs ?? HUB_REFRESH_MS);
    this.timer.unref?.();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }

  /** Обновить снимок (вызывается ещё и таймером; без наложения чтений). */
  refresh(): Promise<void> {
    this.refreshing ??= this.apply()
      .catch((err) => {
        log.warnOnce('codex-hub', `Codex: снимок хаба не прочитан (${String(err).slice(0, 120)}).`);
      })
      .finally(() => {
        this.refreshing = null;
      });
    return this.refreshing;
  }

  /**
   * Аккаунт, к которому относятся проценты: у сборщика один CODEX_HOME, поэтому берём контакт с папкой по
   * умолчанию (CODEX_HOME или ~/.codex), иначе первую учтённую. Несколько контактов — числа общие для
   * подписки, а не для папки.
   */
  private accountId(): string | undefined {
    const list = this.opts.accounts.entriesOf('codex');
    if (!list.length) return undefined;
    const main = resolve(defaultCodexHome(this.opts.env ?? process.env, this.opts.home));
    return (list.find((e) => resolve(e.dir) === main) ?? list[0]).id;
  }

  private async apply(): Promise<void> {
    const hubDir = this.opts.hubDir;
    const id = hubDir ? this.accountId() : undefined;
    if (!hubDir || !id) return;
    let usage: AccountUsage | undefined;
    try {
      usage = hubCodexUsage(JSON.parse(await this.readFile(join(hubDir, 'storage', 'balances.json'))), this.now());
    } catch {
      // Снимка нет (сборщик ещё не запускался, хаб недоступен) или файл битый: работают журналы Codex.
      usage = undefined;
    }
    if (usage) this.opts.accounts.setUsage(id, usage);
    else this.opts.accounts.clearUsage(id, 'hub');
  }
}
