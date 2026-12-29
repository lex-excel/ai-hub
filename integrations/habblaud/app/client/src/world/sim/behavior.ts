// Decisões de comportamento — funções PURAS (testáveis sem DOM).
import type { ActivityKind, AgentInfo, AgentKind, AgentStatus, ShellJob } from '../../../../shared/types';
import type { ScreenMode } from '../../art/api';
import type { WorldOptions } from '../api';
import type { SpotDef } from '../layout/types';
import { foregroundWaiting } from './shell';

/**
 * Modo de alto nível do personagem (deriva do status do agente).
 * 'shell' = esperando um shell terminar: fica na mesa (sem passear) com a gag da espera (sim/shell.ts).
 */
export type Mode = 'work' | 'wait' | 'idle' | 'event' | 'deferred' | 'standby' | 'shell' | 'deliver' | 'leave';

export function isHubTaskCharacter(id: string): boolean {
  return id.startsWith('ai-hub-task-');
}

/** Card-only presentation; genuine role/client telemetry remains separate. */
export const HUB_WORKFLOW_STYLE = {
  running: {color:'#51e59a', label:'В работе'},
  owner: {color:'#f5bd59', label:'Ждут меня'},
  waiting: {color:'#a78bfa', label:'В ожидании'},
  deferred: {color:'#8798ad', label:'Отложенные'},
  terminal: {color:'#8798ad', label:'Архив'},
  unknown: {color:'#8798ad', label:'Неизвестно'},
} as const;
export function hubWorkflowStyle(info: Pick<AgentInfo,'id'|'hubWorkflow'|'status'|'title'>) {
  if (!isHubTaskCharacter(info.id) || !info.hubWorkflow) return undefined;
  const style=HUB_WORKFLOW_STYLE[info.status==='offline'?'unknown':info.hubWorkflow];
  if(info.hubWorkflow==='deferred'&&info.status!=='offline')return {...style,label:'Отложена'};
  const terminal=info.hubWorkflow==='terminal'&&info.status!=='offline'?info.title?.split(' · ')[0]:undefined;
  return terminal&&['Завершена','Ошибка','Отменена'].includes(terminal)?{...style,label:terminal}:style;
}
/** Individual card status is singular; the grouped workflow label stays plural. */
export function hubTaskDisplayTitle(info: Pick<AgentInfo,'id'|'hubWorkflow'|'title'>): string | undefined {
  return isHubTaskCharacter(info.id)&&info.hubWorkflow==='deferred'?info.title?.replace(/^Отложенные(?=\s*·|$)/,'Отложена'):info.title;
}
export function hubWorkflowMode(info: Pick<AgentInfo,'id'|'hubWorkflow'>): Mode | undefined {
  if(!isHubTaskCharacter(info.id))return undefined;
  return info.hubWorkflow==='waiting'?'event':info.hubWorkflow==='deferred'?'deferred':undefined;
}

/**
 * Персонажи сценария (демо) живут только в снимке: сервер и `?mock=1` помечают их id
 * префиксом `demo:`. Всё остальное — реальные сессии, роли AI-Hub и карточки задач.
 */
export function isDemoAgent(id: string): boolean {
  return id.startsWith('demo:');
}

/** Настоящий сотрудник офиса (не из демо-сценария). */
export function isLiveAgent(info: Pick<AgentInfo, 'id'>): boolean {
  return !isDemoAgent(info.id);
}

/**
 * Реально работает прямо сейчас: настоящий агент в процессе хода (`working`) или
 * ждёт фоновый shell (`shell`). Именно этих персонажей офис подсвечивает зелёным.
 * Демо-сценарий зелёной подсветки не получает никогда.
 */
export function isLiveWorking(info: Pick<AgentInfo, 'id' | 'status'>): boolean {
  return isLiveAgent(info) && !isHubTaskCharacter(info.id) && (info.status === 'working' || info.status === 'shell');
}

// A registered role remains in the office even if its real session or telemetry is offline.
export function isPermanentStaff(info: Pick<AgentInfo, 'permanent' | 'hubProfile'>): boolean {
  return info.permanent === true || info.hubProfile === true;
}

export function modeFor(
  status: AgentStatus,
  opts: { kind: AgentKind; missing?: boolean; permanent?: boolean; parentGone?: boolean; shells?: readonly ShellJob[]; now?: number },
): Mode {
  if (opts.missing) return 'leave';
  if (status === 'offline') return opts.permanent ? 'standby' : 'leave';
  if (status === 'done') return opts.kind === 'sub' ? 'deliver' : 'idle';
  if (opts.kind === 'sub' && opts.parentGone) return 'leave';
  if (status === 'waiting') return 'wait';
  if (status === 'shell') return 'shell';
  // trabalhando, mas parado esperando um comando longo em primeiro plano
  if (status === 'working') return opts.now !== undefined && foregroundWaiting(opts.shells, opts.now) ? 'shell' : 'work';
  return 'idle';
}

/** O que aparece no monitor de quem trabalha, conforme o tipo da atividade. */
export function screenModeFor(kind: ActivityKind | undefined): ScreenMode {
  switch (kind) {
    case 'edit':
    case 'write':
    case 'think':
      return 'code';
    case 'run':
    case 'test':
    case 'git':
      return 'terminal';
    case 'web':
    case 'browser':
    case 'mcp':
      return 'browser';
    case 'search':
      return 'search';
    case 'read':
    case 'respond':
    case 'compact':
      return 'docs';
    case 'plan':
      return 'tasks';
    case 'communicate':
    case 'ask':
    case 'prompt':
    case 'delegate':
      return 'chat';
    case 'wait':
    case 'error':
      return 'alert';
    case 'skill':
      return 'tasks';
    case 'done':
      return 'idle';
    default:
      return 'code';
  }
}

export type IdleActivity = 'coffee' | 'water' | 'bathroom' | 'lounge' | 'pingpong' | 'talk' | 'window' | 'shelf' | 'stretch' | 'arcade' | 'snack' | 'mirror' | 'phone' | 'smoke';

export const IDLE_WEIGHTS: Readonly<Record<IdleActivity, number>> = {
  coffee: 18,
  water: 12,
  bathroom: 8,
  lounge: 12,
  pingpong: 9,
  talk: 13,
  window: 7,
  shelf: 6,
  stretch: 8,
  arcade: 5,
  snack: 5,
  mirror: 3,
  phone: 6,
  // курилка (united): вес уточняется в sim — курильщику хочется сильнее
  smoke: 0,
};

/** Sorteio ponderado entre as atividades disponíveis (`avail[k] === false` exclui). */
export function pickIdleActivity(
  rng: () => number,
  avail: Partial<Record<IdleActivity, boolean>> = {},
  weights: Readonly<Record<IdleActivity, number>> = IDLE_WEIGHTS,
): IdleActivity | null {
  let total = 0;
  for (const k of Object.keys(IDLE_WEIGHTS) as IdleActivity[]) if (avail[k] !== false) total += weights[k];
  if (total <= 0) return null;
  let r = rng() * total;
  for (const k of Object.keys(IDLE_WEIGHTS) as IdleActivity[]) {
    if (avail[k] === false) continue;
    r -= weights[k];
    if (r < 0) return k;
  }
  return null;
}

const SIT_RANGE: Record<WorldOptions['liveliness'], [number, number]> = {
  calm: [16_000, 42_000],
  normal: [6_000, 20_000],
  lively: [3_000, 10_000],
};

/** Quanto tempo o ocioso fica sentado na mesa antes do próximo passeio. */
export function idleSitMs(rng: () => number, liveliness: WorldOptions['liveliness']): number {
  const [a, b] = SIT_RANGE[liveliness] ?? SIT_RANGE.normal;
  return a + rng() * (b - a);
}

/** Ocioso há mais que isso: cochila na mesa e para de passear. */
export const LONG_IDLE_MS = 10 * 60_000;

export function isLongIdle(status: AgentStatus, statusSince: number, now: number): boolean {
  return status === 'idle' && now - statusSince > LONG_IDLE_MS;
}

/**
 * Lugar de trabalho: mesa livre (por ordem de preferência); sem mesa, banqueta do canto de
 * reunião, depois poltrona/puff da sala e, por fim, um ponto em pé.
 */
export function chooseSeat(spots: readonly SpotDef[], isFree: (id: string) => boolean, _kind: AgentKind): SpotDef | null {
  const desks = spots.filter((s) => s.kind === 'desk' && isFree(s.id)).sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99));
  if (desks.length) return desks[0];
  for (const kind of ['stool', 'nook', 'stand'] as const) {
    const free = spots.find((s) => s.kind === kind && isFree(s.id));
    if (free) return free;
  }
  return null;
}

/** Corre para a mesa se estiver longe (ou sempre que precisa do usuário). Esperando um shell: só se estiver muito longe. */
export function shouldRun(pathTiles: number, mode: Mode): boolean {
  if (mode === 'wait') return pathTiles > 2;
  if (mode === 'work') return pathTiles > 12;
  if (mode === 'shell') return pathTiles > 20;
  return false;
}

/** É o último personagem (não saindo) pertencente à sala? */
export function isLastInRoom(roomId: string, selfId: string, chars: Iterable<{ id: string; roomId: string; leaving: boolean }>): boolean {
  for (const c of chars) if (c.id !== selfId && c.roomId === roomId && !c.leaving) return false;
  return true;
}

/** Sala pode ser desmontada: o servidor não a lista, ninguém dentro e luz apagada há algum tempo. */
export function canDismantle(r: { listed: boolean; occupants: number; lightOn: boolean; dark: boolean; unlistedForMs: number }, delayMs: number): boolean {
  return !r.listed && r.occupants === 0 && !r.lightOn && r.dark && r.unlistedForMs >= delayMs;
}

/**
 * Nível de luz (0–1) da animação de acender/apagar.
 * Acender: pisca algumas vezes antes de firmar. Apagar: leve tremida e fade de ~0,6s.
 */
export function lightLevel(on: boolean, elapsedMs: number): number {
  const e = Math.max(0, elapsedMs);
  if (on) {
    if (e < 70) return 0.75;
    if (e < 160) return 0.1;
    if (e < 220) return 0.9;
    if (e < 330) return 0.25;
    return Math.min(1, 0.25 + (e - 330) / 220);
  }
  if (e < 60) return 0.55;
  if (e < 120) return 0.95;
  return Math.max(0, 0.95 * (1 - (e - 120) / 480));
}

