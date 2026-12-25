import {bounded} from './signal-io';
import {parseLocalBackup} from './local-backups';
import {copyEvidence} from './backup-run';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { HubProfile } from './ai-hub';
import type { Office } from './model/office';
import { localBackupPath, localBackupView, readLocalBackup } from './local-backups';

interface Run { id: string; kind: string; status: string; started: number; finished?: number }
interface Snapshot { publishedAt: number; heartbeat?: number; runs: Run[] }
export const backupAgentId = 'backup';
const stages: Record<string, string> = { running: 'Копирование', done: 'Успешно', error: 'Ошибка', cancelled: 'Отменено' };

function readAgentsRuns(): Run[] {
  const root = process.env.HABBLAUD_AGENTS_BACKUPS;
  if (!root) return [];
  let folders: string[];
  try { folders = readdirSync(root); } catch { return []; }
  return folders.filter(folder => /^\d{4}-\d{2}-\d{2}_\d{6}_\d{3}$/.test(folder)).flatMap(folder => {
    try {
      const run = JSON.parse(readFileSync(join(root, folder, '_backup.json'), 'utf8')) as Run;
      return run.id === 'agents-' + folder && run.kind === 'agents' && run.status === 'done' &&
        Number.isFinite(run.started) && Number.isFinite(run.finished) ? [run] : [];
    } catch { return []; }
  });
}

function readFullRuns(): Run[] {
  const root = process.env.HABBLAUD_FULL_BACKUPS;
  if (!root) return [];
  let folders: string[];
  try { folders = readdirSync(root); } catch { return []; }
  return folders.filter(folder => /^\d{4}-\d{2}-\d{2}_\d{6}_\d{3}$/.test(folder)).flatMap(folder => {
    try {
      const run = JSON.parse(readFileSync(join(root, folder, '_backup.json'), 'utf8')) as Run;
      return run.id === 'full-' + folder && run.kind === 'full' && run.status === 'done' &&
        Number.isFinite(run.started) && Number.isFinite(run.finished) ? [run] : [];
    } catch { return []; }
  });
}

function runTitle(run: Run): string {
  if (run.kind === 'full') return 'Полный комплект · AI-Hub + Harness + офис';
  if (run.kind === 'agents') return 'Agents · Habblaud';
  return (run.kind === 'sql' ? 'SQL-бэкапы' : 'Проекты') + ' №' + run.id;
}

export function readBackupHistory(path: string, offset: number) {
  const local = localBackupPath(process.env.HABBLAUD_AI_HUB);
  if (local) {
    const result = readLocalBackup(local);
    const finishedAt = result?.lastRun;
    return {
      tasks: finishedAt && offset === 0 ? [{
        id: 'local-backup-' + finishedAt, task: 'Локальные копии · последний запуск',
        startedAt: undefined, finishedAt,
        status: result.result === 'ok' ? 'done' : 'error',
        summary: localBackupView(result).title, messages: [],
      }] : [],
      nextOffset: null,
    };
  }
  let runs: Run[];
  try {
    runs = (JSON.parse(readFileSync(path, 'utf8')) as Snapshot).runs;
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
    runs = [];
  }
  const ordered = [...runs, ...readAgentsRuns(), ...readFullRuns()].filter(run => Number.isFinite(run.started)).sort((a, b) => b.started - a.started);
  const tasks = ordered.slice(offset, offset + 20).map(run => ({
    id: String(run.id),
    task: runTitle(run),
    startedAt: run.started,
    finishedAt: run.finished,
    status: run.status === 'running' ? 'start' : run.status === 'done' ? 'done' : run.status === 'error' ? 'error' : undefined,
    summary: stages[run.status] ?? run.status,
    messages: [],
  }));
  return { tasks, nextOffset: offset + 20 < ordered.length ? offset + 20 : null };
}

// Снимок пишет задача планировщика на рабочий ПК раз в минуту, сигнал агента — не реже чем раз в 60 с.
// Запас в три пропуска и задержка перехода не дают карточке мерцать из-за одного сбоя чтения или запуска.
const SNAPSHOT_STALE_MS = 180_000;
const HEARTBEAT_STALE_MS = 300_000;
const OFFLINE_AFTER_MS = 90_000;
// Последняя успешная копия старше 36 часов — карточка предупреждает, как прежняя роль Backup.
const STALE_BACKUP_MS = 36 * 3_600_000;

export function observePublishedBackups(office: Office, path: string, cwd = process.env.HABBLAUD_AI_HUB ?? '', profile?: HubProfile, roomId?: string): void {
  const id = backupAgentId;
  const local = localBackupPath(cwd);
  office.addMain({ id, displayName: profile?.name ?? 'Бэкапы', account: 'office', sessionId: id,
    cwd, roomId, role: profile?.role ?? 'Резервное копирование', startedAt: 0, status: 'offline',
    journaled: true, hubProfile: true, schedule: local ? undefined : profile?.schedule });
  const seen = new Set<string>();
  let previous = '';
  let last: Snapshot | undefined;
  let problemSince: number | undefined = 0;  // первое состояние применяется сразу
  function refresh() {
    if (local) {
      let previousRun;
      try{previousRun=parseLocalBackup(JSON.parse(bounded(cwd,['storage','backup-status.json'],262144)))}catch{}
      const view = copyEvidence(cwd) ?? localBackupView(previousRun);
      office.setStatus(id, view.status, view.status === 'waiting' ? view.title : undefined);
      const agent = office.get(id);
      if (!agent) return;
      office.applyTranscript(id, { title: view.title, stats: agent.stats, tasks: [], lastAt: view.lastRun });
      if (view.title !== previous) {
        previous = view.title;
        office.addActivity(id, { id: 'local-backup-state-' + Date.now(), kind: 'other', icon: '💾',
          text: view.title, at: Date.now() }, true, { feed: true });
      }
      return;
    }
    try { last = JSON.parse(readFileSync(path, 'utf8')); } catch { /* файл не читается — решаем по последнему удачному снимку */ }
    const snapshot = last;
    const now = Date.now();
    const runs = [...(snapshot?.runs ?? []), ...readAgentsRuns(), ...readFullRuns()].sort((a, b) => b.started - a.started);
    const heartbeat = snapshot?.heartbeat ?? 0;
    const signal = heartbeat ? new Date(heartbeat).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow' }) : '';
    // задача публикации молчит — ПК выключен или спит; она пишет, а агент не сигналит — агент не запущен
    const problem = now - (snapshot?.publishedAt ?? 0) >= SNAPSHOT_STALE_MS ? 'pc'
      : now - heartbeat >= HEARTBEAT_STALE_MS ? 'agent' : null;
    if (!problem) problemSince = undefined;
    else if (problemSince === undefined) problemSince = now;
    const offline = !!problem && problemSince !== undefined && now - problemSince >= OFFLINE_AFTER_MS;
    const running = !problem && runs.find(run => run.status === 'running' && !run.finished && run.started<=now && now-run.started<120000);
    const latestDone = runs
      .filter(run => run.status === 'done' && Number.isFinite(run.finished))
      .sort((left, right) => (right.finished ?? 0) - (left.finished ?? 0))[0];
    const stale = !!latestDone && now - (latestDone.finished ?? 0) > STALE_BACKUP_MS;
    const staleTitle = latestDone
      ? `Резервные копии · ${Math.round((now - (latestDone.finished ?? 0)) / 3_600_000)} ч назад`
      : 'Резервные копии · нет данных';
    const status = offline ? 'offline' : running ? 'working' : stale ? 'waiting' : 'idle';
    const title = !offline ? (running ? 'Копирование · №' + running.id : stale ? staleTitle : 'На связи · задач нет')
      : problem === 'pc' ? 'Нет свежего снимка рабочего контура' + (signal ? ' · снимок ' + signal : '')
      : 'Агент бэкапов не на связи · последний сигнал ' + (signal || 'неизвестно');
    office.setStatus(id, status);
    const agent = office.get(id);
    if (!agent) return;
    office.applyTranscript(id, { title, stats: agent.stats, tasks: [], lastAt: heartbeat || undefined });
    for (const run of [...runs].reverse()) {
      const key = run.id + ':' + run.status;
      if (seen.has(key)) continue;
      seen.add(key);
      const text = runTitle(run) + ' · ' + (stages[run.status] ?? run.status);
      office.addActivity(id, { id: key, kind: run.status === 'error' ? 'error' : 'other', icon: '💾',
        text, at: run.finished ?? run.started, durationMs: run.finished ? run.finished - run.started : undefined }, false, { feed: true });
    }
    if (title !== previous) {
      previous = title;
      office.addActivity(id, { id: 'backup-state-' + Date.now(), kind: 'other', icon: '💾', text: title,
        at: Date.now(), detail: signal ? 'Последний сигнал: ' + signal : undefined }, true, { feed: true });
    }
  }
  refresh();
  setInterval(refresh, 5_000).unref();
}
