import { describe, expect, it } from 'vitest';
import { boardPulse } from './hub-pulse';

describe('AI-Hub pulse', () => {
  it('separates decisions, errors, active cards, and planning without inventing status', () => {
    const tasks = ['WAITING_APPROVAL', 'BLOCKED', 'FAILED', 'RUNNING', 'REVIEW', 'QUEUED', 'PLANNING',
      'DEFERRED', 'COMPLETED', 'CANCELLED', 'UNKNOWN', 'constructor'].map((stage, i) => ({
        id: 'T-' + String(i + 1).padStart(4, '0'), stage, sourceAt: i + 1,
      }));
    expect(boardPulse(tasks).counts).toEqual({ decision: 1, issues: 2, active: 2, queue: 2 });
    expect(boardPulse.matches('FAILED', 'decision')).toBe(false);
    expect(boardPulse.matches('FAILED', 'issues')).toBe(true);
    expect(boardPulse.matches('UNKNOWN', 'all')).toBe(true);
  });
  it('shows fresh card modifications first, excludes unknown times and leaves board order alone', () => {
    const tasks = [
      { id: 'T-0003', stage: 'COMPLETED', sourceAt: 100 },
      { id: 'T-0002', stage: 'RUNNING', sourceAt: 200 },
      { id: 'T-0001', stage: 'BLOCKED', sourceAt: NaN },
    ];
    expect(boardPulse(tasks, 1).recent.map(t => t.id)).toEqual(['T-0002']);
    expect(boardPulse(tasks).recent.map(t => t.id)).toEqual(['T-0002', 'T-0003']);
    expect(tasks[0]?.id).toBe('T-0003');
  });
});
