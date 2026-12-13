import { describe, expect, it } from 'vitest';
import { isPermanentStaff, modeFor } from './behavior';

describe('visibility of registered office agents', () => {
  it('puts an offline registered agent at its workstation without pretending to work', () => {
    for (const agent of [{ permanent: true }, { hubProfile: true }] as const) {
      expect(isPermanentStaff(agent)).toBe(true);
      expect(modeFor('offline', { kind: 'main', permanent: isPermanentStaff(agent) })).toBe('standby');
    }
  });

  it('allows a temporary session or a role removed from the snapshot to leave', () => {
    expect(isPermanentStaff({})).toBe(false);
    expect(modeFor('offline', { kind: 'main' })).toBe('leave');
    expect(modeFor('offline', { kind: 'main', permanent: true, missing: true })).toBe('leave');
  });

  it('preserves the real work, wait and idle states of a registered role', () => {
    const opts = { kind: 'main', permanent: true } as const;
    expect(modeFor('working', opts)).toBe('work');
    expect(modeFor('waiting', opts)).toBe('wait');
    expect(modeFor('idle', opts)).toBe('idle');
  });
});
