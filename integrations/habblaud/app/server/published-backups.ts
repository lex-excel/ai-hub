import {bounded} from './signal-io';
import {parseLocalBackup} from './local-backups';
import {copyEvidence} from './backup-run';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { AgentStatus } from '../shared/types';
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

export type BackupObservation = { status: AgentStatus; title:string; lastRun?:number; key:string; health?:string };

// Independent backup observer remains the owner of lock/health observation, never an avatar writer.
export function observePublishedBackups(path:string,cwd=process.env.HABBLAUD_AI_HUB??''):{ current:()=>BackupObservation; stop:()=>void } {
  const local=localBackupPath(cwd);
  let view:BackupObservation={status:'offline',title:'Резервные копии · нет данных',key:'backup:unknown'};
  let last:Snapshot|undefined;
  let problemSince:number|undefined=0;
  function refresh(){
    try{
    if(local){
      let previousRun;
      try{previousRun=parseLocalBackup(JSON.parse(bounded(cwd,['storage','backup-status.json'],262144)))}catch{}
      const health=localBackupView(previousRun);
      const observed=copyEvidence(cwd)??health;
      view={...observed,health:health.title,key:`backup:${observed.status}:${observed.lastRun??0}:${observed.title}`};
      return;
    }
    try{last=JSON.parse(readFileSync(path,'utf8'));}catch{/* prior snapshot is only usable while fresh */}
    const snapshot=last,now=Date.now();
    const heartbeat=snapshot?.heartbeat??0;
    const problem=now-(snapshot?.publishedAt??0)>=SNAPSHOT_STALE_MS?'pc':now-heartbeat>=HEARTBEAT_STALE_MS?'agent':null;
    if(!problem)problemSince=undefined;else if(problemSince===undefined)problemSince=now;
    const offline=!!problem&&problemSince!==undefined&&now-problemSince>=OFFLINE_AFTER_MS;
    const runs=[...(snapshot?.runs??[]),...readAgentsRuns(),...readFullRuns()].sort((a,b)=>b.started-a.started);
    const running=!problem&&runs.find(r=>r.status==='running'&&!r.finished&&r.started<=now&&now-r.started<120000);
    const latestDone=runs.filter(r=>r.status==='done'&&Number.isFinite(r.finished)).sort((a,b)=>(b.finished??0)-(a.finished??0))[0];
    const stale=!!latestDone&&now-(latestDone.finished??0)>STALE_BACKUP_MS;
    const status:AgentStatus=offline||problem?'offline':running?'working':stale||!latestDone?'waiting':'idle';
    const title=status==='working'?'Выполняется резервное копирование':status==='offline'?'Резервные копии · нет свежего сигнала':status==='waiting'?'Резервные копии · требуется проверка':'Резервные копии · успешная копия';
    const lastRun=running?running.started:latestDone?.finished;
    view={status,title,lastRun,key:`backup:${status}:${lastRun??0}`};
    }catch{view={status:'offline',title:'Резервные копии · нет данных',key:'backup:unknown'};}
  }
  refresh();const timer=setInterval(refresh,5000).unref();
  return {current:()=>view,stop:()=>clearInterval(timer)};
}
