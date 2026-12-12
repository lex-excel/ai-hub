import { open, readdir, stat } from 'node:fs/promises';
import { join } from 'node:path';
import type { AgentStatus, Provider } from '../shared/types';
import type { Office } from './model/office';

const POLL_MS = 5_000;
const DSH_RECENT_MS = 30 * 60_000;
const DSH_WORKING_MS = 2 * 60_000;
const API_SIGNAL_MS = 60_000;
const API_RECENT_MS = 2 * 60_000;
const projectName = /^[\p{L}\p{N}_-][\p{L}\p{N}_. ()-]{0,79}$/u;
const modelName = /^[a-z0-9][-a-z0-9_.]{0,63}$/i;
const providers = { deepseek: 'DeepSeek', openai: 'Codex', zai: 'ZCode' } as const;
type ApiSource = keyof typeof providers;

export interface ObservedRun {
  provider: Provider;
  name: string;
  project: string;
  model?: string;
  mode?: 'api';
  startedAt: number;
  at: number;
  status: AgentStatus;
  title: string;
}

function record(raw: unknown): Record<string, unknown> | undefined {
  return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw as Record<string, unknown> : undefined;
}

function modelOf(raw: unknown): string | undefined {
  if (typeof raw === 'string' && modelName.test(raw)) return raw;
}

export function dshRun(raw: unknown, at: number, now: number): ObservedRun | undefined {
  if (at > now + POLL_MS || now - at >= DSH_RECENT_MS) return;
  const session = record(record(raw)?.record);
  const identity = record(session?.identity);
  const rows = record(session?.rows);
  const selection = record(record(record(rows?.modelSelection)?.val)?.lastUsed);
  const model = modelOf(selection?.model);
  if (!model || !/^deepseek(?:-|$)/i.test(model)) return;
  const cwd = identity?.cwd;
  const project = typeof cwd === 'string' ? cwd.split(/[\\/]+/).filter(Boolean).at(-1) : undefined;
  const boundary = record(record(rows?.turnBoundary)?.val);
  const hasOpenTurn = typeof boundary?.openTurnStartSeq === 'number';
  const freshTurn = hasOpenTurn && now - at < DSH_WORKING_MS;
  const startedAt = identity?.createdAt;
  return {
    provider: 'deepseek', name: 'DeepSeek', project: project && projectName.test(project) ? project : 'DeepSeek',
    model, mode: selection?.provider === 'deepseek' || selection?.provider === 'deepseek-api' ? 'api' : undefined,
    startedAt: typeof startedAt === 'number' && Number.isFinite(startedAt) && startedAt > 0 && startedAt <= at ? startedAt : at,
    at, status: freshTurn ? 'working' : hasOpenTurn ? 'offline' : 'idle',
    title: freshTurn ? 'DSH · Выполняет запрос' : hasOpenTurn ? 'DSH · Нет свежих событий' : 'DSH · Недавняя активность',
  };
}

export function apiRun(raw: unknown, now: number): ObservedRun | undefined {
  const event = record(raw);
  if (!event) return;
  const { provider, project, startedAt, at, phase } = event;
  if (typeof provider !== 'string' || !Object.hasOwn(providers, provider)
    || typeof project !== 'string' || !projectName.test(project)
    || typeof at !== 'number' || !Number.isSafeInteger(at) || at > now + POLL_MS
    || typeof startedAt !== 'number' || !Number.isSafeInteger(startedAt) || startedAt <= 0 || startedAt > at
    || (phase !== 'running' && phase !== 'done' && phase !== 'error')) return;
  const age = now - at;
  if (age >= (phase === 'running' ? API_SIGNAL_MS + API_RECENT_MS : API_RECENT_MS)) return;
  const stale = phase === 'running' && age >= API_SIGNAL_MS;
  const name = providers[provider as ApiSource];
  return {
    provider: provider === 'openai' ? 'codex' : provider === 'zai' ? 'zcode' : 'deepseek',
    name, project, startedAt, at, model: modelOf(event.model), mode: 'api',
    status: stale ? 'offline' : phase === 'running' ? 'working' : 'done',
    title: stale ? 'Нет сигнала от запуска' : phase === 'error' ? 'Запуск завершился с ошибкой'
      : phase === 'done' ? 'Запуск завершён' : 'Запуск выполняется',
  };
}

interface RunDirectory {
  path: string;
  prefix: string;
  filename: RegExp;
  recentMs: number;
  maxBytes: number;
  parse: (raw: unknown, at: number, now: number) => ObservedRun | undefined;
}

class RunDirectoryObserver {
  private visible = new Map<string, ObservedRun>();
  private cache = new Map<string, { mtime: number; size: number; data: unknown }>();
  private timer?: ReturnType<typeof setTimeout>;
  private stopped = false;

  constructor(private office: Office, private config: RunDirectory) {}

  async refresh(): Promise<void> {
    const now = Date.now();
    const { path, filename, prefix, recentMs, maxBytes, parse } = this.config;
    const next = new Map<string, ObservedRun>();
    const files = await readdir(path, { withFileTypes: true }).catch(() => []);
    for (const file of files) {
      if (this.stopped) return;
      if (!file.isFile() || !filename.test(file.name)) continue;
      const id = prefix + file.name.slice(0, -5);
      const fullPath = join(path, file.name);
      try {
        const { mtimeMs, size } = await stat(fullPath);
        if (now - mtimeMs >= recentMs || size > maxBytes) continue;
        const cached = this.cache.get(id);
        // Keep only the allowlisted values derived by the parser, never the original session JSON.
        let entry = cached?.mtime === mtimeMs && cached.size === size ? cached : undefined;
        if (!entry) {
          const handle = await open(fullPath, 'r');
          try {
            const buffer = Buffer.alloc(size + 1);
            const { bytesRead } = await handle.read(buffer);
            if (bytesRead !== size) continue;
            const raw: unknown = JSON.parse(buffer.toString('utf8', 0, bytesRead));
            entry = { mtime: mtimeMs, size, data: prefix === 'dsh:' ? dshFields(raw) : raw };
          } finally {
            await handle.close();
          }
          this.cache.set(id, entry);
        }
        const run = parse(entry.data, mtimeMs, now);
        if (run) next.set(id, run);
      } catch {
        // A snapshot may be replaced while it is being read. Keep its last valid state for this poll.
        const cached = this.cache.get(id);
        const run = cached && parse(cached.data, cached.mtime, now);
        if (run) next.set(id, run);
      }
    }
    if (this.stopped) return;
    for (const id of this.cache.keys()) if (!next.has(id)) this.cache.delete(id);
    for (const id of this.visible.keys()) if (!next.has(id)) this.office.closeMain(id);
    for (const [id, run] of next) this.show(id, run);
    this.visible = next;
  }

  private show(id: string, run: ObservedRun): void {
    const { office } = this;
    const label = id.startsWith('api:') ? run.name + ' API' : run.name;
    if (!this.visible.has(id)) {
      office.addMain({ id, displayName: run.provider === 'deepseek' ? undefined : label, provider: run.provider, account: label,
        sessionId: id, cwd: run.project, role: id.startsWith('dsh:') ? 'Сессия DSH' : 'Запуск через API',
        startedAt: run.startedAt, status: run.status, runMode: run.mode });
    }
    const agent = office.get(id);
    if (!agent) return;
    office.setStatus(id, run.status);
    office.applyTranscript(id, { title: run.title, model: run.model, tasks: [], stats: agent.stats, lastAt: run.at,
      runMode: run.mode ?? null });
    if (this.visible.get(id)?.title !== run.title) {
      office.addActivity(id, { id: id + ':' + run.at + ':' + run.title, at: run.at, text: run.title,
        kind: run.title === 'Запуск завершился с ошибкой' ? 'error' : run.status === 'done' ? 'done'
          : run.status === 'working' ? 'run' : 'other', icon: '•' }, true);
    }
  }

  start(): void {
    const poll = async () => {
      try {
        await this.refresh();
      } catch {
        // Polling a local source must not interrupt the office or its other sources.
      } finally {
        if (!this.stopped) this.timer = setTimeout(() => void poll(), POLL_MS).unref();
      }
    };
    void poll();
  }

  stop(): void {
    this.stopped = true;
    clearTimeout(this.timer);
  }
}

/** Strip private fields before putting a parsed snapshot in the polling cache. */
function dshFields(raw: unknown): unknown {
  const session = record(record(raw)?.record);
  const identity = record(session?.identity);
  const rows = record(session?.rows);
  const lastUsed = record(record(record(rows?.modelSelection)?.val)?.lastUsed);
  const boundary = record(record(rows?.turnBoundary)?.val);
  const cwd = typeof identity?.cwd === 'string' ? identity.cwd.split(/[\\/]+/).filter(Boolean).at(-1) : undefined;
  return { record: { identity: { cwd, createdAt: identity?.createdAt }, rows: {
    modelSelection: { val: { lastUsed: { provider: lastUsed?.provider, model: lastUsed?.model } } },
    turnBoundary: { val: { openTurnStartSeq: boundary?.openTurnStartSeq } },
  } } };
}

export function observeRuns(office: Office, apiDir: string, dshDir?: string): () => void {
  const observers = [new RunDirectoryObserver(office, { path: apiDir, prefix: 'api:',
    filename: /^[0-9a-f-]{36}\.json$/, recentMs: API_SIGNAL_MS + API_RECENT_MS, maxBytes: 2_048,
    parse: (raw, _at, now) => apiRun(raw, now) })];
  if (dshDir) observers.push(new RunDirectoryObserver(office, { path: dshDir, prefix: 'dsh:',
    filename: /^session-[a-z0-9_-]{1,128}\.json$/i, recentMs: DSH_RECENT_MS, maxBytes: 4 * 1024 * 1024,
    parse: dshRun }));
  for (const observer of observers) observer.start();
  return () => observers.forEach(observer => observer.stop());
}
