import { mkdirSync, writeFileSync, utimesSync, renameSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from 'vitest';
import { pinAiHubRooms, readHubTaskBoard, roleHistoryPath, roleStates, RoleHistory, syncHubRoles, readHubTasks, readPlanStates, HubCardReadCache, observeAiHub, type TimedHubTask, type ParsedPlan } from './ai-hub';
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
    role.name = 'Дизайнер';
    role.role = 'Видео и дизайн';
    writeFileSync(path, JSON.stringify([role]));
    syncHubRoles(office, root, rooms, new Map());
    expect(office.get(id)).toMatchObject({ name:'Дизайнер', role:'Видео и дизайн', roomId, startedAt });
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
    // A card/history is context, not a role execution observation.
    expect(office.get(id)?.activity).toBeUndefined();
    expect(office.get(id)?.status).toBe('offline');
    expect(office.get(id)?.recent.map(x => x.text)).toContain('T-0099 planning');
    syncHubRoles(office, root, rooms, new Map(), history);
    expect(office.get(id)?.status).toBe('offline');
    expect(office.get(id)?.activity).toBeUndefined();
    expect(history.list('analyst').map(x=>x.title)).toContain('T-0099 planning');
    expect(history.list('analyst').map(x=>x.title)).toContain('T-0240 planning');
  } finally {
    tmp.cleanup();
  }
});

// Cache must never infer live work from stale data. All fixtures are local and invented.
test('terminal cache reduces reads and invalidates revisions, failure and TTL',async()=>{
  const tmp=tempDir();try{
    const root=tmp.dir,tasks=join(root,'tasks'),plans=join(root,'plans');mkdirSync(tasks);mkdirSync(plans);
    let clock=Date.now();const old=new Date(clock-3600000);
    const write=(id:string,status:string)=>{const path=join(tasks,id+'.md');writeFileSync(path,`---\nid: ${id}\nlevel: L1\nstatus: ${status}\n---\nfixture`);utimesSync(path,old,old)};
    write('T-0001','COMPLETED');write('T-0002','RUNNING');write('T-0003','FAILED');
    const plan=join(plans,'P-0001.md');writeFileSync(plan,'---\nid: P-0001\nstatus: DONE\ntasks: T-0001\n---\n');
    const tc=new HubCardReadCache<TimedHubTask>(()=>clock),pc=new HubCardReadCache<ParsedPlan>(()=>clock);
    let baseline=await readHubTasks(tasks);let current=await readHubTasks(tasks,tc);expect(current).toEqual(baseline);
    await readPlanStates(root,current,pc);await readHubTasks(tasks,tc);await readPlanStates(root,current,pc);
    expect(tc.metrics.cacheHits).toBe(1);expect(pc.metrics.cacheHits).toBe(1);expect(tc.metrics.openReads).toBe(5);
    write('T-0001','RUNNING');current=await readHubTasks(tasks,tc);expect(current.get('T-0001')?.stage).toBe('RUNNING');
    writeFileSync(plan,'---\nid: P-0001\nstatus: ACTIVE\ntasks: T-0001\n---\n');expect((await readPlanStates(root,current,pc))[0]?.status).toBe('В работе');
    write('T-0001','COMPLETED');await readHubTasks(tasks,tc);const previous=tc.metrics.openReads;clock+=91000;await readHubTasks(tasks,tc);expect(tc.metrics.openReads-previous).toBe(3);
    writeFileSync(join(tasks,'T-0001.md'),'broken');expect((await readHubTasks(tasks,tc)).get('T-0001')).toBeUndefined();
  }finally{tmp.cleanup()}
});

test('actual Office observer reopens archived cards and shows offline then recovery',async()=>{
  const tmp=tempDir();let stop:(()=>void)|undefined;try{
    const root=tmp.dir,tasks=join(root,'tasks'),plans=join(root,'plans');mkdirSync(tasks);mkdirSync(plans);mkdirSync(join(root,'agents'));writeFileSync(join(root,'agents','office.json'),'[]');
    const card=join(tasks,'T-0001.md');const write=(status:string)=>writeFileSync(card,`---\nid: T-0001\nlevel: L1\nstatus: ${status}\n---\nfixture`);
    write('COMPLETED');const old=new Date(Date.now()-3600000);utimesSync(card,old,old);
    const office=new Office({names:new NameStore(null),version:'t',startedAt:1,accounts:()=>[],sources:()=>[],accountName:()=>undefined,terminal:false});
    const id='ai-hub-task-T-0001';const wait=async(check:()=>boolean)=>{const until=Date.now()+2500;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}throw Error('Office observer did not update')};
    stop=observeAiHub(office,root,undefined,25);await new Promise(r=>setTimeout(r,150));expect(office.get(id)).toBeUndefined();
    write('RUNNING');await wait(()=>office.get(id)?.status==='working');renameSync(tasks,tasks+'-offline');await wait(()=>office.get(id)?.status==='offline');
    renameSync(tasks+'-offline',tasks);await wait(()=>office.get(id)?.status==='working');
  }finally{stop?.();await new Promise(r=>setTimeout(r,100));tmp.cleanup()}
});
