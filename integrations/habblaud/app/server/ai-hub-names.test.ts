import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from 'vitest';
import { pinAiHubRooms, readHubTaskBoard, roleHistoryPath, roleStates, RoleHistory, syncHubRoles } from './ai-hub';
import { NameStore } from './model/names';
import { Office } from './model/office';
import { tempDir } from './test/fixtures';

test('active role label follows the registry without resetting the character', () => {
  const tmp = tempDir();
  const root = tmp.dir;
  try {
    mkdirSync(join(root, 'agents'));
    const office = new Office({
      names: new NameStore(null), version: 't', startedAt: 1,
      accounts: () => [], sources: () => [], accountName: () => undefined, terminal: false,
    });
    const rooms = pinAiHubRooms(office, root);
    const role = { id:'creative-producer', name:'Старое имя', role:'Видео', profile:'creative-producer.md', room:'work', source:'role' };
    const path = join(root, 'agents', 'office.json');
    writeFileSync(path, JSON.stringify([role]));
    syncHubRoles(office, root, rooms, new Map());
    const id = 'ai-hub-role-creative-producer';
    const initial = office.get(id)!;
    expect(initial.name).toBe('Старое имя');
    const roomId = initial.roomId;
    const startedAt = initial.startedAt;
    role.name = 'Креатор';
    role.role = 'Видео и дизайн';
    writeFileSync(path, JSON.stringify([role]));
    syncHubRoles(office, root, rooms, new Map());
    expect(office.get(id)).toMatchObject({ name:'Креатор', role:'Видео и дизайн', roomId, startedAt });
    expect(office.get(id)).toBe(initial);
  } finally {
    tmp.cleanup();
  }
});

test('task board exposes stage history but not a restricted title or project', async () => {
  const tmp = tempDir();
  try {
    for (const [id, level] of [['T-0001', 'L1'], ['T-0002', 'L3']]) {
      writeFileSync(join(tmp.dir, id + '.md'), [
        '---', 'id: ' + id, 'title: example title', 'project: example-project',
        'level: ' + level, 'status: WAITING_APPROVAL', 'assignee: local', '---',
        '## История', '- 2026-12-13 10:00 — статус → WAITING_APPROVAL (local)',
        '- 2026-12-13 10:01 — заметка — private content (local)',
      ].join('\n'));
    }
    const [restricted, visible] = await readHubTaskBoard(tmp.dir);
    expect(restricted).toMatchObject({ id: 'T-0002', stage: 'WAITING_APPROVAL' });
    expect(restricted?.title).toBeUndefined();
    expect(restricted?.project).toBeUndefined();
    expect(restricted?.history.map(e => e.label)).toEqual(['Добавлена заметка', 'Ждёт согласования']);
    expect(JSON.stringify(restricted)).not.toContain('private content');
    expect(visible).toMatchObject({ id: 'T-0001', title: 'example title', project: 'example-project' });
  } finally {
    tmp.cleanup();
  }
});


test('a draft plan does not mark the analyst as working', () => {
  const role = roleStates([], [{ id: 'P-0034', stage: 'DRAFT' }], { stage: 'ok', ageHours: 0 }).get('analyst');
  expect(role?.status).toBe('idle');
  expect(role?.title).toContain('P-0034');
  expect(role?.workKey).toBeUndefined();
});

test('role history is preserved but never becomes current after restart', () => {
  const tmp = tempDir();
  try {
    const root = tmp.dir;
    mkdirSync(join(root, 'agents'));
    writeFileSync(join(root, 'agents', 'office.json'), JSON.stringify([
      { id: 'analyst', name: 'Analyst', role: 'Planning', profile: 'analyst.md', room: 'work', source: 'role' },
    ]));
    const office = new Office({
      names: new NameStore(null), version: 't', startedAt: 1,
      accounts: () => [], sources: () => [], accountName: () => undefined, terminal: false,
    });
    const rooms = pinAiHubRooms(office, root);
    const history = new RoleHistory(roleHistoryPath(root));
    history.add('analyst', { at: 123, role: 'analyst', workKey: 'analyst:task:T-0099:PLANNING',
      title: 'T-0099 planning', kind: 'plan', icon: 'plan' });
    const current = { status: 'working', title: 'T-0240 planning',
      workKey: 'analyst:task:T-0240:PLANNING', kind: 'plan', icon: 'plan' } as const;
    history.add('analyst', { ...current, at: 456, role: 'analyst' });
    const id = 'ai-hub-role-analyst';
    syncHubRoles(office, root, rooms, new Map([['analyst', current]]), history);
    expect(office.get(id)?.activity?.text).toBe('T-0240 planning');
    expect(office.get(id)?.recent.map(x => x.text)).toContain('T-0099 planning');
    syncHubRoles(office, root, rooms, new Map(), history);
    expect(office.get(id)?.status).toBe('idle');
    expect(office.get(id)?.activity).toBeUndefined();
    expect(history.list('analyst')).toHaveLength(2);
  } finally {
    tmp.cleanup();
  }
});
