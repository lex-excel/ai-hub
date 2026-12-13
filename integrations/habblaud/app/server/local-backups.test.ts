import { expect, test } from 'vitest';
import { localBackupView, parseLocalBackup } from './local-backups';

const now = Date.parse('2026-12-13T14:00:00Z');
const day = 24 * 3600 * 1000;
test('uses only projected local results; leaves paths and project names out', () => {
  const run = parseLocalBackup({
    last_result: 'ok', last_run: '2026-12-13T12:45:00Z', last_ok: '2026-12-13T12:46:00Z', destination: 'private',
  });
  expect(Object.keys(run!)).toEqual(['result', 'lastRun', 'lastOk']);
  expect(localBackupView(run, now)).toMatchObject({ status: 'idle', title: expect.stringContaining('запуск успешен') });
});
test('bad, stale, absent and future status cannot be presented as success or as host reachability', () => {
  expect(localBackupView({ result: 'error', lastRun: now, lastOk: now - day }, now).status).toBe('waiting');
  expect(localBackupView({ result: 'ok', lastRun: now, lastOk: now - 2 * day }, now).status).toBe('waiting');
  expect(localBackupView({ result: 'ok', lastRun: now }, now).status).toBe('waiting');
  expect(localBackupView(undefined, now)).toEqual({ status: 'offline', title: 'Локальные копии · отчёт недоступен' });
  expect(localBackupView({ result: 'ok', lastRun: now + day, lastOk: now + day }, now).status).toBe('offline');
});
