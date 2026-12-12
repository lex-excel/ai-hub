import { JOURNAL_FEED_AGE_MS } from '../shared/activity-feed';
import { activeSchedule } from '../shared/office-schedule';
import { readFileSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { backupAgentId, readBackupHistory } from './published-backups';
import type { Office } from './model/office';

import { readHubProfiles, type HubProfile } from './ai-hub';

function journalProfiles(profiles?: HubProfile[]) {
  const cwd = process.env.HABBLAUD_AI_HUB;
  if (!cwd) return [];
  return (profiles ?? readHubProfiles(cwd)).flatMap(profile => {
    if (profile.source !== 'journal' || !profile.journal) return [];
    return [{ ...profile, journal: profile.journal, displayName: profile.name, cwd }];
  });
}
type JournalProfile = ReturnType<typeof journalProfiles>[number];

interface CuratorEvent {
  taskId: string;
  task: string;
  phase: 'start' | 'done' | 'error';
  at: number;
  summary?: string;
  messages?: { role: 'user' | 'assistant'; text: string }[];
  chatUrl?: string;
}

function parseLine(line: string): CuratorEvent | undefined {
  try {
    const event = JSON.parse(line) as CuratorEvent;
    if (typeof event.taskId === 'string' && typeof event.task === 'string'
      && ['start', 'done', 'error'].includes(event.phase) && Number.isFinite(event.at) && Math.abs(event.at) <= 8.64e15) return event;
  } catch {
    // A partial line will be retried on the next poll.
  }
}

export function observeCurator(office: Office, dataDir: string, profiles: HubProfile[],
    rooms: Record<HubProfile['room'], string>, codexAutomations: string): void {
  for (const profile of journalProfiles(profiles)) {
    observeProfile(office, dataDir, profile, rooms[profile.room], codexAutomations);
  }
}

export function isActiveCodexAutomation(toml: string): boolean {
  // Codex stores the schedule status at the top level. Stop before any multiline prompt.
  for (const line of toml.split(/\r?\n/)) {
    if (/^\s*(?:prompt\s*=|\[)/.test(line)) break;
    if (/^\s*status\s*=/.test(line)) return /^\s*status\s*=\s*"ACTIVE"\s*$/.test(line);
  }
  // The scheduler may place status after a multiline prompt.
  return /^\s*status\s*=\s*"ACTIVE"\s*$/m.test(toml.replace(/"""[\s\S]*?"""|\x27{3}[\s\S]*?\x27{3}/g, ''));
}

function observeProfile(office: Office, dataDir: string, profile: JournalProfile, roomId: string,
    codexAutomations: string): void {
  const { id, displayName, cwd, role } = profile;
  const journal = join(dataDir, profile.journal);
  let schedule = profile.codexAutomation ? undefined : profile.schedule;
  if (profile.codexAutomation) {
    const path = join(codexAutomations, profile.codexAutomation, 'automation.toml');
    const refreshSchedule = async () => {
      const active = await readFile(path, 'utf8').then(isActiveCodexAutomation, () => false);
      schedule = active ? profile.schedule : undefined;
      office.setSchedule(id, schedule);
      setTimeout(() => void refreshSchedule(), 15_000).unref();
    };
    void refreshSchedule();
  }
  office.addMain({
    id, displayName, account: 'office', sessionId: id,
    cwd, roomId, role, startedAt: 0, status: 'idle', journaled: true, hubProfile: true,
    schedule, scheduleUntil: profile.scheduleUntil,
  });
  const seen = new Set<string>();
  function refresh(): void {
    let events: CuratorEvent[] = [];
    try {
      events = readFileSync(journal, 'utf8').split(/\r?\n/).map(parseLine)
        .filter((event): event is CuratorEvent => event !== undefined);
      const cutoff = Date.now() - JOURNAL_FEED_AGE_MS;
      events = events.filter((event, index) => index >= events.length - 100 || event.at >= cutoff);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') {
        office.setStatus(id, 'offline');
        return;
      }
    }
    const lastByTask = new Map<string, CuratorEvent>();
    for (const event of events) {
      if (event.at >= (lastByTask.get(event.taskId)?.at ?? -Infinity)) lastByTask.set(event.taskId, event);
    }
    const latest = events.reduce<CuratorEvent | undefined>((last, event) =>
      !last || event.at >= last.at ? event : last, undefined);
    const active = [...lastByTask.values()].filter(event => event.phase === 'start')
      .sort((a, b) => b.at - a.at)[0];
    const now = Date.now();
    const stale = active && now - active.at > 2 * 60 * 60_000;
    office.setStatus(id, stale ? 'offline' : active ? 'working' : 'idle');
    const agent = office.get(id);
    if (!agent) return;
    let title = activeSchedule({ schedule, scheduleUntil: profile.scheduleUntil }, now) ? 'Ожидает следующего запуска или вызова' : 'Доступен по запросу';
    if (stale) title = 'Статус устарел · ' + active.task;
    else if (active) title = active.task;
    office.applyTranscript(id, { title, stats: agent.stats, tasks: [], lastAt: latest?.at });
    for (const event of events) {
      const key = event.taskId + ':' + event.phase;
      if (seen.has(key)) continue;
      seen.add(key);
      const result = event.phase === 'start' ? 'Начата' : event.phase === 'done' ? 'Завершена' : 'Ошибка';
      office.addActivity(id, {
        id: key, kind: event.phase === 'error' ? 'error' : 'other',
        icon: '📋', text: result + ' · ' + event.task, detail: event.summary, at: event.at,
      }, true, { feed: true });
    }
  }
  refresh();
  setInterval(refresh, 2_000).unref();
}

export function readWorkHistory(dataDir: string, id: string, offset: number) {
  if (id === backupAgentId) return readBackupHistory(join(dataDir, 'backups.json'), offset);
  const profile = journalProfiles().find(profile => profile.id === id);
  if (!profile) return;
  const tasks = new Map<string, {
    id: string; task: string; startedAt?: number; finishedAt?: number;
    status: 'start' | 'done' | 'error'; summary?: string; chatUrl?: string;
    messages: { role: 'user' | 'assistant'; text: string }[];
  }>();
  let journal: string;
  try {
    journal = readFileSync(join(dataDir, profile.journal), 'utf8');
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
    journal = '';
  }
  for (const line of journal.split(/\r?\n/)) {
    const event = parseLine(line);
    if (!event) continue;
    const task: NonNullable<ReturnType<typeof tasks.get>> = tasks.get(event.taskId) ?? {
      id: event.taskId, task: event.task, status: event.phase, messages: [],
    };
    tasks.set(event.taskId, task);
    if (event.phase === 'start') task.startedAt ??= event.at;
    else if (event.at >= (task.finishedAt ?? 0)) {
      task.finishedAt = event.at;
      task.status = event.phase;
      if (typeof event.summary === 'string') task.summary = event.summary;
    }
    if (Array.isArray(event.messages)) {
      for (const message of event.messages) {
        if (!message || !['user', 'assistant'].includes(message.role) || typeof message.text !== 'string') continue;
        if (!task.messages.some(saved => saved.role === message.role && saved.text === message.text)) {
          task.messages.push({ role: message.role, text: message.text });
        }
      }
    }
    if (typeof event.chatUrl === 'string' &&
        /^(?:codex:\/\/threads\/[\w-]+|https:\/\/chatgpt\.com\/(?:c|codex\/tasks)\/[\w-]+)$/.test(event.chatUrl)) {
      task.chatUrl = event.chatUrl;
    }
  }
  const ordered = [...tasks.values()].sort((a, b) =>
    (b.startedAt ?? b.finishedAt ?? 0) - (a.startedAt ?? a.finishedAt ?? 0));
  return { tasks: ordered.slice(offset, offset + 20), nextOffset: offset + 20 < ordered.length ? offset + 20 : null };
}
