// Источник агентов ZCode (united; AgentSource 'zcode', см. sources/source.ts). Только ЧТЕНИЕ локальных
// файлов ZCode в HABBLAUD_ZCODE_HOME (по умолчанию ~/.zcode/cli): базу sqlite и credentials не открываем,
// в сторону z.ai ничего не уходит, сессиями не управляем — только наблюдение.
//
// Что читаем:
// - rollout/model-io-sess_<id>.jsonl — один ход модели на строку (request.messages: 'full' в первой строке,
//   дальше 'delta'; ответ — response.{text, reasoningText, toolCalls}). Файлы sess_subagent_agent_* — субагенты,
//   их пропускаем (статус субагентов берём из agents/*/metadata.json);
// - log/zcode-<дата>.jsonl — session_create.completed (context.workspacePath = cwd сессии → комната) и
//   zcode_protocol.session.lifecycle_changed (state stopping/unloaded = сессия закрыта). Читаем хвост логов
//   за сегодня и вчера, дочитывая только дописанные строки (P-0014: журнал не перечитывается целиком);
// - agents/<родитель>/agent_<id>/metadata.json — живые субагенты (status, description, profileId, cwd).
//
// Присутствие: rollout главного сеанса обновлялся недавно (HABBLAUD_ZCODE_RECENT_MS, по умолчанию 2 ч) и
// lifecycle не закрыт. Статус: последний ход — toolCalls → working (AskUserQuestion → waiting), текст без
// toolCalls → idle; тишина дольше 30 минут при working → idle. Управления нет: сообщения офиса до ZCode
// не доставляются.
//
// Лимиты (снимок для карточки аккаунта): ZCode не пишет проценты использования локально — только факты
// отказа (429 «Usage limit reached for 5 hour … reset at …» в model.request.failed/model.network.failed
// с reason 'rate_limited') и успешные запросы (model.request.completed). Их и показываем: окно «исчерпано»,
// пока после 429 нет успешного запроса и заявленный сброс не наступил; проценты не изобретаем.
import { watch, type FSWatcher } from 'node:fs';
import { access, open, readFile, readdir, stat } from 'node:fs/promises';
import { setImmediate as yieldToServer } from 'node:timers/promises';
import { join } from 'node:path';
import { maskSecrets } from '../../../shared/activity';
import type { AccountUsage, Activity, AgentStatus, SourceInfo, ZcodeLimitHit, ZcodeLimits } from '../../../shared/types';
import type { DetectedAccount } from '../../accounts/detect';
import type { AccountsService } from '../../accounts/service';
import { errMsg, log } from '../../log';
import type { Office, TranscriptSummary } from '../../model/office';
import type { AgentSource } from '../source';
import { RolloutTail } from './rollout-tail';

/** Присутствие: rollout обновлялся недавно (аналог открытой сессии; настраивается HABBLAUD_ZCODE_RECENT_MS). */
export const ZCODE_RECENT_MS = 2 * 3600_000;
/** 'working' без новых строк так долго (умерший ход) → 'idle'. */
const WORKING_QUIET_MS = 30 * 60_000;
/** Сколько байт хвоста rollout читать при открытии сессии. */
const TAIL_BYTES = 1024 * 1024;
/** Сколько байт головы rollout читать ради заголовка (первая строка с полным разговором бывает >1 МБ). */
const HEAD_BYTES = 8 * 1024 * 1024;
/** Сколько байт хвоста дневного лога разбирать (за день бывает десятки МБ — фильтруем до JSON.parse). */
const LOG_TAIL_BYTES = 48 * 1024 * 1024;
/** Пересбор cwd/закрытий из логов не чаще, чем раз в 10 с. */
const LOG_REFRESH_MS = 10_000;
/** Комната, когда cwd сессии не удалось узнать (лог протёрся): свой кабинет «ZCode». */
const FALLBACK_CWD = 'ZCode';

const MAIN_ROLE = 'Главный агент (ZCode)';
const SUB_ROLE = 'Субагент (ZCode)';
const ACCOUNT_COLOR = '#e0b34e';

export interface ZcodeSourceOptions {
  accounts: AccountsService;
  office: Office;
  /** Каталог данных CLI ZCode (rollout/, log/, agents/). */
  dir: string;
  /** Окно присутствия (мс); по умолчанию ZCODE_RECENT_MS. */
  recentMs?: number;
  now?: () => number;
  pollMs?: number;
  /** Отключить fs.watch (тесты). */
  watch?: boolean;
}

interface TurnInfo {
  turnId?: string;
  attempt?: number;
  startedAt: number;
  completedAt?: number;
  /** Первое пользовательское сообщение строки (delta/full): новая инструкция. */
  prompt?: string;
  text?: string;
  reasoning?: boolean;
  toolCalls: Array<{ name: string; input?: Record<string, unknown> }>;
  usage?: { inputTokens?: number; outputTokens?: number; cacheReadTokens?: number };
  model?: string;
}

interface SessionTracker {
  key: string;
  sessionId: string;
  path: string;
  tail: RolloutTail;
  pendingMessages: Activity[];
  title?: string;
  mtimeMs: number;
  createdMs: number;
  lastAt?: number;
  status: AgentStatus;
  waitingFor?: string;
  inOffice: boolean;
  stats: { toolCalls: number; tokensIn: number; tokensOut: number; subagents: number };
  model?: string;
}

interface SubTracker {
  key: string;
  parentKey: string;
  dir: string;
  role: string;
  title?: string;
  startedAt: number;
  inOffice: boolean;
  done: boolean;
}

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v.trim() ? v.trim() : undefined;
}

function rec(v: unknown): Record<string, unknown> | undefined {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : undefined;
}

function ms(iso: unknown): number {
  return typeof iso === 'string' ? (Date.parse(iso) || 0) : 0;
}

/**
 * Факты, собранные из одного дневного журнала: cwd сессий, открытия/закрытия и снимок лимитов.
 * Хранятся между циклами, поэтому каждый раз разбираем только дописанные строки (P-0014).
 */
interface LogFacts {
  cwdOf: Map<string, string>;
  closed: Set<string>;
  open: Set<string>;
  limits: ZcodeLimits;
}

function emptyLogFacts(): LogFacts {
  return { cwdOf: new Map(), closed: new Set(), open: new Set(), limits: {} };
}

/** Факты двух журналов (вчера, сегодня): последний факт по сессии и по окну лимита побеждает. */
function mergeLimits(into: ZcodeLimits, from: ZcodeLimits): void {
  if (from.lastOkAt !== undefined) into.lastOkAt = Math.max(into.lastOkAt ?? 0, from.lastOkAt);
  for (const w of ['fiveHour', 'sevenDay'] as const) {
    const hit = from[w];
    const prev = into[w];
    if (hit && (!prev || hit.at > prev.at)) into[w] = hit;
  }
}

/** Текст пользовательского сообщения (content — строка или массив частей). */
function userText(content: unknown): string | undefined {
  let text: string | undefined;
  if (typeof content === 'string') text = content;
  else if (Array.isArray(content)) {
    const parts: string[] = [];
    for (const p of content) {
      const r = rec(p);
      if (r && r.type === 'text' && typeof r.text === 'string') parts.push(r.text);
    }
    if (parts.length) text = parts.join('\n');
  }
  if (!text) return undefined;
  // Служебные вставки (<system-reminder>…) не считаются инструкцией.
  const clean = text.replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, ' ').trim();
  return clean ? clean : undefined;
}

function truncate(s: string, n: number): string {
  const one = s.split(/\r?\n/, 1)[0].trim();
  return one.length > n ? one.slice(0, n - 1) + '…' : one;
}

/** Окно лимита ZCode, которое опознаём в журнале. */
export type ZcodeWindow = 'fiveHour' | 'sevenDay';

/** «5 hour» → fiveHour; «week»/«7 day» → sevenDay; прочие сети ZCode не опознаём. */
const LIMIT_WINDOW: Array<[RegExp, ZcodeWindow]> = [
  [/^5[- ]?hours?$/i, 'fiveHour'],
  [/^(?:weeks?|7[- ]?days?)$/i, 'sevenDay'],
];

/**
 * Строка 429 из журнала → факт исчерпания. Время сброса журнал ZCode пишет в Пекине (UTC+8): id запроса в той же
 * строке («20261120213003…») совпадает с меткой события до секунды именно по Пекину — проверено 2026-11-20.
 */
export function parseZcodeLimitMessage(msg: string): { window: ZcodeWindow; resetsAt?: number; rawReset?: string } | undefined {
  const reached = /usage limit reached for ([^.]+?)\./i.exec(msg);
  if (!reached) return undefined;
  const win = LIMIT_WINDOW.find(([re]) => re.test(reached[1].trim()))?.[1];
  if (!win) return undefined;
  const out: { window: ZcodeWindow; resetsAt?: number; rawReset?: string } = { window: win };
  const reset = /reset at (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})/i.exec(msg);
  if (reset) {
    const t = Date.parse(`${reset[1]}T${reset[2]}+08:00`);
    if (Number.isFinite(t)) {
      out.resetsAt = t;
      out.rawReset = `${reset[1]} ${reset[2]} (UTC+8)`;
    }
  }
  return out;
}

/** Окно «исчерпано» сейчас: после 429 не было успешного запроса и заявленный сброс ещё не наступил. */
export function zcodeWindowBlocked(hit: ZcodeLimitHit | undefined, lastOkAt: number | undefined, now: number): boolean {
  if (!hit) return false;
  if (lastOkAt !== undefined && lastOkAt > hit.at) return false; // успешный запрос после отказа — окно снова работает
  if (hit.resetsAt !== undefined && hit.resetsAt <= now) return false; // заявленный сброс прошёл — ждём нового факта
  return true;
}

/** Снимок лимитов ZCode → AccountUsage (только факты, без процентов). */
export function zcodeUsage(limits: ZcodeLimits, now: number): AccountUsage {
  const at = Math.max(limits.lastOkAt ?? 0, limits.fiveHour?.at ?? 0, limits.sevenDay?.at ?? 0);
  const usage: AccountUsage = { source: 'zcode', fetchedAt: at, zcode: { ...limits } };
  if (zcodeWindowBlocked(limits.fiveHour, limits.lastOkAt, now) || zcodeWindowBlocked(limits.sevenDay, limits.lastOkAt, now)) usage.noQuota = true;
  return usage;
}

/** Одна строка model-io → что нужно офису. */
function parseTurn(line: string): TurnInfo | undefined {
  let raw: Record<string, unknown>;
  try {
    raw = JSON.parse(line) as Record<string, unknown>;
  } catch {
    return undefined; // частичная строка — прочитаем в следующий цикл
  }
  if (raw.type !== 'model_io') return undefined;
  const req = rec(raw.request);
  const res = rec(raw.response);
  const turn: TurnInfo = {
    turnId: str(raw.turnId),
    attempt: typeof raw.attempt === 'number' ? raw.attempt : undefined,
    startedAt: ms(raw.startedAt),
    completedAt: ms(raw.completedAt) || undefined,
    toolCalls: [],
  };
  const model = rec(raw.model);
  turn.model = str(model?.modelId);
  if (Array.isArray(req?.messages)) {
    // первая пользовательская строка бывает целиком <system-reminder>: ищем первую с настоящим текстом.
    for (const msg of req.messages) {
      const r = rec(msg);
      if (!r || r.role !== 'user') continue;
      const text = userText(r.content);
      if (text) {
        turn.prompt = text;
        break;
      }
    }
  }
  if (res) {
    turn.text = str(res.text);
    turn.reasoning = typeof res.reasoningText === 'string' && res.reasoningText.trim().length > 0;
    if (Array.isArray(res.toolCalls)) {
      for (const tc of res.toolCalls) {
        const r = rec(tc);
        const name = str(r?.name);
        if (name) turn.toolCalls.push({ name, input: rec(r?.input) });
      }
    }
    turn.usage = rec(res.usage) as TurnInfo['usage'];
  }
  return turn;
}

/** Активность по инструменту (в духе describeCodexTool). */
function describeTool(name: string, input: Record<string, unknown> | undefined): Omit<Activity, 'id' | 'at'> {
  const file = safeText(str(input?.file_path) ?? str(input?.path) ?? str(input?.notebook) ?? str(input?.url));
  const command = safeText(str(input?.command));
  const query = safeText(str(input?.query) ?? str(input?.prompt));
  const short = command ?? file ?? query;
  const acts: Record<string, Omit<Activity, 'id' | 'at'>> = {
    Bash: { kind: 'run', icon: '⌨️', text: command ? truncate('Команда · ' + command, 60) : 'Выполняет команду', detail: command, tool: name },
    Read: { kind: 'read', icon: '📖', text: 'Читает' + (file ? ' · ' + truncate(file, 40) : ''), detail: file, tool: name },
    Edit: { kind: 'edit', icon: '✏️', text: 'Правит' + (file ? ' · ' + truncate(file, 40) : ''), detail: file, tool: name },
    Write: { kind: 'write', icon: '📝', text: 'Пишет' + (file ? ' · ' + truncate(file, 40) : ''), detail: file, tool: name },
    WebSearch: { kind: 'web', icon: '🌐', text: 'Ищет в сети' + (query ? ' · ' + truncate(query, 40) : ''), tool: name },
    WebFetch: { kind: 'web', icon: '🌐', text: 'Читает страницу' + (file ? ' · ' + truncate(file, 40) : ''), tool: name },
    Grep: { kind: 'search', icon: '🔍', text: 'Ищет по коду', tool: name },
    Glob: { kind: 'search', icon: '🔍', text: 'Ищет файлы', tool: name },
    Agent: { kind: 'delegate', icon: '🧭', text: 'Делегирует субагенту' + (query ? ' · ' + truncate(query, 40) : ''), tool: name },
    SendMessage: { kind: 'communicate', icon: '📨', text: 'Пишет другому агенту', tool: name },
    TodoWrite: { kind: 'plan', icon: '🗒️', text: 'Ведёт план', tool: name },
    Skill: { kind: 'skill', icon: '🧩', text: 'Вызывает навык', tool: name },
    AskUserQuestion: { kind: 'ask', icon: '❓', text: 'Спрашивает у вас', tool: name },
  };
  const tool = maskSecrets(name);
  return acts[name] ?? { kind: 'other', icon: '🔧', text: truncate(tool + (short ? ' · ' + short : ''), 60), detail: short, tool };
}

function safeText(text: string | undefined): string | undefined {
  return text === undefined ? undefined : maskSecrets(text);
}

export class ZcodeSource implements AgentSource {
  readonly provider = 'zcode' as const;
  private readonly dir: string;
  private readonly recentMs: number;
  private readonly now: () => number;
  private readonly useWatch: boolean;
  private sessions = new Map<string, SessionTracker>();
  private subs = new Map<string, SubTracker>();
  private cwdOf = new Map<string, string>();
  private closed = new Set<string>();
  /** Снимок лимитов из журнала (последний успешный запрос + последние 429 по окнам). */
  private limits: ZcodeLimits = {};
  /** Дневные журналы (сегодня и вчера): хвост с offset и уже собранные из него факты (P-0014). */
  private readonly logFiles = new Map<string, { tail: RolloutTail; facts: LogFacts }>();
  private usageSig = '';
  private logAt = -Infinity;
  private timer: ReturnType<typeof setInterval> | null = null;
  private kick: ReturnType<typeof setTimeout> | null = null;
  private dirWatchers = new Map<string, FSWatcher>();
  private stopped = false;
  private hasRollout = false;
  private polling: Promise<void> | null = null;

  constructor(private readonly opts: ZcodeSourceOptions) {
    this.dir = opts.dir;
    this.recentMs = opts.recentMs ?? ZCODE_RECENT_MS;
    this.now = opts.now ?? Date.now;
    this.useWatch = opts.watch ?? true;
    const detected: DetectedAccount = { id: 'zcode', configDir: opts.dir, short: 'Z', name: 'ZCode', color: ACCOUNT_COLOR };
    this.opts.accounts.setProviderAccounts('zcode', [{ dir: opts.dir, detected }]);
  }

  start(): Promise<void> {
    if (this.timer || this.stopped) return Promise.resolve();
    this.timer = setInterval(() => { void this.poll(); }, this.opts.pollMs ?? 1_500);
    this.timer.unref?.();
    return this.poll();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) clearInterval(this.timer);
    if (this.kick) clearTimeout(this.kick);
    this.timer = null;
    this.kick = null;
    for (const w of this.dirWatchers.values()) w.close();
    this.dirWatchers.clear();
  }

  sources(): SourceInfo[] {
    let sessions = 0;
    for (const t of this.sessions.values()) if (t.inOffice) sessions++;
    return [{ label: 'zcode', provider: 'zcode', path: this.dir, sessions, ok: this.hasRollout }];
  }

  /** Транскрипта для терминала нет: ZCode в офисе только наблюдается. */
  transcriptPathOf(): string | undefined {
    return undefined;
  }

  /** Рабочий каталог сессии из дневного журнала — для привязки расходов к проекту. */
  sessionPath(sessionId: string): string | undefined {
    return this.cwdOf.get(sessionId);
  }

  // ---------------------------------------------------------------- цикл

  poll(): Promise<void> {
    if (this.stopped) return Promise.resolve();
    // Таймер и fs.watch используют один цикл, даже если Windows надолго задержала открытие файла.
    this.polling ??= this.scan().catch((err) => {
      log.warnOnce(`zcode-poll:${errMsg(err)}`, `ZCode: сбой цикла чтения: ${errMsg(err)}`);
    }).finally(() => {
      this.polling = null;
    });
    return this.polling;
  }

  private schedule(): void {
    if (this.kick || this.stopped) return;
    this.kick = setTimeout(() => {
      this.kick = null;
      void this.poll();
    }, 300);
    this.kick.unref?.();
  }

  private async scan(): Promise<void> {
    await this.refreshLogs(this.now());
    if (this.stopped) return;
    const seen = new Set<string>();
    const rolloutDir = join(this.dir, 'rollout');
    let names: string[] = [];
    try {
      names = await readdir(rolloutDir);
      this.hasRollout = true;
      this.watchDir(rolloutDir);
    } catch (err) {
      // При временной ошибке сохраняем последнюю известную картину.
      if ((err as NodeJS.ErrnoException).code !== 'ENOENT') throw err;
      this.hasRollout = false;
    }
    for (const name of names) {
      if (this.stopped) return;
      // id сессии — с префиксом sess_: так же его зовут дневной лог (workspacePath/lifecycle) и agents/.
      const m = /^model-io-(sess_.+)\.jsonl$/.exec(name);
      if (!m || m[1].startsWith('sess_subagent_agent_')) continue;
      const sessionId = m[1];
      const path = join(rolloutDir, name);
      let mtimeMs: number;
      try {
        mtimeMs = (await stat(path)).mtimeMs;
      } catch {
        continue;
      }
      if (this.stopped) return;
      if (this.now() - mtimeMs > this.recentMs || this.closed.has(sessionId)) continue;
      const key = `zcode:${sessionId}`;
      seen.add(key);
      let t = this.sessions.get(key);
      if (!t) {
        t = this.newTracker(key, sessionId, path, mtimeMs);
        this.sessions.set(key, t);
      }
      t.mtimeMs = mtimeMs;
      await this.pump(t);
      if (this.stopped) return;
      this.reconcile(t, this.now());
      if (t.inOffice && t.pendingMessages.length) {
        this.opts.office.mergeHistory(t.key, t.pendingMessages);
        t.pendingMessages = [];
      }
      if (t.inOffice && t.status === 'working') this.opts.office.fillWorkingActivity(t.key);
    }
    if (this.stopped) return;
    for (const [key, t] of [...this.sessions]) {
      if (seen.has(key)) continue;
      this.leave(t);
      this.sessions.delete(key);
    }
    await this.pollSubs(this.now());
  }

  private newTracker(key: string, sessionId: string, path: string, mtimeMs: number): SessionTracker {
    return {
      key,
      sessionId,
      path,
      tail: new RolloutTail(path, TAIL_BYTES),
      pendingMessages: [],
      mtimeMs,
      createdMs: this.now(),
      status: 'idle',
      inOffice: false,
      stats: { toolCalls: 0, tokensIn: 0, tokensOut: 0, subagents: 0 },
    };
  }

  /** Читает новые строки rollout и применяет их. */
  private async pump(t: SessionTracker): Promise<void> {
    for (let i = 0; i < 8; i++) {
      let r;
      try {
        r = await t.tail.read();
      } catch (err) {
        log.warnOnce(`zcode-read:${t.key}`, `ZCode: rollout ${t.key} не читается (${errMsg(err)}).`);
        return;
      }
      if (this.stopped || !r) return; // удалённый файл исчезнет из списка при следующем опросе
      const live = t.inOffice;
      for (const line of r.lines) this.applyTurn(t, parseTurn(line), live);
      if (!r.more) break;
    }
    if (!t.title) await this.readTitle(t);
  }

  private applyTurn(t: SessionTracker, turn: TurnInfo | undefined, live: boolean): void {
    if (!turn) return;
    const office = this.opts.office;
    const id = turn.turnId ?? String(turn.startedAt);
    t.lastAt = Math.max(t.lastAt ?? 0, turn.completedAt ?? turn.startedAt);
    if (turn.model) t.model = turn.model;
    if (turn.usage) {
      t.stats.tokensIn = Math.max(t.stats.tokensIn, (turn.usage.inputTokens ?? 0) + (turn.usage.cacheReadTokens ?? 0));
      t.stats.tokensOut = Math.max(t.stats.tokensOut, turn.usage.outputTokens ?? 0);
    }
    // Новая инструкция: отдельная строка фида.
    if (turn.prompt) {
      const prompt = maskSecrets(turn.prompt);
      t.title ??= truncate(prompt, 80);
      this.recordMessage(t, { id: `${t.key}#${id}:prompt`, at: turn.startedAt, kind: 'prompt', icon: '💬', text: 'Инструкция · ' + truncate(prompt, 46), detail: truncate(prompt, 300) }, live);
    }
    const calls = turn.toolCalls;
    if (calls.length) {
      t.stats.toolCalls += calls.length;
      // Статус: вопрос пользователю — 'waiting', остальное — 'working'.
      const ask = calls.find((c) => c.name === 'AskUserQuestion');
      if (ask) {
        t.status = 'waiting';
        t.waitingFor = 'ответить на вопрос';
      } else {
        t.status = 'working';
        delete t.waitingFor;
      }
      calls.forEach((c, idx) => {
        const desc = describeTool(c.name, c.input);
        office.addActivity(t.key, { id: `${t.key}#${id}:${idx}`, at: turn.completedAt ?? turn.startedAt, ...desc }, true, { feed: live });
      });
    } else if (turn.text) {
      const text = maskSecrets(turn.text);
      t.status = 'idle';
      delete t.waitingFor;
      this.recordMessage(t, { id: `${t.key}#${id}:text`, at: turn.completedAt ?? turn.startedAt, kind: 'respond', icon: '💬', text: 'Отвечает · ' + truncate(text, 46), detail: truncate(text, 300) }, live);
    } else if (turn.reasoning) {
      t.status = 'working';
      delete t.waitingFor;
      office.addActivity(t.key, { id: `${t.key}#${id}:think`, at: turn.completedAt ?? turn.startedAt, kind: 'think', icon: '💭', text: 'Думает' }, true, { feed: live });
    } else {
      // Ход без текста и инструментов (служебный): просто держим статус.
      t.status = 'idle';
    }
    if (t.inOffice) {
      office.setStatus(t.key, t.status, t.waitingFor);
      this.applySummary(t);
    }
  }

  private recordMessage(t: SessionTracker, activity: Activity, live: boolean): void {
    if (t.inOffice) {
      this.opts.office.addActivity(t.key, activity, true, { feed: live });
    } else {
      t.pendingMessages.push(activity);
      if (t.pendingMessages.length > 200) t.pendingMessages.shift();
    }
  }

  /** Заголовок — первое пользовательское сообщение первой (полной) строки файла. */
  private async readTitle(t: SessionTracker): Promise<void> {
    try {
      const file = await open(t.path, 'r');
      try {
        const buf = Buffer.alloc(HEAD_BYTES);
        const { bytesRead: n } = await file.read(buf, 0, HEAD_BYTES, 0);
        if (this.stopped) return;
        const nl = buf.subarray(0, n).indexOf(0x0a);
        const line = (nl > 0 ? buf.subarray(0, nl) : buf.subarray(0, n)).toString('utf8');
        const turn = parseTurn(line);
        const prompt = turn?.prompt;
        if (prompt) {
          t.title = truncate(maskSecrets(prompt), 80);
          if (t.inOffice) {
            this.applySummary(t);
          }
        }
      } finally {
        await file.close();
      }
    } catch {
      // не прочиталось — заголовок появится из полной/дельта-строки позже
    }
  }

  private reconcile(t: SessionTracker, now: number): void {
    const office = this.opts.office;
    if (!t.inOffice && office.has(t.key)) t.inOffice = true; // вернулся в период грации
    if (!t.inOffice) {
      // cwd даёт дневной лог; первые 20 с ждём его, потом фолбэк-комната «ZCode» (лог протёрся).
      const cwd = this.cwdOf.get(t.sessionId) ?? (now - t.createdMs > 20_000 ? FALLBACK_CWD : undefined);
      if (!cwd) return;
      office.addMain({
        id: t.key,
        provider: 'zcode',
        account: 'zcode',
        sessionId: t.sessionId,
        cwd,
        role: MAIN_ROLE,
        startedAt: t.lastAt ?? t.mtimeMs,
        status: t.status,
        waitingFor: t.waitingFor,
      });
      t.inOffice = office.has(t.key);
      if (!t.inOffice) return;
      office.setStatus(t.key, t.status, t.waitingFor);
      this.applySummary(t);
    } else {
      // 'working' без новостей долго → 'idle' (умерший ход после сбоя).
      if (t.status === 'working' && now - Math.max(t.mtimeMs, t.lastAt ?? 0) > WORKING_QUIET_MS) {
        t.status = 'idle';
        delete t.waitingFor;
      }
      office.setStatus(t.key, t.status, t.waitingFor);
      this.applySummary(t);
    }
  }

  private leave(t: SessionTracker): void {
    if (!t.inOffice) return;
    this.opts.office.closeMain(t.key);
    t.inOffice = false;
  }

  private applySummary(t: SessionTracker): void {
    const summary: TranscriptSummary = { tasks: [], stats: { ...t.stats } };
    if (t.title) summary.title = t.title;
    if (t.model) summary.model = t.model;
    if (t.lastAt !== undefined) summary.lastAt = t.lastAt;
    this.opts.office.applyTranscript(t.key, summary);
  }

  // ---------------------------------------------------------------- субагенты

  private async pollSubs(now: number): Promise<void> {
    const office = this.opts.office;
    const agentsDir = join(this.dir, 'agents');
    let parents: string[] = [];
    try {
      parents = (await readdir(agentsDir, { withFileTypes: true })).filter((e) => e.isDirectory()).map((e) => e.name);
      this.watchDir(agentsDir);
    } catch {
      // папки нет — нечего делать
    }
    const seen = new Set<string>();
    for (const parent of parents) {
      if (this.stopped) return;
      const parentKey = `zcode:${parent}`;
      const parentDir = join(agentsDir, parent);
      if (!office.has(parentKey)) continue; // родитель не в офисе — субагенты не показываем
      let agents: string[] = [];
      try {
        agents = (await readdir(parentDir, { withFileTypes: true })).filter((e) => e.isDirectory() && e.name.startsWith('agent_')).map((e) => e.name);
      } catch {
        continue;
      }
      const count = this.sessions.get(parentKey)?.stats;
      if (count) count.subagents = Math.max(count.subagents, agents.length);
      for (const agent of agents) {
        const dir = join(parentDir, agent);
        const metaPath = join(dir, 'metadata.json');
        let raw: string;
        try {
          raw = await readFile(metaPath, 'utf8');
        } catch {
          raw = '';
        }
        if (this.stopped) return;
        if (!raw) continue;
        let meta: Record<string, unknown>;
        try {
          meta = JSON.parse(raw) as Record<string, unknown>;
        } catch {
          continue; // частичная запись — перечитаем в следующий цикл
        }
        const agentId = str(meta.agentId) ?? agent;
        const key = `${parentKey}:${agentId}`;
        seen.add(key);
        const status = str(meta.status) ?? 'running';
        const finished = status !== 'running' && status !== 'starting'
          || await access(join(dir, 'output.txt')).then(() => true, () => false);
        if (this.stopped) return;
        let s = this.subs.get(key);
        if (!s) {
          s = {
            key,
            parentKey,
            dir,
            role: safeText(str(meta.profileId) ?? str(rec(meta.profileSnapshot)?.name)) ?? SUB_ROLE,
            title: safeText(str(meta.description)),
            startedAt: ms(meta.createdAt) || now,
            inOffice: false,
            done: false,
          };
          this.subs.set(key, s);
        }
        if (finished) {
          if (s.inOffice && !s.done) office.completeSub(key);
          s.done = true;
          s.inOffice = false;
          continue;
        }
        if (s.done) {
          // metadata снова running (перезапуск агента) — вернём в офис.
          const added = office.addSub({ id: key, parentId: parentKey, sessionId: str(meta.childSessionId) ?? key, role: s.role, title: s.title, background: false, startedAt: s.startedAt });
          if (added) {
            s.done = false;
            s.inOffice = true;
          }
          continue;
        }
        if (!s.inOffice) {
          const added = office.addSub({ id: key, parentId: parentKey, sessionId: str(meta.childSessionId) ?? key, role: s.role, title: s.title, background: false, startedAt: s.startedAt });
          s.inOffice = added;
        }
      }
    }
    if (this.stopped) return;
    for (const [key, s] of [...this.subs]) {
      if (seen.has(key)) continue;
      if (s.inOffice && !s.done) office.completeSub(key);
      s.inOffice = false;
      s.done = true;
      this.subs.delete(key);
    }
  }

  // ---------------------------------------------------------------- логи (cwd и закрытия)

  /**
   * Факты дневных журналов (сегодня и вчера). Каждый журнал читается инкрементально: RolloutTail помнит
   * смещение и отдаёт только новые строки, поэтому не меняющийся журнал не перечитывается вовсе (P-0014).
   */
  private async refreshLogs(now: number): Promise<void> {
    if (now - this.logAt < LOG_REFRESH_MS) return;
    this.logAt = now;
    const logDir = join(this.dir, 'log');
    const days: string[] = [];
    try {
      const names = (await readdir(logDir)).filter((n) => /^zcode-\d{4}-\d{2}-\d{2}\.jsonl$/.test(n)).sort();
      days.push(...names.slice(-2)); // сегодня и вчера
      this.watchDir(logDir);
    } catch {
      return;
    }
    // журнал, вышедший из окна (позавчера), больше не нужен
    const keep = new Set(days.map((name) => join(logDir, name)));
    for (const path of [...this.logFiles.keys()]) if (!keep.has(path)) this.logFiles.delete(path);

    const cwdOf = new Map<string, string>();
    const closed = new Set<string>();
    const open = new Set<string>();
    const limits: ZcodeLimits = {};
    for (const name of days) {
      const path = join(logDir, name);
      let entry = this.logFiles.get(path);
      if (!entry) {
        entry = { tail: new RolloutTail(path, LOG_TAIL_BYTES), facts: emptyLogFacts() };
        this.logFiles.set(path, entry);
      }
      try {
        // дочитываем всё, что дописано с прошлого раза (хвост больше 48 МБ отдаётся порциями: `more`)
        for (;;) {
          const read = await entry.tail.read();
          if (!read || this.stopped) break;
          // журнал переписали или обрезали: прежние факты этого файла недействительны
          if (read.reset) entry.facts = emptyLogFacts();
          if (read.lines.length) await this.collectLogFacts(entry.facts, read.lines);
          if (!read.more) break;
        }
      } catch (err) {
        log.warnOnce('zcode-log:' + path, 'ZCode: не прочитан дневной журнал (' + errMsg(err) + ').');
        return;
      }
      if (this.stopped) return;
      for (const [id, cwd] of entry.facts.cwdOf) cwdOf.set(id, cwd);
      for (const id of entry.facts.open) open.add(id);
      for (const id of entry.facts.closed) closed.add(id);
      mergeLimits(limits, entry.facts.limits);
    }
    for (const id of open) closed.delete(id); // снова открылась — не закрыта
    this.cwdOf = cwdOf;
    this.closed = closed;
    this.limits = limits;
    this.pushUsage(this.now());
  }

  /** Разбирает новые строки журнала и пополняет факты файла (только нужные события). */
  private async collectLogFacts(facts: LogFacts, lines: string[]): Promise<void> {
    let count = 0;
    for (const line of lines) {
      if (++count % 512 === 0) {
        await yieldToServer();
        if (this.stopped) return;
      }
      // дешёвый префильтр: сутки лога — десятки МБ, разбираем только нужные события
      if (!line.includes('session_create.completed') && !line.includes('lifecycle_changed') && !line.includes('rate_limited') && !line.includes('"model.request.completed"')) continue;
      let ev: Record<string, unknown>;
      try {
        ev = JSON.parse(line) as Record<string, unknown>;
      } catch {
        continue;
      }
      const event = str(ev.event);
      const ctx = rec(ev.context);
      const at = ms(ev.timestamp);
      if (event === 'model.request.completed') {
        // успешный запрос модели: лимит этого момента не блокирует работу
        if (str(ev.status) === 'completed' && at) facts.limits.lastOkAt = Math.max(facts.limits.lastOkAt ?? 0, at);
        continue;
      }
      if (event === 'model.request.failed' || event === 'model.network.failed') {
        if (str(ctx?.reason) !== 'rate_limited') continue;
        const hit = parseZcodeLimitMessage(str(ctx?.statusMessage) ?? '');
        if (!hit || !at) continue;
        const prev = facts.limits[hit.window];
        if (!prev || at > prev.at) facts.limits[hit.window] = { at, resetsAt: hit.resetsAt, rawReset: hit.rawReset };
        continue;
      }
      const sessionId = str(ev.sessionId);
      if (!sessionId) continue;
      if (event === 'zcode_protocol.session_create.completed') {
        const wp = str(ctx?.workspacePath);
        if (wp) facts.cwdOf.set(sessionId, wp);
      } else if (event === 'zcode_protocol.session.lifecycle_changed') {
        const state = str(ctx?.state);
        if (state === 'stopping' || state === 'unloaded') facts.closed.add(sessionId);
        else if (state === 'starting' || state === 'ready') facts.open.add(sessionId);
      }
    }
  }

  /** Снимок лимитов → карточка аккаунта ZCode (не чаще раза в цикл лога; меняется только с новыми фактами). */
  private pushUsage(now: number): void {
    if (this.limits.lastOkAt === undefined && !this.limits.fiveHour && !this.limits.sevenDay) return;
    const usage = zcodeUsage(this.limits, now);
    const sig = JSON.stringify(usage);
    if (sig === this.usageSig) return;
    this.usageSig = sig;
    this.opts.accounts.setUsage('zcode', usage);
  }

  // ---------------------------------------------------------------- fs.watch

  private watchDir(dir: string): void {
    if (this.stopped || !this.useWatch || this.dirWatchers.has(dir)) return;
    try {
      const w = watch(dir, { persistent: false }, () => this.schedule());
      w.on('error', () => {
        w.close();
        this.dirWatchers.delete(dir);
      });
      this.dirWatchers.set(dir, w);
    } catch {
      // без watch — polling покрывает
    }
  }
}
