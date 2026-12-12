import type { AgentInfo } from './types';

export function activeSchedule(agent: Pick<AgentInfo, 'schedule' | 'scheduleUntil'>, now = Date.now()): string | undefined {
  return !agent.scheduleUntil || Date.parse(agent.scheduleUntil) > now ? agent.schedule : undefined;
}
