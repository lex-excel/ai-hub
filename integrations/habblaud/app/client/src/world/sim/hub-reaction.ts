// Реакции семьи офиса на состояние хаба — чистые функции без DOM, тестируются отдельно.
//
// Источник сигнала — персонажи задач AI-Hub (id `ai-hub-task-T-XXXX`, см. server/ai-hub.ts).
// Клиент уже получает статус и текст стадии карточки, поэтому сценарий не требует
// изменения протокола и не использует названия карточек (L2+ данные).
import type { AgentStatus } from '../../../../shared/types';

export type HubReactionKind = 'approval' | 'trouble' | 'review';

export interface HubTaskSignal {
  /** Номер карточки: `T-0163`. */
  id: string;
  status: AgentStatus;
  /** Когда статус установлен (epoch ms) — по нему считается срок ожидания. */
  statusSince: number;
  /** Текст стадии из карточки: «Ждёт согласования · Codex». */
  stage?: string;
}

export interface HubReaction {
  kind: HubReactionKind;
  taskId: string;
  /** Текст стадии как его показывает офис, без интерпретации. */
  stage: string;
  waitedMs: number;
}

/** Между двумя визитами директора — не чаще раза в 90 секунд. */
export const HUB_REACTION_GAP_MS = 90_000;
/** К одной и той же карточке — не чаще раза в 25 минут. */
export const HUB_REACTION_REPEAT_MS = 25 * 60_000;

/** Стадии в порядке важности: сначала ждущие решения, потом сбои, потом проверка. */
const STAGES: readonly { prefix: string; kind: HubReactionKind; priority: number }[] = [
  { prefix: 'Ждёт согласования', kind: 'approval', priority: 0 },
  { prefix: 'Заблокирована', kind: 'trouble', priority: 1 },
  { prefix: 'Ошибка', kind: 'trouble', priority: 1 },
  { prefix: 'На проверке', kind: 'review', priority: 2 },
];

function priorityOf(kind: HubReactionKind): number {
  return STAGES.find((stage) => stage.kind === kind)?.priority ?? 9;
}

/** Тип реакции по тексту стадии; неизвестный текст реакции не даёт. */
export function stageKind(stage: string | undefined): HubReactionKind | undefined {
  if (!stage) return undefined;
  return STAGES.find((entry) => stage.startsWith(entry.prefix))?.kind;
}

/** Память визитов: кого уже навещали и когда был прошлый визит. */
export class HubReactionBook {
  private readonly seen = new Map<string, number>();
  private lastAt = Number.NEGATIVE_INFINITY;

  due(now: number): boolean {
    return now - this.lastAt >= HUB_REACTION_GAP_MS;
  }

  handled(taskId: string, now: number): boolean {
    const at = this.seen.get(taskId);
    return at !== undefined && now - at < HUB_REACTION_REPEAT_MS;
  }

  remember(reaction: HubReaction, now: number): void {
    this.seen.set(reaction.taskId, now);
    this.lastAt = now;
  }
}

/**
 * Выбирает, к какой карточке идти: самая важная стадия, при равенстве — та, что ждёт дольше.
 * Возвращает undefined, если ждущих задач нет, пауза ещё не прошла или все карточки уже навещали.
 */
export function pickHubReaction(tasks: readonly HubTaskSignal[], now: number,
  book: HubReactionBook): HubReaction | undefined {
  if (!book.due(now)) return undefined;
  const candidates: (HubReaction & { priority: number })[] = [];
  for (const task of tasks) {
    if (task.status !== 'waiting') continue;
    const kind = stageKind(task.stage);
    if (!kind || book.handled(task.id, now)) continue;
    candidates.push({
      kind,
      taskId: task.id,
      stage: task.stage ?? '',
      waitedMs: Math.max(0, now - task.statusSince),
      priority: priorityOf(kind),
    });
  }
  if (!candidates.length) return undefined;
  candidates.sort((left, right) => left.priority - right.priority || right.waitedMs - left.waitedMs
    || left.taskId.localeCompare(right.taskId, undefined, { numeric: true }));
  const { priority: _priority, ...reaction } = candidates[0]!;
  return reaction;
}

/** Срок ожидания для реплики: «меньше минуты», «12 мин», «2 ч 15 мин». */
export function waitedLabel(ms: number): string {
  const minutes = Math.max(0, Math.floor(ms / 60_000));
  if (minutes < 1) return 'меньше минуты';
  if (minutes < 60) return `${minutes} мин`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} ч ${rest} мин` : `${hours} ч`;
}

export interface HubSceneLines {
  /** Реплика директора при подходе. */
  lead: string;
  /** Ответ персонажа задачи. */
  answer: string;
  /** Чем директор заканчивает разговор. */
  reply: string;
}

export function hubSceneLines(reaction: HubReaction): HubSceneLines {
  const waited = waitedLabel(reaction.waitedMs);
  switch (reaction.kind) {
    case 'approval':
      return {
        lead: `Нужно решение: ${reaction.taskId}.`,
        answer: `${reaction.stage}. Жду ${waited}.`,
        reply: 'Смотрю. Вернусь с решением.',
      };
    case 'trouble':
      return {
        lead: `Что мешает, ${reaction.taskId}?`,
        answer: `${reaction.stage}. Стоим ${waited}.`,
        reply: 'Помогу разобраться — оставайся на связи.',
      };
    case 'review':
      return {
        lead: `Как проверка по ${reaction.taskId}?`,
        answer: `${reaction.stage}. Проверяю ${waited}.`,
        reply: 'Отмечу, что посмотрел.',
      };
  }
}

/** Кто из директоров идёт: первый — решения, второй — сбои и проверка. */
export function directorFor(kind: HubReactionKind): 0 | 1 {
  return kind === 'approval' ? 0 : 1;
}

/** Значок над персонажем задачи, к которому подошли. */
export function emojiFor(kind: HubReactionKind): string {
  return kind === 'trouble' ? '⚠️' : kind === 'approval' ? '🙋' : '🔍';
}
