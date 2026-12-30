import { roleState } from './role-state';
import { executionSnapshot, summarizeExecution, dotAttributions, type DotAttribution } from './role-execution';
import {bounded} from './signal-io';
import { appendFileSync, mkdirSync, readFileSync, type Stats } from 'node:fs';
import { open, readdir, readFile, stat, lstat } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import type { ActivityKind, AgentStatus, HubTaskWorkflow } from '../shared/types';
import type { Office } from './model/office';
import type { BackupObservation } from './published-backups';

const assignees = {
  unassigned: 'Без исполнителя',
  codex: 'Codex',
  claude: 'Claude',
  opencode: 'OpenCode',
  zcode: 'ZCode',
  local: 'Локальный агент',
  hermes: 'Hermes (архив)',
} as const;

const stages = {
  RUNNING: { text: 'В работе', state: 'working' },
  REVIEW: { text: 'На проверке', state: 'waiting' },
  WAITING_APPROVAL: { text: 'Ждёт согласования', state: 'waiting' },
  BLOCKED: { text: 'Заблокирована', state: 'waiting' },
  DEFERRED: { text: 'Отложена', state: 'idle' },
  QUEUED: { text: 'В очереди', state: 'idle' },
  PLANNING: { text: 'Планирование', state: 'idle' },
  COMPLETED: { text: 'Завершена', state: 'idle' },
  FAILED: { text: 'Ошибка', state: 'waiting' },
  CANCELLED: { text: 'Отменена', state: 'idle' },
  UNKNOWN: { text: 'Неизвестный статус', state: 'waiting' },
} as const;

type Assignee = keyof typeof assignees;
type Stage = keyof typeof stages;
interface HubTask { id: string; assignee: Assignee; stage: Stage; title?: string; eventWait?: boolean; dot?: DotAttribution }

// Workflow is not execution telemetry. Do not disclose a wait reason from a card.
function dotLabel(task:HubTask):string|undefined {
  return task.stage==='RUNNING'&&!task.eventWait&&task.dot ? (task.dot==='fresh'?'Dot':'Dot · статус сохранён') : undefined;
}
export function taskWorkflow(task: HubTask): {text:string; state:AgentStatus; workflow:HubTaskWorkflow} {
  if(task.stage==='RUNNING') return task.eventWait ? {text:'В ожидании · событие',state:'idle',workflow:'waiting'} : {text:'В работе',state:'working',workflow:'running'};
  if(task.stage==='WAITING_APPROVAL') return {text:'Ждут меня · согласование',state:'waiting',workflow:'owner'};
  if(task.stage==='REVIEW') return {text:'Ждут меня · приёмка',state:'waiting',workflow:'owner'};
  if(task.stage==='QUEUED') return {text:'В ожидании · очередь',state:'idle',workflow:'waiting'};
  if(task.stage==='PLANNING') return {text:'В ожидании · планирование',state:'idle',workflow:'waiting'};
  if(task.stage==='BLOCKED') return {text:'В ожидании · блокировка',state:'idle',workflow:'waiting'};
  if(task.stage==='DEFERRED') return {text:'Отложенные',state:'idle',workflow:'deferred'};
  return {...stages[task.stage],workflow:task.stage==='UNKNOWN'?'unknown':'terminal',state:'idle'};
}

/**
 * Ключи постоянных комнат хаба и их подписи. Подписи без бренда: имя бренда стоит на вывеске
 * офиса, а в рамке комнаты длинная строка «<бренд> · Управление» не помещается.
 */
const hubRooms = {
  management: 'Управление',
  work: 'Работа',
  control: 'Контроль',
} as const;
type HubRoom = keyof typeof hubRooms;

export interface HubProfile {
  id: string;
  name: string;
  source: 'role' | 'journal' | 'backup';
  room: HubRoom;
  role: string;
  profile: string;
  journal?: string;
  schedule?: string;
  scheduleUntil?: string;
  codexAutomation?: string;
  legacy_roles?: string[];
  capabilities?: string[];
}

// JSON.parse validates syntax but silently accepts duplicates; reject decoded duplicate keys
// at every object depth, including escaped key aliases, before trusting the registry.
function strictRegistry(text:string): unknown {
  const value:unknown=JSON.parse(text), stack:(Set<string>|null)[]=[];
  for(const token of text.matchAll(/"(?:\\.|[^"\\])*"|[{}\[\]]/g)) {
    const t=token[0];
    if(t==='{')stack.push(new Set());else if(t==='[')stack.push(null);
    else if(t==='}'||t===']')stack.pop();
    else if(/^\s*:/.test(text.slice(token.index!+t.length))){
      const set=stack.at(-1),key=JSON.parse(t);if(!set||set.has(key))throw Error('Duplicate registry field');set.add(key);
    }
  }
  return value;
}
export function readHubProfiles(root: string): HubProfile[] {
  const profiles = strictRegistry(bounded(root,['agents','office.json'],65536)) as HubProfile[];
  if (!Array.isArray(profiles)) throw new Error('Invalid AI-Hub agent registry');
  const ids = new Set<string>();
  for (const profile of profiles) {
    if (!profile || typeof profile.id !== 'string' || !/^[a-z][a-z-]{0,39}$/.test(profile.id) || profile.id==='dot-work' || (profile.id==='backup'&&profile.source!=='backup')
      || ids.has(profile.id) || typeof profile.name !== 'string' || typeof profile.role !== 'string'
      || !Object.hasOwn(hubRooms, profile.room) || typeof profile.profile !== 'string'
      || !/^[a-z][a-z0-9-]*\.(?:md|toml)$/.test(profile.profile)
      || (profile.schedule !== undefined && (typeof profile.schedule !== 'string' || !profile.schedule.trim()))
      || (profile.scheduleUntil !== undefined && (!profile.schedule || !Number.isFinite(Date.parse(profile.scheduleUntil))))
      || (profile.codexAutomation !== undefined && (profile.source !== 'journal' || !profile.schedule
        || typeof profile.codexAutomation !== 'string' || !/^[a-z0-9_-]{1,80}$/i.test(profile.codexAutomation)))
      || !['role', 'journal', 'backup'].includes(profile.source)
      || (profile.source === 'journal' && (!profile.journal || !/^[a-z0-9-]+\.jsonl$/.test(profile.journal)))) {
      throw new Error('Invalid AI-Hub agent registry');
    }
    const merged=profile.legacy_roles!==undefined||profile.capabilities!==undefined;
    if(merged&&(profile.id!=='technician'||profile.source!=='role'||
      JSON.stringify(profile.legacy_roles)!=='["model-watch","backup"]'||
      JSON.stringify(profile.capabilities)!=='["technician","model-watch","backup"]'))throw Error('Invalid technician capability registry');
    ids.add(profile.id);
  }
  if(profiles.some(p=>p.id==='technician'&&p.legacy_roles)&&(ids.has('model-watch')||ids.has('backup')))throw Error('Duplicate retired role');
  return profiles;
}

const unquote = (value: string | undefined) => value === undefined ? undefined
  : value.replace(/^"(.*)"$/s, '$1').replace(/\\"/g, '"');

function card(data: string, id: string): HubTask {
  const text = data.replace(/^\uFEFF/, '');
  const header = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(text)?.[1];
  if (header === undefined) throw new Error('Incomplete AI-Hub card');
  const field = (key: string) => unquote(new RegExp('^' + key + ': *(.*?) *$', 'm').exec(header)?.[1]);
  if (field('id') !== id) throw new Error('AI-Hub card ID mismatch');
  const stage = field('status');
  const knownStage = stage && Object.hasOwn(stages, stage) ? stage as Stage : 'UNKNOWN';
  const assignee = field('assignee')?.toLowerCase();
  // Название показываем только для L0/L1 — как на доске задач.
  const level = field('level');
  const title = level === 'L0' || level === 'L1' ? field('title') : undefined;
  return { id, stage: knownStage, assignee: assignee && Object.hasOwn(assignees, assignee) ? assignee as Assignee : 'unassigned',
    ...(title ? { title } : {}), ...(knownStage==='RUNNING'&&field('wait_reason')?.trim()?{eventWait:true}:{}) };
}

const cardName = /^(T-\d{4,})(?:-.+)?\.md$/;

async function readCards<T>(path: string, read: (file: string, id: string) => Promise<T>) {
  const cards = new Map<string, T | undefined>();
  for (const entry of await readdir(path, { withFileTypes: true })) {
    const id = cardName.exec(entry.name)?.[1];
    if (!entry.isFile() || !id) continue;
    if (cards.has(id)) {
      cards.set(id, undefined);
      continue;
    }
    try {
      cards.set(id, await read(join(path, entry.name), id));
    } catch {
      // A malformed or temporarily unavailable card must not block the other IDs.
      cards.set(id, undefined);
    }
  }
  return cards;
}

type TimedCard = { mtimeMs: number };
const CARD_CACHE_TTL_MS = 90_000;
const CARD_CACHE_MAX = 2_000;
function cardFingerprint(s: Stats): string {
  return [s.dev, s.ino, s.size, s.mtimeMs, s.ctimeMs, s.birthtimeMs].join(':');
}
/** Cache only parsed, inactive terminal cards. Mutable/visible states are always read in full on each poll.
 * Directory listing and fresh metadata check remain authoritative. Cache misses/errors never reuse old content. */
export class HubCardReadCache<T extends TimedCard> {
  private entries = new Map<string,{fingerprint:string, value:T, checkedAt:number}>();
  readonly metrics = { metadataChecks:0, openReads:0, bytesRead:0, cacheHits:0 };
  constructor(private readonly clock:()=>number = Date.now) {}
  prune(visited:ReadonlySet<string>):void { for(const name of this.entries.keys())if(!visited.has(name))this.entries.delete(name); }
  clear():void { this.entries.clear(); }
  async read(name:string, parse:(data:string,mtimeMs:number)=>T, cacheable:(value:T,now:number)=>boolean):Promise<T> {
    try {
      const previous=this.entries.get(name);
      if(previous){
        this.metrics.metadataChecks++;
        const metadata=await lstat(name);
        if(!metadata.isFile())throw Error('AI-Hub card is not a regular file');
        const now=this.clock();
        if(now>=previous.checkedAt&&now-previous.checkedAt<CARD_CACHE_TTL_MS
          &&previous.fingerprint===cardFingerprint(metadata)&&cacheable(previous.value,now)){
          this.metrics.cacheHits++;
          return previous.value;
        }
        this.entries.delete(name);
      }
      const file=await open(name,'r');
      try {
        const before=await file.stat();
        if(!before.isFile())throw Error('AI-Hub card is not a regular file');
        const buffer=Buffer.alloc(4096);
        this.metrics.openReads++;
        const {bytesRead}=await file.read(buffer);
        this.metrics.bytesRead+=bytesRead;
        const after=await file.stat();
        if(cardFingerprint(before)!==cardFingerprint(after))throw Error('AI-Hub card changed during read');
        const value=parse(buffer.toString('utf8',0,bytesRead),after.mtimeMs);
        const now=this.clock();
        if(cacheable(value,now)&&this.entries.size<CARD_CACHE_MAX){
          this.entries.set(name,{fingerprint:cardFingerprint(after),value,checkedAt:now});
        }
        return value;
      }finally{await file.close();}
    }catch(error){this.entries.delete(name);throw error;}
  }
}

export type TimedHubTask = HubTask & TimedCard;
export async function readHubTasks(path: string, cache?: HubCardReadCache<TimedHubTask>) {
  const visited=new Set<string>();
  try{
    return await readCards(path, async (name,id) => {
      if(cache){
        visited.add(name);
        // Recent completions, failures (auditor input), reopened and all other mutable cards are not cacheable.
        return cache.read(name,(data,mtimeMs)=>({...card(data,id),mtimeMs}),
          (value,now)=>(value.stage==='COMPLETED'||value.stage==='CANCELLED')&&now-value.mtimeMs>=HUB_TASK_IDLE_MS);
      }
      const file = await open(name, 'r');
      try {
        const buffer = Buffer.alloc(4096);
        const { bytesRead } = await file.read(buffer);
        const { mtimeMs } = await file.stat();
        return { ...card(buffer.toString('utf8', 0, bytesRead), id), mtimeMs };
      } finally {
        await file.close();
      }
    });
  }catch(error){cache?.clear();throw error;}
  finally{cache?.prune(visited);}
}

export async function readHubTaskBoard(path: string) {
  const dots=dotAttributions(dirname(path));
  const rows = await readCards(path, async (name, id) => {
    const file = await open(name, 'r');
    const { data, mtimeMs } = await (async () => {
      try {
        return { data: (await file.readFile('utf8')).replace(/^\uFEFF/, ''), mtimeMs: (await file.stat()).mtimeMs };
      } finally {
        await file.close();
      }
    })();
    const task = {...card(data, id),dot:dots.get(id)};
    const header = data.split(/^---\r?$/m)[1] ?? '';
    const publishTitle = /^level: L[01]\s*$/m.test(header);
    const title = publishTitle ? unquote(/^title: (.*)$/m.exec(header)?.[1]?.trim()) : undefined;
    const project = publishTitle ? unquote(/^project: (.*?)\s*$/m.exec(header)?.[1]) : undefined;
    const section = data.match(/^## История[ \t]*\r?\n([\s\S]*?)(?=^## |(?![\s\S]))/m)?.[1] ?? '';
    const history = [];
    const labels: Record<string, string> = {
      'создана': 'Создана', 'постановка согласована': 'Постановка согласована',
      'назначен исполнитель': 'Назначен исполнитель', 'заметка': 'Добавлена заметка',
      'завершена': 'Завершена', 'завершена с ошибкой': 'Завершена с ошибкой', 'отменена': 'Отменена',
    };
    for (const line of section.split(/\r?\n/)) {
      const event = /^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?) — ([^(]+?)(?= — | \()/.exec(line);
      if (!event) continue;
      const [, at, action] = event;
      const stage = action?.match(/^статус → (\w+)$/)?.[1];
      const label = stage && Object.hasOwn(stages, stage) ? stages[stage as Stage].text
        : action && Object.hasOwn(labels, action) ? labels[action] : undefined;
      if (label) history.push({ at, label });
    }
    return { id, title, project, stage: task.stage, effectiveStage: task.eventWait?'WAITING_EVENT':task.stage, status: taskWorkflow(task).text,
      assignee: dotLabel(task) ?? assignees[task.assignee], ...(dotLabel(task)?{plannedAssignee:assignees[task.assignee]}:{}), sourceAt: mtimeMs, history: history.reverse() };
  });
  return [...rows.values()].filter(row => row !== undefined)
    .sort((left, right) => right.id.localeCompare(left.id, undefined, { numeric: true }));
}

// ---------------------------------------------------------------- роли из панели

/**
 * Данные ролей для карточки агента в офисе. Источник — storage/agents.json, который
 * собирает tools/agents.py для раздела «Агенты» панели Harness. Офис контракт только
 * читает: разбор профилей, навыков, знаний и автодействий здесь не повторяется.
 */
const HUB_AGENTS_STALE_MS = 2 * 60_000;

export interface HubAgentSkill {
  name: string;
  title: string;
  description: string;
  level: string;
  cost: string;
  path: string;
}

export interface HubAgentKnowledge {
  name: string;
  title: string;
  type: string;
  updated: string;
  description: string;
  path: string;
}

export interface HubAgentTaskInfo {
  id: string;
  status: string;
  project?: string;
  /** Название — только для карточек L0/L1, как на доске задач. */
  title?: string;
}

export interface HubAgentHistoryItem {
  at: string;
  label: string;
  task?: string;
  title?: string;
  detail?: string;
}

export interface HubAgentAutoTask {
  id: string;
  name: string;
  what: string;
  whenText: string;
  status: string;
  statusLabel: string;
  lastRun: string;
  lastText: string;
  nextRun: string;
  check: string;
  source: string;
}

export interface HubAgentProfile {
  id: string;
  name: string;
  role: string;
  title: string;
  room: string;
  roomLabel: string;
  mission: string;
  does: string[];
  doesNot: string[];
  profile: string;
  skills: HubAgentSkill[];
  knowledge: HubAgentKnowledge[];
  tasks: { open: HubAgentTaskInfo[]; recent: HubAgentTaskInfo[]; total: number };
  history: HubAgentHistoryItem[];
}

export interface HubAgentPage {
  generatedAt: string;
  /** storage/agents.json давно не обновлялся: данные показываем, но с пометкой. */
  stale: boolean;
  agent: HubAgentProfile;
  autotasks: HubAgentAutoTask[];
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const text = (value: unknown) => typeof value === 'string' ? value : '';
const textList = (value: unknown) =>
  Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && !!item.trim()) : [];

/** Название карточки показываем только для L0/L1 — то же правило, что в карточках задач. */
const publishable = (level: string) => level === 'L0' || level === 'L1';

function agentTask(value: unknown): HubAgentTaskInfo | undefined {
  if (!isRecord(value) || typeof value.id !== 'string' || !value.id) return undefined;
  const title = text(value.title);
  return {
    id: value.id,
    status: text(value.status),
    ...(text(value.project) ? { project: text(value.project) } : {}),
    ...(publishable(text(value.level)) && title ? { title } : {}),
  };
}

function agentTaskList(value: unknown): HubAgentTaskInfo[] {
  if (!Array.isArray(value)) return [];
  const list: HubAgentTaskInfo[] = [];
  for (const item of value) {
    const task = agentTask(item);
    if (task) list.push(task);
  }
  return list;
}

/** Уровень задачи по её номеру: из истории название берём только у разрешённых карточек. */
function taskLevels(agent: Record<string, unknown>): Map<string, string> {
  const levels = new Map<string, string>();
  const tasks = isRecord(agent.tasks) ? agent.tasks : {};
  for (const item of [...(Array.isArray(tasks.open) ? tasks.open : []),
    ...(Array.isArray(tasks.recent) ? tasks.recent : [])]) {
    if (isRecord(item) && typeof item.id === 'string') levels.set(item.id, text(item.level));
  }
  return levels;
}

function agentHistory(value: unknown, levels: Map<string, string>): HubAgentHistoryItem[] {
  if (!Array.isArray(value)) return [];
  const list: HubAgentHistoryItem[] = [];
  for (const item of value) {
    if (!isRecord(item) || typeof item.at !== 'string') continue;
    const task = text(item.task);
    const allowed = !!task && publishable(levels.get(task) ?? '');
    list.push({
      at: item.at,
      label: text(item.label) || text(item.action),
      ...(task ? { task } : {}),
      ...(allowed && text(item.title) ? { title: text(item.title) } : {}),
      ...(allowed && text(item.detail) ? { detail: text(item.detail) } : {}),
    });
  }
  return list;
}

function agentSkills(value: unknown): HubAgentSkill[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord).map((item) => ({
    name: text(item.name),
    title: text(item.title),
    description: text(item.description),
    level: text(item.level),
    cost: text(item.cost),
    path: text(item.path),
  })).filter((skill) => !!skill.name);
}

function agentKnowledge(value: unknown): HubAgentKnowledge[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord).map((item) => ({
    name: text(item.name),
    title: text(item.title),
    type: text(item.type),
    updated: text(item.updated),
    description: text(item.description),
    path: text(item.path),
  })).filter((doc) => !!doc.name || !!doc.path);
}

function agentProfile(value: unknown, levels: Map<string, string>): HubAgentProfile | undefined {
  if (!isRecord(value) || typeof value.id !== 'string' || !/^[a-z][a-z0-9-]*$/.test(value.id)) return undefined;
  const tasks = isRecord(value.tasks) ? value.tasks : {};
  return {
    id: value.id,
    name: text(value.name) || value.id,
    role: text(value.role),
    title: text(value.title),
    room: text(value.room),
    roomLabel: text(value.room_label),
    mission: text(value.mission),
    does: textList(value.does),
    doesNot: textList(value.does_not),
    profile: text(value.profile),
    skills: agentSkills(value.skills),
    knowledge: agentKnowledge(value.knowledge),
    tasks: {
      open: agentTaskList(tasks.open),
      recent: agentTaskList(tasks.recent),
      total: typeof tasks.total === 'number' && Number.isFinite(tasks.total) ? tasks.total : 0,
    },
    history: agentHistory(value.history, levels),
  };
}

function agentAutoTasks(value: unknown, agentId: string): HubAgentAutoTask[] {
  if (!Array.isArray(value)) return [];
  const list: HubAgentAutoTask[] = [];
  for (const item of value) {
    if (!isRecord(item) || text(item.agent) !== agentId) continue;
    const source = isRecord(item.source) ? item.source : {};
    list.push({
      id: text(item.id),
      name: text(item.name),
      what: text(item.what),
      whenText: text(item.when_text),
      status: text(item.status),
      statusLabel: text(item.status_label),
      lastRun: text(item.last_run),
      lastText: text(item.last_text),
      nextRun: text(item.next_run),
      check: text(item.check),
      source: [text(source.kind), text(source.script)].filter(Boolean).join(' · '),
    });
  }
  return list;
}

interface HubAgentsFile { path: string; mtimeMs: number; size: number; generatedAt: string; agents: Map<string, HubAgentProfile>; autotasks: unknown[] }

let agentsFile: HubAgentsFile | undefined;

async function readHubAgentsFile(root: string): Promise<HubAgentsFile | undefined> {
  const file = join(root, 'storage', 'agents.json');
  let stats;
  try {
    stats = await stat(file);
  } catch {
    return undefined;
  }
  if (agentsFile && agentsFile.path === file && agentsFile.mtimeMs === stats.mtimeMs
    && agentsFile.size === stats.size) return agentsFile;
  let raw: unknown;
  try {
    raw = JSON.parse((await readFile(file, 'utf8')).replace(/^\uFEFF/, ''));
  } catch {
    return undefined;
  }
  if (!isRecord(raw) || raw.schema !== 1 || !Array.isArray(raw.agents)) return undefined;
  const agents = new Map<string, HubAgentProfile>();
  for (const entry of raw.agents) {
    if (!isRecord(entry)) continue;
    const levels = taskLevels(entry);
    const profile = agentProfile(entry, levels);
    if (profile) agents.set(profile.id, profile);
  }
  agentsFile = {
    path: file, mtimeMs: stats.mtimeMs, size: stats.size,
    generatedAt: text(raw.generated_at), agents, autotasks: Array.isArray(raw.autotasks) ? raw.autotasks : [],
  };
  return agentsFile;
}

/** Данные роли для детали агента: только чтение готового контракта, без своей сборки. */
export async function readHubAgent(root: string, roleId: string): Promise<HubAgentPage | undefined> {
  if (!/^[a-z][a-z0-9-]*$/.test(roleId)) return undefined;
  const data = await readHubAgentsFile(root);
  const agent = data?.agents.get(roleId);
  if (!data || !agent) return undefined;
  return {
    generatedAt: data.generatedAt,
    stale: Date.now() - data.mtimeMs > HUB_AGENTS_STALE_MS,
    agent,
    autotasks: agentAutoTasks(data.autotasks, agent.id),
  };
}

export function pinAiHubRooms(office: Office, root: string): Record<HubRoom, string> {
  return {
    management: office.pinRoom(root, hubRooms.management),
    work: office.pinRoom(root, hubRooms.work, 'ai-hub:work'),
    control: office.pinRoom(root, hubRooms.control, 'ai-hub:control'),
  };
}

interface PlanState { id: string; stage: string; status?: string }
export function planWorkflow(stage:string,eventWait:boolean,hasRunning:boolean):string {
  if(stage==='DRAFT')return 'Ждут вас · согласование';
  if(stage==='PAUSED'||stage==='DEFERRED')return 'Отложено';
  if(stage==='ACTIVE')return eventWait?'В ожидании · событие':hasRunning?'В работе':'В ожидании · следующий шаг';
  if(stage==='DONE')return 'Завершён';
  if(stage==='CANCELLED'||stage==='REJECTED')return 'Отменён';
  return 'Неизвестный статус';
}

export type ParsedPlan = PlanState & TimedCard & { links:string[]; eventWait:boolean };
const parsePlan=(data:string,mtimeMs:number):ParsedPlan=>{
  const header = /^---\r?\n([\s\S]*?)\r?\n---/.exec(data.replace(/^\uFEFF/, ''))?.[1] ?? '';
  const id = unquote(/^id: *(.*?) *$/m.exec(header)?.[1]);
  const stage = unquote(/^status: *(.*?) *$/m.exec(header)?.[1]);
  if(!id||!stage)throw Error('Incomplete AI-Hub plan card');
  const links=(unquote(/^tasks: *(.*?) *$/m.exec(header)?.[1])??'').split(',').map(x=>x.trim()).filter(x=>/^T-\d{4,}$/.test(x));
  const eventWait=!!unquote(/^wait_reason: *(.*?) *$/m.exec(header)?.[1])?.trim();
  return {id,stage,links,eventWait,mtimeMs};
};
export async function readPlanStates(root: string, taskRows?: ReadonlyMap<string,HubTask|undefined>, cache?:HubCardReadCache<ParsedPlan>) {
  let linked=taskRows;
  if(!linked)try{linked=await readHubTasks(join(root,'tasks'))}catch{linked=new Map()}
  const dir = join(root, 'plans');
  const visited=new Set<string>();
  const rows: (PlanState & { sourceAt: number })[] = [];
  try{
    const names = (await readdir(dir)).filter(name => /^P-\d+.*\.md$/.test(name));
    for (const name of names) {
      try {
        const path=join(dir,name);
        let parsed:ParsedPlan;
        if(cache){
          visited.add(path);
          parsed=await cache.read(path,parsePlan,value=>['DONE','CANCELLED','REJECTED'].includes(value.stage));
        }else{
          const file = await open(path, 'r');
          try {
            const buffer = Buffer.alloc(4096);
            const { bytesRead } = await file.read(buffer);
            parsed=parsePlan(buffer.toString('utf8',0,bytesRead),(await file.stat()).mtimeMs);
          }finally{await file.close();}
        }
        const {id,stage,links,eventWait,mtimeMs}=parsed;
        // Effective plan status is rebuilt from this cycle's task rows, never cached.
        const hasRunning=links.some(id=>{const t=linked?.get(id);return t?.stage==='RUNNING'&&!t.eventWait});
        rows.push({ id, stage, status:planWorkflow(stage,eventWait,hasRunning), sourceAt:mtimeMs });
      } catch {
        // Один нечитаемый план не мешает остальным.
      }
    }
  }catch(error){cache?.clear();throw error;}
  finally{cache?.prune(visited);}
  return rows.sort((left, right) => right.id.localeCompare(left.id, undefined, { numeric: true }));
}

async function readBackupHealth(root: string): Promise<{ stage: string; ageHours: number | null }> {
  try {
    const data = JSON.parse(await readFile(join(root, 'storage', 'backup-status.json'), 'utf8'));
    const last = Date.parse(String(data.last_ok ?? data.last_run ?? ''));
    const ageHours = Number.isFinite(last) ? (Date.now() - last) / 3_600_000 : null;
    return { stage: String(data.last_result ?? ''), ageHours };
  } catch {
    return { stage: '', ageHours: null };
  }
}

export type RoleState = {
  status: AgentStatus;
  reason?: string;
  /** Текущая работа: «T-9000 · В работе» или «P-9000 · Черновик плана». */
  title?: string;
  /** Уточнение без L2+ данных: название карточки только для L0/L1. */
  detail?: string;
  kind?: ActivityKind;
  icon?: string;
  /** Ключ текущей работы: смена ключа = новая запись в истории роли. */
  workKey?: string;
};

const byTaskId = (left: HubTask, right: HubTask) =>
  right.id.localeCompare(left.id, undefined, { numeric: true });

function roleWork(role: string, status: AgentStatus, key: string, title: string,
                  work: { detail?: string; kind: ActivityKind; icon: string }): RoleState {
  return {
    status, title, workKey: `${role}:${key}`, kind: work.kind, icon: work.icon,
    ...(work.detail ? { detail: work.detail } : {}),
  };
}

function taskWork(role: string, status: AgentStatus, task: HubTask,
                  kind: ActivityKind, icon: string): RoleState {
  return roleWork(role, status, `task:${task.id}:${task.stage}`,
    `${task.id} · ${taskWorkflow(task).text}`,
    { ...(task.title ? { detail: task.title } : {}), kind, icon });
}

/** Занятость роли из карточек, планов и бэкапа — без выдуманной активности (I-0018). */
export function roleStates(tasks: Iterable<HubTask>, plans: PlanState[],
                            backup: { stage: string; ageHours: number | null }): Map<string, RoleState> {
  const list = [...tasks];
  const running = list.filter(task => task.stage === 'RUNNING' && !task.eventWait).sort(byTaskId);
  const review = list.filter(task => task.stage === 'REVIEW').sort(byTaskId);
  const failed = list.filter(task => task.stage === 'FAILED').sort(byTaskId);
  const planning = list.filter(task => task.stage === 'PLANNING').sort(byTaskId);
  const result = new Map<string, RoleState>();

  if (running.length) {
    const head = running[0]!;
    const more = running.length - 1;
    const state = roleWork('conductor', 'idle',
      running.map(task => `${task.id}:${task.stage}`).join('|'),
      more ? `${head.id} · В работе (+${more})` : `${head.id} · В работе`,
      { ...(more || !head.title ? {} : { detail: head.title }), kind: 'delegate', icon: '📋' });
    state.reason = `Ведёт ${running.length} задач(и)`;
    result.set('conductor', state);
  } else {
    result.set('conductor', { status: 'idle' });
  }

  const plan = plans.filter(item => item.stage === 'DRAFT')
    .sort((left, right) => right.id.localeCompare(left.id, undefined, { numeric: true }))[0];
  if (planning.length) {
    const state = taskWork('analyst', 'idle', planning[0]!, 'plan', '📝');
    if (planning.length > 1) state.title += ` (+${planning.length - 1})`;
    result.set('analyst', state);
  } else if (plan) {
    const label = plan.status ?? planWorkflow(plan.stage,false,false);
    result.set('analyst', { status: 'idle', title: `${plan.id} · ${label}` });
  } else {
    result.set('analyst', { status: 'idle' });
  }

  const assigned = running.filter(task => task.assignee !== 'unassigned');
  if (assigned.length) {
    const state = taskWork('developer', 'idle', assigned[0]!, 'run', '🛠️');
    if (assigned.length > 1) state.title += ` (+${assigned.length - 1})`;
    result.set('developer', state);
  } else {
    result.set('developer', { status: 'idle' });
  }

  if (failed.length) {
    const state = taskWork('auditor', 'waiting', failed[0]!, 'git', '⚠️');
    state.reason = `Провалено: ${failed.map(task => task.id).join(', ')}`;
    result.set('auditor', state);
  } else if (review.length) {
    const state = taskWork('auditor', 'idle', review[0]!, 'git', '🔍');
    if (review.length > 1) state.title += ` (+${review.length - 1})`;
    result.set('auditor', state);
  } else {
    result.set('auditor', { status: 'idle' });
  }

  const stale = backup.ageHours === null || backup.ageHours > 36 || backup.stage === 'failed';
  if (stale) {
    const title = backup.stage === 'failed' ? 'Резервные копии · ошибка'
      : backup.ageHours === null ? 'Резервные копии · нет данных'
        : `Резервные копии · ${Math.round(backup.ageHours)} ч назад`;
    result.set('backup', {
      status: 'waiting', title, workKey: `backup:stale:${backup.stage || 'none'}`,
      reason: backup.ageHours === null
        ? 'Нет данных о последней копии' : `Последняя копия ${Math.round(backup.ageHours)} ч назад`,
      kind: 'run', icon: '💾',
    });
  } else {
    const hours = Math.round(backup.ageHours ?? 0);
    result.set('backup', { status: 'idle', title: `Резервные копии · ${hours} ч назад`, kind: 'run', icon: '💾' });
  }
  result.set('model-watch', { status: 'idle' });
  result.set('technician', { status: 'idle' });
  return result;
}

/** Запись истории роли: только номера/стадии и L0–L1-безопасные детали. */
export interface RoleHistoryEntry {
  at: number;
  role: string;
  workKey: string;
  title: string;
  detail?: string;
  kind: ActivityKind;
  icon: string;
}

const ROLE_HISTORY_LIMIT = 200;

export function roleHistoryPath(root: string): string {
  return join(root, 'storage', 'habblaud-home', 'ai-hub-role-history.jsonl');
}

function parseRoleHistoryLine(line: string): RoleHistoryEntry | undefined {
  try {
    const raw = JSON.parse(line) as Record<string, unknown>;
    if (typeof raw.role !== 'string' || typeof raw.workKey !== 'string' || typeof raw.title !== 'string'
      || typeof raw.kind !== 'string' || typeof raw.icon !== 'string'
      || typeof raw.at !== 'number' || !Number.isFinite(raw.at)) return undefined;
    const entry: RoleHistoryEntry = {
      at: raw.at, role: raw.role, workKey: raw.workKey, title: raw.title,
      kind: raw.kind as ActivityKind, icon: raw.icon,
    };
    if (typeof raw.detail === 'string') entry.detail = raw.detail;
    return entry;
  } catch {
    return undefined; // Битая строка не должна ломать восстановление остальных.
  }
}

/** Сохраняемая история ролей (JSONL). Дедуп — по workKey последней записи. */
export class RoleHistory {
  private entries = new Map<string, RoleHistoryEntry[]>();
  private loaded = false;

  constructor(private readonly file: string) {}

  list(role: string): RoleHistoryEntry[] {
    this.load();
    return [...(this.entries.get(role) ?? [])];
  }

  add(role: string, entry: RoleHistoryEntry): boolean {
    this.load();
    const list = this.entries.get(role) ?? [];
    if (list.at(-1)?.workKey === entry.workKey) return false;
    list.push(entry);
    if (list.length > ROLE_HISTORY_LIMIT) list.splice(0, list.length - ROLE_HISTORY_LIMIT);
    this.entries.set(role, list);
    try {
      mkdirSync(dirname(this.file), { recursive: true });
      appendFileSync(this.file, JSON.stringify(entry) + '\n', 'utf8');
    } catch {
      // История — удобство, а не условие работы офиса.
    }
    return true;
  }

  private load(): void {
    if (this.loaded) return;
    this.loaded = true;
    let data: string;
    try {
      data = readFileSync(this.file, 'utf8');
    } catch {
      return;
    }
    for (const line of data.split(/\r?\n/)) {
      const entry = parseRoleHistoryLine(line);
      if (!entry) continue;
      const list = this.entries.get(entry.role) ?? [];
      list.push(entry);
      this.entries.set(entry.role, list);
    }
    for (const [role, list] of this.entries) {
      if (list.length > ROLE_HISTORY_LIMIT) this.entries.set(role, list.slice(-ROLE_HISTORY_LIMIT));
    }
  }
}

// Only avatars previously created in this reserved canonical-role namespace; never task, backup or personal Dot.
function clearUnconfirmedRoles(office: Office, current: ReadonlySet<string>, title: string): void {
  for(const agent of office.list()) {
    const match=/^ai-hub-role-([a-z][a-z-]{0,39})$/.exec(agent.id);
    if(!match||match[1]==='backup'||match[1]==='dot-work'||current.has(match[1]!))continue;
    office.setStatus(agent.id,'offline');
    office.setHubRoleActivity(agent.id);
    office.applyTranscript(agent.id,{title,tasks:[],stats:agent.stats});
  }
}

function scheduledRole(root:string,role:string){
  let label='Нет подтверждения',ref='';
  try{const r=JSON.parse(bounded(root,['storage','role-signals',role+'.json'],1024));
    if(r.role===role&&Object.keys(r).sort().join(',')==='execution,heartbeat,phase,plan_id,role,source,started,task_id'&&typeof r.execution==='string'&&/^[a-f0-9]{32}$/.test(r.execution)){
      label=roleState(r);if(label!=='Нет подтверждения')ref=[r.task_id,r.plan_id].filter(Boolean).join(' · ');
    }
  }catch{/* no evidence */}
  return {label,ref};
}

export function aggregateSysadmin(root:string,rows:ReturnType<typeof executionSnapshot>,backup:BackupObservation|undefined):RoleState{
  const per=['technician','model-watch'].map(role=>{
    const scheduled=scheduledRole(root,role);
    const explicit=summarizeExecution((rows.rows.get('technician')??[]).filter(r=>(r.source_role??r.role)===role),rows.coverage,scheduled.label,scheduled.ref);
    return {role,explicit,scheduled};
  });
  const labels=per.map(p=>({name:p.role==='technician'?'Инфраструктура':'Модели ИИ',label:p.explicit.label,title:p.explicit.title,detail:p.explicit.detail,key:p.explicit.key??p.scheduled.label+':'+p.scheduled.ref}));
  const copy=backup??{status:'offline',title:'Резервные копии · нет данных',key:'backup:unknown'};
  const working=labels.filter(p=>p.label==='Работает').length+Number(copy.status==='working');
  const waiting=copy.status==='waiting'||labels.some(p=>p.label==='Ошибка');
  const observed=labels.some(p=>p.label!=='Нет подтверждения'&&p.label!=='Сигнал устарел')||copy.status==='idle'||copy.status==='waiting';
  const status:AgentStatus=working?'working':waiting?'waiting':observed?'idle':'offline';
  const detail=[...labels.map(p=>`${p.name}: ${p.title}${p.detail?' · '+p.detail:''}`),copy.title,...(copy.health&&copy.health!==copy.title?[copy.health]:[])].join('; ');
  const title=working?`Работает · ${working} функц.`:waiting?'Требуется проверка':observed?'Нет активной работы':'Нет подтверждения';
  const compact=working||waiting?title:`${title} · Инфр.: ${labels[0]!.label} · Модели: ${labels[1]!.label} · Копии: ${copy.status==='idle'?'Успех':'Нет сигнала'}`;
  return {status,title:compact,reason:waiting?detail:undefined,detail,kind:'other',icon:'⚙',workKey:working||waiting?`sysadmin:${labels.map(p=>p.key).join('|')}|${copy.key}`:undefined};
}

export function syncHubRoles(office: Office, root: string, rooms: Record<HubRoom, string>,
                             states: Map<string, RoleState>,
                             history = new RoleHistory(roleHistoryPath(root)), backup?:BackupObservation): void {
  let profiles: HubProfile[];
  try {
    profiles = readHubProfiles(root);
  } catch {
    clearUnconfirmedRoles(office,new Set(),'Реестр ролей недоступен · Нет подтверждения');
    return; // Офис задач, бэкап и личный Dot не затрагиваются.
  }
  const merged=profiles.some(p=>p.id==='technician'&&p.legacy_roles);
  if(merged)office.retireMergedHubRoles();
  const currentRoles=new Set(profiles.filter(p=>p.source==='role'&&p.id!=='backup').map(p=>p.id));
  clearUnconfirmedRoles(office,currentRoles,'Роль вне актуального реестра · Нет подтверждения');
  const executions=executionSnapshot(root,currentRoles,Date.now(),merged?new Map([['model-watch','technician']]):new Map());
  for (const profile of profiles) {
    if (profile.source !== 'role'||profile.id==='backup') continue;
    const id = 'ai-hub-role-' + profile.id;
    const context = states.get(profile.id);
    let label = 'Нет подтверждения';
    let ref = '';
    try {
        const r=JSON.parse(bounded(root,['storage','role-signals',profile.id+'.json'],1024));
        if(r.role===profile.id && Object.keys(r).sort().join(',')==='execution,heartbeat,phase,plan_id,role,source,started,task_id'
            && typeof r.execution==='string' && /^[a-f0-9]{32}$/.test(r.execution)){
          label=roleState(r);
          if(label!=='Нет подтверждения')ref=[r.task_id,r.plan_id].filter(Boolean).join(' · ');
        }
    } catch { /* no proof */ }
    const explicit=summarizeExecution(executions.rows.get(profile.id)??[],executions.coverage,label,ref);
    const scheduledLabel=label;
    label=explicit.label;
    let state:RoleState={...context,status:label==='Работает'?'working':
      context?.status==='waiting'?'waiting':label==='Нет подтверждения'||label==='Сигнал устарел'?'offline':'idle',
      reason:context?.status==='waiting'?label+' · '+context.reason:label,
      title:[explicit.title,explicit.key?null:ref].filter(Boolean).join(' · ')};
    state.detail=[explicit.detail,context?.title?'Контекст · '+context.title:''].filter(Boolean).join('; ');
    if(!state.detail)delete state.detail;
    if(label==='Нет подтверждения' && context?.workKey && context.title){
      const key='context:'+context.workKey;
      history.add(profile.id,{at:Date.now(),role:profile.id,workKey:key,title:'Контекст · '+context.title,kind:'other',icon:'ℹ'});
    }
    if(explicit.key)state.workKey='execution:'+explicit.key;
    else if(label==='Нет подтверждения')delete state.workKey;
    else state.workKey='role:'+scheduledLabel+':'+ref;
    if(merged&&profile.id==='technician')state=aggregateSysadmin(root,executions,backup);
    let created = false;
    if (!office.get(id)) {
      office.addMain({ id, displayName: profile.name, account: 'ai-hub', sessionId: id,
        cwd: root, roomId: rooms[profile.room] ?? rooms.work, role: profile.role,
        startedAt: Date.now(), status: state.status, permanent: true });
      created = true;
    }
    office.refreshHubRoleLabel(id, profile.name, profile.role);
    // Сохранённая история восстанавливается в новом процессе до текущей работы.
    if (created) {
      for (const entry of (merged&&profile.id==='technician'?[...history.list(profile.id),...history.list('model-watch'),...history.list('backup')].sort((a,b)=>a.at-b.at):history.list(profile.id))) {
        office.addActivity(id, {
          id: `${id}#history:${entry.workKey}:${entry.at}`, at: entry.at,
          kind: entry.kind, icon: entry.icon, text: entry.title,
          ...(entry.detail ? { detail: entry.detail } : {}),
        }, false, { feed: false, historyOnly: true });
      }
    }
    office.setStatus(id, state.status, state.status === 'waiting' ? state.reason : undefined);
    const agent = office.get(id);
    if (!agent) continue;
    if (state.workKey && state.title) {
      const at = Date.now();
      const added = history.add(profile.id, {
        at, role: profile.id, workKey: state.workKey, title: state.title,
        ...(state.detail ? { detail: state.detail } : {}),
        kind: state.kind ?? 'other', icon: state.icon ?? '📋',
      });
      const currentAt = history.list(profile.id).at(-1)?.at ?? at;
      const activity = {
          id: `${id}#work:${state.workKey}:${currentAt}`, at: currentAt, kind: state.kind ?? ('other' as const),
          icon: state.icon ?? '📋', text: state.title,
          ...(state.detail ? { detail: state.detail } : {}),
      };
      if (added) office.addActivity(id, activity, true, { feed: true });
      office.setHubRoleActivity(id, activity);
    } else {
      office.setHubRoleActivity(id);
    }
    office.applyTranscript(id, { title: state.title ?? profile.role, tasks: [], stats: agent.stats });
  }
}

export const HUB_TASK_IDLE_MS = 30 * 60_000;
const archivedStages = new Set<Stage>(['COMPLETED', 'FAILED', 'CANCELLED']);

export function observeAiHub(office: Office, root: string, rooms = pinAiHubRooms(office, root), pollMs = 5_000, backupObserver?:()=>BackupObservation) {
  const history = new RoleHistory(roleHistoryPath(root));
  const visible = new Map<string, HubTask>();
  const taskCache = new HubCardReadCache<TimedHubTask>();
  const planCache = new HubCardReadCache<ParsedPlan>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;

  function show(task: HubTask, override?: AgentStatus): void {
    const id = 'ai-hub-task-' + task.id;
    const label = taskWorkflow(task);
    const state = override ?? label.state;
    const title = override === 'offline' ? 'Связь с карточкой потеряна'
      : label.text + ' · ' + (dotLabel(task) ?? assignees[task.assignee]);
    if (!visible.has(task.id)) {
      office.addMain({ id, displayName: task.id, account: 'ai-hub', sessionId: id, cwd: root,
        roomId: rooms.work, role: 'Задача AI-Hub', startedAt: Date.now(), status: state });
    }
    visible.set(task.id, task);
    office.setHubTaskWorkflow(id, override==='offline'?'unknown':label.workflow);
    office.setStatus(id, state, state === 'waiting' ? title : undefined);
    const agent = office.get(id);
    const status = override === 'offline' ? 'pending' : task.stage === 'COMPLETED' ? 'completed'
      : task.stage === 'RUNNING' && !task.eventWait ? 'in_progress' : 'pending';
    if (agent) office.applyTranscript(id, {
      title, tasks: [{ id: task.id, title: task.id, status }], stats: agent.stats,
    });
  }

  async function refresh(): Promise<void> {
    try {
      const tasks = await readHubTasks(join(root, 'tasks'),taskCache);
      if (stopped) return;
      const plans = await readPlanStates(root,tasks,planCache).catch(() => []);
      const backup = await readBackupHealth(root);
      const visibleTasks = [...tasks.values()].filter(task => task !== undefined) as HubTask[];
      syncHubRoles(office, root, rooms, roleStates(visibleTasks, plans, backup), history,backupObserver?.());
      const now = Date.now();
      const dots=dotAttributions(root,now);
      for (const [id, original] of tasks) {
        const task=original?{...original,dot:dots.get(id)}:undefined;
        if (!task) { const last=visible.get(id); if(last && office.get('ai-hub-task-'+id)?.status!=='offline') show(last,'offline'); continue; }
        if (archivedStages.has(task.stage) && now - task.mtimeMs >= HUB_TASK_IDLE_MS) {
          tasks.delete(id);
          continue;
        }
        const last = visible.get(id);
        if (last?.stage !== task.stage || last.assignee !== task.assignee || last.eventWait !== task.eventWait || last.dot !== task.dot
          || office.get('ai-hub-task-' + id)?.status === 'offline') show(task);
      }
      for (const id of visible.keys()) {
        if (tasks.has(id)) continue;
        visible.delete(id);
        office.closeMain('ai-hub-task-' + id);
      }
    } catch {
      taskCache.clear();planCache.clear();
      if(!stopped)try {syncHubRoles(office,root,rooms,new Map(),history,backupObserver?.())} catch { /* retry */ }
      if (!stopped) for (const task of visible.values()) if(office.get('ai-hub-task-'+task.id)?.status!=='offline') show(task, 'offline');
    } finally {
      if (!stopped) timer = setTimeout(() => { void refresh(); }, pollMs).unref();
    }
  }
  void refresh();
  return () => {
    stopped = true;
    clearTimeout(timer);taskCache.clear();planCache.clear();
  };
}
