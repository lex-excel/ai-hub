const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const source = fs.readFileSync(path.join(__dirname, '../integrations/web-panel/coordination.js'), 'utf8')
  .replace(/^import .*$/gm, '').replace(/^export /gm, '')
const {buildCoordination} = vm.runInNewContext(source + '\n;({buildCoordination})', {React: {memo: fn => fn}})
const now = Date.parse('2026-12-24T15:00:00Z')
const time = age => new Date(now - age).toISOString()
const card = (id, status) => ({id, status, title: 'Same title', project: 'same'})
const tasks = {
  generated_at: time(0), tasks: {items: [card('T-0400', 'RUNNING'), card('T-0401', 'RUNNING'), card('T-0402', 'QUEUED')]},
  plans: {items: [
    {id: 'P-0100', status: 'ACTIVE', tasks: ['T-0400']}, {id: 'P-0101', status: 'ACTIVE', tasks: ['T-0401']},
    {id: 'P-0102', status: 'ACTIVE', title: 'Same title', project: 'same', tasks: []},
  ]},
}
const run = (id, task, kind, age = 0, extra = {}) => {
  const latest = {run_id: id, task_id: task, kind, observed_at: time(age),
    requested_model: 'same-model', confirmed_model: null, ...extra}
  return {latest, events: [latest]}
}
const observed = runs => ({status: 'ok', generated_at: time(0), runs})
const a = run('actual-1', 'T-0400', 'start')
const b = run('actual-2', 'T-0401', 'heartbeat')
let graph = buildCoordination(tasks, observed([a, b]), now)
assert.equal(graph.visible.map(x => x.key).join(), 'run:actual-1,run:actual-2')
assert.equal(graph.visible.map(x => x.status).join(), 'active,active')
assert.equal(graph.visible.map(x => x.plans[0]?.id).join(), 'P-0100,P-0101')
assert.equal(graph.visible[0].event.confirmed_model, null)
assert.equal(graph.extra[0].key, 'task:T-0402')
assert.equal(graph.extra[0].plans.length, 0)
assert.equal(graph.extra[0].status, 'unobserved')
assert.equal(graph.extra[0].event, undefined)

graph = buildCoordination(tasks, observed([]), now)
assert.equal(graph.branches.every(item => item.status === 'unobserved' && !item.event), true)
assert.equal(graph.idle, false)
graph = buildCoordination({...tasks, tasks: {items: []}}, observed([]), now)
assert.equal(graph.idle, true)
assert.equal(graph.visible.length, 0)
graph = buildCoordination(tasks, observed([run('actual-1', 'T-0400', 'heartbeat', 90_001)]), now)
assert.equal(graph.branches.find(x => x.key === 'run:actual-1').status, 'stale')
graph = buildCoordination(tasks, {...observed([a]), status: 'unavailable'}, now)
assert.equal(graph.sourceFresh, false)
assert.equal(graph.branches.find(x => x.key === 'run:actual-1').status, 'stale')
graph = buildCoordination(tasks, observed([
  run('actual-1', 'T-0400', 'finish', 0, {receipt_written: true, ok: true}), b,
  run('actual-3', 'T-0402', 'launch_error', 0, {receipt_written: true, ok: false}),
]), now)
assert.equal(graph.visible.map(x => x.status).join(), 'active,returned')
assert.equal(graph.visible[1].task.status, 'RUNNING')
assert.equal(graph.extra[0].status, 'launch_error')
assert.equal(buildCoordination(tasks, observed([run('actual-1', 'T-0400', 'error')]), now).visible[0].status, 'error')
assert.equal(buildCoordination(tasks, observed([run('actual-1', 'T-0400', 'finish')]), now).visible[0].status, 'unknown')
assert.equal(buildCoordination({...tasks, generated_at: time(91_000)}, observed([]), now).tasksFresh, false)
console.log('Coordination graph: parallel, explicit links, overflow, idle, missing/stale observations, error and persisted receipt')

const closed = {generated_at: time(0), tasks: {items: [card('T-0400','COMPLETED')]}}
assert.equal(buildCoordination(closed, observed([run('old','T-0400','heartbeat',91_000)]),now).idle,true)
graph=buildCoordination(tasks,observed([run('old','T-0400','finish',91_000,{receipt_written:true,ok:true})]),now)
assert.equal(graph.branches.filter(x=>x.taskId==='T-0400').length,1)
assert.equal(graph.branches.find(x=>x.taskId==='T-0400').status,'unobserved')
console.log('Closed stale run drops; historical receipt never duplicates current workflow.')

const linked = {generated_at:time(0),tasks:{items:[card('T-0001','RUNNING'),card('T-0002','RUNNING'),card('T-0003','RUNNING')]},plans:{items:[{id:'P-0001',status:'ACTIVE',title:'Explicit plan',tasks:['T-0003']}]}}
assert.equal(buildCoordination(linked,observed([]),now).visible[0].taskId,'T-0003')
assert.equal(buildCoordination(linked,observed([run('confirmed','T-0001','start')]),now).visible[0].taskId,'T-0001')
console.log('Explicit linked running priority, confirmed process remains first.')
