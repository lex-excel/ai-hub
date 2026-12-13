import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from 'vitest';
import { pinAiHubRooms, syncHubRoles } from './ai-hub';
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
