// Summarize only observed card stages; a running card is not a model invocation.
export type PulseFilter = 'all' | 'decision' | 'issues' | 'active' | 'queue';
type PulseTask = { id: string; stage: string; sourceAt: number };
const stageFilters: Record<string, Exclude<PulseFilter, 'all'>> = {
  WAITING_APPROVAL: 'decision', BLOCKED: 'issues', FAILED: 'issues',
  RUNNING: 'active', REVIEW: 'active', QUEUED: 'queue', PLANNING: 'queue',
};

export function boardPulse<T extends PulseTask>(tasks: readonly T[], recentLimit = 5) {
  const counts = { decision: 0, issues: 0, active: 0, queue: 0 };
  for (const task of tasks) {
    const key = Object.hasOwn(stageFilters, task.stage) ? stageFilters[task.stage] : undefined;
    if (key) counts[key]++;
  }
  const recent = tasks.filter(t => Number.isFinite(t.sourceAt) && t.sourceAt > 0)
    .sort((a, b) => b.sourceAt - a.sourceAt || b.id.localeCompare(a.id, 'en', { numeric: true }))
    .slice(0, recentLimit);
  return { counts, recent };
}
export namespace boardPulse {
  export function matches(stage: string, filter: PulseFilter): boolean {
    return filter === 'all' || (Object.hasOwn(stageFilters, stage) && stageFilters[stage] === filter);
  }
}
