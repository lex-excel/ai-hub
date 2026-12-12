import type { AgentInfo } from '../../../../shared/types';
import type { Appearance, Pose } from '../../art/api';

export const ORCHESTRATOR_SCALE = 1.3;
export const ORCHESTRATOR_MODELS = ['round', 'handoff', 'negotiation', 'escalation', 'observation'] as const;
export type OrchestratorModel = (typeof ORCHESTRATOR_MODELS)[number];

export const ORCHESTRATOR_ALLOWED_POSES = ['stand', 'walk', 'run', 'talk', 'read'] as const satisfies readonly Pose[];

export interface OrchestratorCandidate {
  id: string;
  roomId: string;
  status: AgentInfo['status'];
  available: boolean;
  conversing: boolean;
  sceneBusy: boolean;
  taskId?: string;
}

export interface OrchestratorPlan {
  model: OrchestratorModel;
  targetId?: string;
  roomId?: string;
  taskId?: string;
  pauseMs: number;
  /** Сценарий наблюдает за собеседником и показывает реакцию, но не меняет его очередь шагов. */
  touchesTargetPlan: false;
}

export interface OrchestratorContext {
  candidates: readonly OrchestratorCandidate[];
  rooms: readonly string[];
  homeRoomId: string;
}

export interface OrchestratorSeatState {
  atSpot: string | null;
  seated: boolean;
  sortY: number | null;
  homeSpot: string | null;
  standTile: { x: number; y: number } | null;
}

/**
 * Снимает следы рабочего места: оркестратор не садится за стол. Нужно и при
 * появлении профиля, и после fastForward, иначе он остаётся «за столом» с чужой
 * глубиной и без тени.
 */
export function resetOrchestratorSeat(ch: OrchestratorSeatState): void {
  ch.atSpot = null;
  ch.seated = false;
  ch.sortY = null;
  ch.homeSpot = null;
  ch.standTile = null;
}

export function isOrchestrator(info: Pick<AgentInfo, 'id' | 'name' | 'role' | 'hubProfile'>): boolean {
  const id = info.id.toLocaleLowerCase('ru-RU');
  if (id === 'orchestrator' || /(?:^|[:/_-])orchestrator(?:$|[:/_-])/.test(id)) return true;
  if (!info.hubProfile) return false;
  return /оркестратор|orchestrator/i.test(`${info.name} ${info.role}`);
}

export function orchestratorAppearance(base: Appearance): Appearance {
  return {
    ...base,
    hairStyle: 'side_part',
    topStyle: 'shirt_tie',
    top: '#232936',
    topAccent: '#8f2f3f',
    bottom: '#252a34',
    shoes: '#161a21',
    accessory: 'none',
    accessoryColor: '#20242d',
    lanyard: '#d2a94f',
  };
}

export function orchestratorTaskId(info: Pick<AgentInfo, 'id' | 'title' | 'activity' | 'tasks'>): string | undefined {
  const values = [info.id, info.title, info.activity?.text, info.activity?.detail, ...info.tasks.flatMap((task) => [task.id, task.title])];
  for (const value of values) {
    const hit = value && /\bT-\d{4,}\b/i.exec(value);
    if (hit) return hit[0].toUpperCase();
  }
  return undefined;
}

function candidateFor(model: OrchestratorModel, candidates: readonly OrchestratorCandidate[]): OrchestratorCandidate | undefined {
  const free = candidates.filter((candidate) => candidate.available && !candidate.sceneBusy);
  if (model === 'handoff') {
    return free.find((candidate) => candidate.status === 'working' && !!candidate.taskId)
      ?? free.find((candidate) => candidate.status === 'waiting' || candidate.status === 'idle')
      ?? free.find((candidate) => candidate.status === 'working');
  }
  if (model === 'negotiation') return candidates.find((candidate) => candidate.conversing && candidate.available);
  if (model === 'escalation') {
    return free.find((candidate) => candidate.status === 'waiting')
      ?? free.find((candidate) => candidate.status === 'idle')
      ?? candidates.find((candidate) => candidate.status === 'offline');
  }
  return undefined;
}

/**
 * Неблокирующий сценарный автомат. Модели идут по кругу; отсутствие цели превращает конкретный
 * сценарий в короткое наблюдение, поэтому персонаж не спамит попытками каждую отрисовку.
 */
export class OrchestratorController {
  private cursor = 0;
  private roomCursor = 0;
  private readyAt = 0;

  defer(until: number): void {
    this.readyAt = Math.max(this.readyAt, until);
  }

  next(now: number, context: OrchestratorContext): OrchestratorPlan | null {
    if (now < this.readyAt) return null;
    const model = ORCHESTRATOR_MODELS[this.cursor++ % ORCHESTRATOR_MODELS.length];
    const target = candidateFor(model, context.candidates);
    let roomId: string | undefined;
    if (model === 'round' && context.rooms.length) {
      const away = context.rooms.filter((id) => id !== context.homeRoomId);
      const rooms = away.length ? away : context.rooms;
      roomId = rooms[this.roomCursor++ % rooms.length];
    }
    const actualModel: OrchestratorModel = (model === 'handoff' || model === 'negotiation' || model === 'escalation') && !target
      ? 'observation'
      : model;
    const pauseMs = actualModel === 'observation' ? 12_000 : 16_000;
    this.readyAt = now + pauseMs;
    return {
      model: actualModel,
      ...(target ? { targetId: target.id, roomId: target.roomId, taskId: target.taskId } : roomId ? { roomId } : {}),
      pauseMs,
      touchesTargetPlan: false,
    };
  }
}
