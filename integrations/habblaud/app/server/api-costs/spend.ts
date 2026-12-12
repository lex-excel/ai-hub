// История расходов (united): сессии DeepSeek/DSH, Codex и ZCode из локальных журналов, с привязкой к задаче
// T-XXXX (если номер есть в названии сессии) или к проекту (папке). Деньги считаем только для API-биллинга
// DeepSeek (оценка по прайсу модели); Codex и ZCode идут по подписке — для них показываются токены.
// Ничего не отправляется наружу: только чтение файлов на этом компьютере.
import { createHash } from 'node:crypto';
import { open, readFile, readdir, stat } from 'node:fs/promises';
import type { Dirent } from 'node:fs';
import { basename, join } from 'node:path';
import type { ApiProvider, SpendEntry, SpendReport, SpendRow, SpendTotals } from '../../shared/types';
import { contentText, parseSessionMeta, promptText } from '../sources/codex/rollout';

/** Прайс за 1M токенов в USD (пиковые цены api-docs.deepseek.com, проверено 2026-11-15). */
export interface TokenPrice {
  /** Вход без кэша. */
  miss: number;
  /** Вход из кэша. */
  hit: number;
  /** Выход. */
  output: number;
}

export const DEEPSEEK_PRICES: Record<string, TokenPrice> = {
  'deepseek-flash': { miss: 0.3, hit: 0.006, output: 1.2 },
  'deepseek-chat': { miss: 0.3, hit: 0.006, output: 1.2 },
  'deepseek-reasoner': { miss: 0.3, hit: 0.006, output: 1.2 },
  'deepseek-v4-pro': { miss: 1.32, hit: 0.044, output: 3.96 },
  'deepseek-pro': { miss: 1.32, hit: 0.044, output: 3.96 },
};

/** Модель из названия (срезаем суффиксы вида `-1017`, `-api`, `:online`), чтобы найти прайс. */
export function priceOf(model: string | undefined): TokenPrice | undefined {
  const name = (model ?? '').toLowerCase().replace(/[:@].*$/, '').replace(/-\d{4}$/, '');
  return DEEPSEEK_PRICES[name];
}

/** Оценка стоимости сессии DeepSeek в USD; undefined, если модели нет в прайсе. */
export function deepSeekCost(t: { uncachedIn: number; cacheRead: number; out: number }, model: string | undefined): number | undefined {
  const p = priceOf(model);
  if (!p) return undefined;
  const cost = (t.uncachedIn / 1e6) * p.miss + (t.cacheRead / 1e6) * p.hit + (t.out / 1e6) * p.output;
  return Math.round(cost * 10_000) / 10_000;
}

// ------------------------------------------------------------------ группировка

/** Одна строка на задачу (приоритет), иначе на проект, иначе на сессию. */
export function groupSpend(entries: readonly SpendEntry[], taskTitles: ReadonlyMap<string, string> = new Map()): { rows: SpendRow[]; totals: SpendTotals } {
  const rows = new Map<string, SpendRow>();
  const tasks = new Set<string>();
  let cost: number | undefined;
  for (const e of entries) {
    const key = e.taskId ? `task:${e.taskId}` : e.project ? `project:${e.project}`
      : `session:${createHash('sha256').update(`${e.source}:${e.id}`).digest('hex')}`;
    let row = rows.get(key);
    if (!row) {
      const title = e.taskId ? taskTitles.get(e.taskId) : undefined;
      row = {
        key,
        label: e.taskId ? [e.taskId, title].filter(Boolean).join(' · ') : e.project ?? 'Сессия',
        tokensIn: 0,
        tokensOut: 0,
        sessions: 0,
        at: e.at,
      };
      if (e.taskId) row.taskId = e.taskId;
      if (e.project) row.project = e.project;
      if (title) row.title = title;
      rows.set(key, row);
    }
    row.tokensIn += e.tokensIn;
    row.tokensOut += e.tokensOut;
    row.sessions += 1;
    row.at = Math.max(row.at, e.at);
    if (e.costUSD !== undefined) {
      row.costUSD = (row.costUSD ?? 0) + e.costUSD;
      cost = (cost ?? 0) + e.costUSD;
    }
    if (e.taskId) tasks.add(e.taskId);
  }
  for (const row of rows.values()) {
    if (row.costUSD !== undefined) row.costUSD = Math.round(row.costUSD * 100) / 100;
  }
  const list = [...rows.values()].sort((a, b) => {
    const byCost = (b.costUSD ?? 0) - (a.costUSD ?? 0);
    if (byCost) return byCost;
    return b.tokensIn + b.tokensOut - (a.tokensIn + a.tokensOut);
  });
  const totals: SpendTotals = {
    tokensIn: list.reduce((n, r) => n + r.tokensIn, 0),
    tokensOut: list.reduce((n, r) => n + r.tokensOut, 0),
    sessions: list.reduce((n, r) => n + r.sessions, 0),
    tasks: tasks.size,
  };
  if (cost !== undefined) totals.costUSD = Math.round(cost * 100) / 100;
  return { rows: list, totals };
}

// ------------------------------------------------------------------ DSH (DeepSeek)

function rec(v: unknown): Record<string, unknown> | undefined {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : undefined;
}

function num(v: unknown): number | undefined {
  return typeof v === 'number' && Number.isFinite(v) ? v : undefined;
}

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v.trim() ? v.trim() : undefined;
}

/** cwd → имя проекта: последняя папка пути (для UNC и обычных путей). */
export function projectOf(cwd: string | undefined): string | undefined {
  if (!cwd) return undefined;
  const clean = cwd.replace(/[\\/]+$/, '');
  const name = basename(clean);
  return name || undefined;
}

/** Номер задачи из названия сессии (T-0015) — привязка строки истории расходов. */
export function taskIdOf(title: string | undefined): string | undefined {
  return title ? /\bT-\d{4}\b/.exec(title)?.[0] : undefined;
}

/** Сессия DeepSeek/DSH из снимка `~/.dsh/storages/session_projcache/sessions/*.json`. */
export function parseDshSession(raw: unknown, id: string, fallbackAt: number): SpendEntry | undefined {
  const record = rec(rec(raw)?.record);
  const identity = rec(record?.identity);
  const rows = rec(record?.rows);
  const totals = rec(rec(rows?.tokenUsage)?.val);
  const usage = rec(totals?.totals);
  const uncachedIn = num(usage?.uncachedInputTokens) ?? 0;
  const cacheRead = num(usage?.cacheReadTokens) ?? 0;
  const out = num(usage?.outputTokens) ?? 0;
  if (uncachedIn + cacheRead + out <= 0) return undefined;
  const title = str(rec(rows?.title)?.val);
  const cwd = str(identity?.cwd);
  const last = rec(rec(rows?.modelSelection)?.val);
  const model = str(rec(last?.lastUsed)?.model);
  const at = num(identity?.createdAt) ?? fallbackAt;
  const entry: SpendEntry = {
    id,
    source: 'deepseek',
    tokensIn: uncachedIn + cacheRead,
    tokensOut: out,
    at,
  };
  const project = projectOf(cwd);
  if (project) entry.project = project;
  const taskId = taskIdOf(title);
  if (taskId) entry.taskId = taskId;
  if (model) entry.model = model;
  if (cacheRead) entry.cacheRead = cacheRead;
  const cost = deepSeekCost({ uncachedIn, cacheRead, out }, model);
  if (cost !== undefined) entry.costUSD = cost;
  return entry;
}

async function readDsh(dir: string, cutoff: number): Promise<SpendEntry[]> {
  let names: string[];
  try {
    names = (await readdir(dir)).filter((n) => n.startsWith('session-') && n.endsWith('.json'));
  } catch {
    return [];
  }
  const out: SpendEntry[] = [];
  for (const name of names) {
    const path = join(dir, name);
    let mtimeMs: number;
    try {
      mtimeMs = (await stat(path)).mtimeMs;
    } catch {
      continue;
    }
    if (mtimeMs < cutoff) continue;
    try {
      const entry = parseDshSession(JSON.parse(await readFile(path, 'utf8')), name.replace(/^session-/, '').replace(/\.json$/, ''), mtimeMs);
      if (entry) out.push(entry);
    } catch {
      // частичный или чужой файл — пропускаем
    }
  }
  return out;
}

// ------------------------------------------------------------------ Codex

const HEAD_BYTES = 96 * 1024;
const TAIL_BYTES = 128 * 1024;

async function readHead(path: string, bytes: number): Promise<string> {
  const f = await open(path, 'r');
  try {
    const buf = Buffer.alloc(bytes);
    const { bytesRead } = await f.read(buf, 0, bytes, 0);
    return buf.subarray(0, bytesRead).toString('utf8');
  } finally {
    await f.close();
  }
}

async function readTail(path: string, bytes: number): Promise<string> {
  const f = await open(path, 'r');
  try {
    const { size } = await f.stat();
    const start = Math.max(0, size - bytes);
    const buf = Buffer.alloc(size - start);
    let offset = 0;
    while (offset < buf.length) {
      const { bytesRead } = await f.read(buf, offset, buf.length - offset, start + offset);
      if (!bytesRead) break;
      offset += bytesRead;
    }
    return buf.toString('utf8', 0, offset);
  } finally {
    await f.close();
  }
}

/** Строки файла, обрезанные по границам (первая/последняя могут быть неполными). */
function linesOf(text: string): string[] {
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  return lines;
}

/** Сессии Codex: заголовок и cwd из головы rollout, итоговые токены — из последнего token_count. */
async function readCodex(dirs: readonly string[], cutoff: number): Promise<SpendEntry[]> {
  const files: Array<{ path: string; mtimeMs: number }> = [];
  const walk = async (dir: string): Promise<void> => {
    let entries: Dirent[];
    try {
      entries = await readdir(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      const p = join(dir, e.name);
      if (e.isDirectory()) await walk(p);
      else if (e.name.startsWith('rollout-') && e.name.endsWith('.jsonl')) {
        try {
          const st = await stat(p);
          if (st.mtimeMs >= cutoff) files.push({ path: p, mtimeMs: st.mtimeMs });
        } catch {
          // исчез между readdir и stat
        }
      }
    }
  };
  // Имена сессий Codex: session_index.jsonl (thread id → thread_name) заполняет сам Codex.
  const titles = new Map<string, string>();
  for (const dir of dirs) {
    try {
      for (const line of (await readFile(join(dir, 'session_index.jsonl'), 'utf8')).split(/\r?\n/)) {
        if (!line.trim()) continue;
        try {
          const o = JSON.parse(line) as Record<string, unknown>;
          const id = str(o.id);
          const name = str(o.thread_name);
          if (id && name) titles.set(id, name);
        } catch {
          // битая строка индекса
        }
      }
    } catch {
      // индекса нет — останутся названия из головы rollout
    }
  }
  for (const dir of dirs) await walk(join(dir, 'sessions'));
  files.sort((a, b) => b.mtimeMs - a.mtimeMs);
  const out: SpendEntry[] = [];
  for (const file of files.slice(0, 400)) {
    let head: string;
    let tail: string;
    try {
      head = await readHead(file.path, HEAD_BYTES);
      tail = await readTail(file.path, TAIL_BYTES);
    } catch {
      continue;
    }
    let meta: ReturnType<typeof parseSessionMeta> | undefined;
    let title: string | undefined;
    for (const line of linesOf(head)) {
      let j: Record<string, unknown>;
      try {
        j = JSON.parse(line) as Record<string, unknown>;
      } catch {
        continue;
      }
      const payload = rec(j.payload);
      if (!meta && j.type === 'session_meta' && payload) meta = parseSessionMeta(payload, file.mtimeMs);
      if (title) continue;
      const type = str(payload?.type);
      if (j.type === 'event_msg' && type === 'item_completed') {
        const item = rec(payload?.item);
        if (str(item?.type) === 'UserMessage') {
          const text = promptText(contentText(item?.content).text);
          if (text) title = text.split(/\r?\n/, 1)[0].slice(0, 160);
        }
      } else if (j.type === 'event_msg' && type === 'user_message') {
        const text = promptText(str(payload?.message) ?? '');
        if (text) title = text.split(/\r?\n/, 1)[0].slice(0, 160);
      }
    }
    if (meta?.internal) continue;
    const threadId = meta?.threadId ?? /-([0-9a-f-]{36})\.jsonl$/.exec(file.path)?.[1];
    const sessionTitle = (threadId ? titles.get(threadId) : undefined) ?? title;
    let tin = 0;
    let tout = 0;
    let model: string | undefined;
    for (const line of linesOf(tail).reverse()) {
      if (!line.includes('total_token_usage')) {
        if (!model && line.includes('"model"')) {
          const m = /"model":"([^"]+)"/.exec(line);
          if (m) model = m[1];
        }
        continue;
      }
      try {
        const j = JSON.parse(line) as Record<string, unknown>;
        const info = rec(rec(j.payload)?.info);
        const total = rec(info?.total_token_usage);
        tin = num(total?.input_tokens) ?? 0;
        tout = num(total?.output_tokens) ?? 0;
        break;
      } catch {
        continue;
      }
    }
    if (tin + tout <= 0) continue;
    const entry: SpendEntry = { id: file.path, source: 'codex', tokensIn: tin, tokensOut: tout, at: meta?.startedAt ?? file.mtimeMs };
    const project = projectOf(meta?.cwd);
    if (project) entry.project = project;
    const taskId = taskIdOf(sessionTitle);
    if (taskId) entry.taskId = taskId;
    if (model) entry.model = model;
    out.push(entry);
  }
  return out;
}

// ------------------------------------------------------------------ ZCode

/** Первая настоящая инструкция из request.messages строки model-io. */
function zcodePrompt(messages: unknown): string | undefined {
  if (!Array.isArray(messages)) return undefined;
  for (const raw of messages) {
    const m = rec(raw);
    if (!m || m.role !== 'user') continue;
    let text = '';
    if (typeof m.content === 'string') text = m.content;
    else if (Array.isArray(m.content)) {
      for (const part of m.content) {
        const p = rec(part);
        if (p?.type === 'text' && typeof p.text === 'string') text += p.text;
      }
    }
    const clean = text.replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, ' ').trim();
    if (clean) return clean.split(/\r?\n/, 1)[0].slice(0, 160);
  }
  return undefined;
}

/** Токены одного хода ZCode: в usage лежат input_tokens/output_tokens/cache_read_input_tokens. */
function zcodeUsage(line: string): { input: number; out: number; cacheRead: number } | undefined {
  const m = /"usage":\{([^}]*)\}/.exec(line);
  if (!m) return undefined;
  const body = m[1];
  const field = (name: string): number => {
    const f = new RegExp(`"${name}":(\\d+)`).exec(body);
    return f ? Number(f[1]) : 0;
  };
  const input = field('input_tokens');
  const out = field('output_tokens');
  const cacheRead = field('cache_read_input_tokens');
  return input + out + cacheRead > 0 ? { input, out, cacheRead } : undefined;
}

async function readZcode(home: string, cutoff: number, pathOf: (sessionId: string) => string | undefined): Promise<SpendEntry[]> {
  const dir = join(home, 'rollout');
  let names: string[];
  try {
    names = (await readdir(dir)).filter((n) => /^model-io-sess_.+\.jsonl$/.test(n) && !n.includes('sess_subagent_'));
  } catch {
    return [];
  }
  const out: SpendEntry[] = [];
  for (const name of names) {
    const path = join(dir, name);
    let mtimeMs: number;
    try {
      mtimeMs = (await stat(path)).mtimeMs;
    } catch {
      continue;
    }
    if (mtimeMs < cutoff) continue;
    let text: string;
    try {
      text = await readFile(path, 'utf8');
    } catch {
      continue;
    }
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    if (!lines.length) continue;
    let first: Record<string, unknown> | undefined;
    try {
      first = rec(JSON.parse(lines[0]));
    } catch {
      first = undefined;
    }
    const title = first ? zcodePrompt(rec(first.request)?.messages) : undefined;
    let input = 0;
    let outp = 0;
    let cacheRead = 0;
    for (const line of lines) {
      const u = zcodeUsage(line);
      if (!u) continue;
      input += u.input;
      outp += u.out;
      cacheRead += u.cacheRead;
    }
    if (input + outp + cacheRead <= 0) continue;
    const sessionId = str(first?.sessionId) ?? /^model-io-(.+)\.jsonl$/.exec(name)?.[1];
    const project = projectOf(sessionId ? pathOf(sessionId) : undefined);
    const entry: SpendEntry = {
      id: sessionId ?? path,
      source: 'zcode',
      tokensIn: input + cacheRead,
      tokensOut: outp,
      at: mtimeMs,
    };
    if (project) entry.project = project;
    const taskId = taskIdOf(title);
    if (taskId) entry.taskId = taskId;
    const model = str(rec(first?.model)?.modelId);
    if (model) entry.model = model;
    if (cacheRead) entry.cacheRead = cacheRead;
    out.push(entry);
  }
  return out;
}

// ------------------------------------------------------------------ отчёт

export interface SpendOptions {
  /** Каталог снимков сессий DSH (DeepSeek). */
  dshDir?: string;
  /** Папки CODEX_HOME (в каждой — sessions/). */
  codexDirs: readonly string[];
  /** Данные ZCode и карта sessionId → cwd из источника офиса. */
  zcode?: { home: string; pathOf: (sessionId: string) => string | undefined };
  now: () => number;
}

/** Сессии провайдера за период, уже привязанные к задачам и проектам. */
export async function collectSpend(provider: ApiProvider, days: number, o: SpendOptions): Promise<SpendEntry[]> {
  const cutoff = o.now() - days * 86_400_000;
  if (provider === 'deepseek') return o.dshDir ? readDsh(o.dshDir, cutoff) : [];
  if (provider === 'openai') return readCodex(o.codexDirs, cutoff);
  return o.zcode ? readZcode(o.zcode.home, cutoff, o.zcode.pathOf) : [];
}

/** Отчёт по провайдеру: строки по задачам/проектам и итоги. */
export async function buildReport(
  provider: ApiProvider,
  days: number,
  o: SpendOptions,
  billing: 'api' | 'plan',
  taskTitles: ReadonlyMap<string, string> = new Map(),
): Promise<SpendReport> {
  const entries = await collectSpend(provider, days, o);
  const { rows, totals } = groupSpend(entries, taskTitles);
  // Для раскрытия строки в истории: не больше 400 сессий, самые дорогие первыми.
  const sorted = [...entries].sort((a, b) => (b.costUSD ?? 0) - (a.costUSD ?? 0) || b.at - a.at).slice(0, 400);
  return { provider, days, billing, rows, totals, entries: sorted, updatedAt: o.now() };
}
