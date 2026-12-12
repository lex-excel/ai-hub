// Что демонстрационный экран показывает из снимка (united). Одно правило для мира (sim.ts) и для счётчиков
// верхней панели (ui/topbar.ts): число на счётчике равно числу людей в офисе.
import type { OfficeSnapshot } from '../../../../shared/types';

/** Сессия без активности дольше этого не показывается (вместе с кабинетом, если в нём больше никого нет). */
export const PROJECT_IDLE_MS = 30 * 60_000;

/**
 * До какого момента кабинет остаётся на экране (Infinity — навсегда). Постоянные комнаты AI-Hub
 * не гаснут никогда. Другой остаётся, пока у кого-то из его агентов не прошло 30 минут с последнего события
 * (или с начала сессии).
 */
export function displayDeadlines(input: Pick<OfficeSnapshot, 'rooms' | 'agents'>, now: number): Map<string, number> {
  const expires = new Map(input.rooms.filter(room => room.persistent).map(room => [room.id, Infinity]));
  for (const agent of input.agents) {
    if (expires.get(agent.roomId) === Infinity) continue;
    const deadline = Math.max(agent.startedAt, agent.lastEventAt) + PROJECT_IDLE_MS;
    if (agent.status !== 'offline' && deadline > now) expires.set(agent.roomId, Math.max(expires.get(agent.roomId) ?? 0, deadline));
  }
  return expires;
}

/** Снимок только с тем, что показывается: кабинеты и агенты, прошедшие displayDeadlines. */
export function displayedSnapshot<T extends Pick<OfficeSnapshot, 'rooms' | 'agents'>>(input: T, now: number): T {
  const expires = displayDeadlines(input, now);
  return { ...input, rooms: input.rooms.filter((room) => expires.has(room.id)), agents: input.agents.filter((agent) => expires.has(agent.roomId)) };
}
