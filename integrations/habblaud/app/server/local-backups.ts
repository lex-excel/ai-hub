import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { AgentStatus } from '../shared/types';

type LocalRun = { result: string; lastRun?: number; lastOk?: number };
const staleAfter = 40 * 60 * 60 * 1000; // config/autotasks.yaml: backup.max_age_hours
const dateFormat = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'Europe/Moscow', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
});

export function localBackupPath(hub: string | undefined) {
  return process.env.HABBLAUD_BACKUP_MODE === 'local' && hub ? join(hub, 'storage', 'backup-status.json') : undefined;
}

export function parseLocalBackup(value: unknown): LocalRun | undefined {
  if (!value || typeof value !== 'object') return;
  const data = value as Record<string, unknown>;
  if (typeof data.last_result !== 'string' || !data.last_result) return;
  const timestamp = (input: unknown) => {
    const parsed = typeof input === 'string' ? Date.parse(input) : NaN;
    return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
  };
  return { result: data.last_result, lastRun: timestamp(data.last_run), lastOk: timestamp(data.last_ok) };
}

export function readLocalBackup(path: string): LocalRun | undefined {
  try { return parseLocalBackup(JSON.parse(readFileSync(path, 'utf8'))); }
  catch { return undefined; }
}

export function localBackupView(run: LocalRun | undefined, now = Date.now()): {
  status: AgentStatus; title: string; lastRun?: number;
} {
  if (!run?.lastRun || run.lastRun > now + 5 * 60_000) {
    return { status: 'offline', title: 'Локальные копии · отчёт недоступен' };
  }
  const { lastRun } = run;
  const when = dateFormat.format(lastRun);
  if (run.result !== 'ok') {
    return { status: 'waiting', title: 'Локальные копии · последний запуск требует проверки · ' + when, lastRun };
  }
  if (!run.lastOk || run.lastOk > now + 5 * 60_000) {
    return { status: 'waiting', title: 'Локальные копии · успех не подтверждён отчётом', lastRun };
  }
  if (now - run.lastOk > staleAfter) {
    return { status: 'waiting', title: 'Локальные копии · нет успешного запуска за 40 ч', lastRun };
  }
  return { status: 'idle', title: 'Локальные копии · последний запуск успешен · ' + when, lastRun };
}
