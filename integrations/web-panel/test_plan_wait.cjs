const assert=require('node:assert/strict'),React=require('react'),{renderToStaticMarkup}=require('react-dom/server')
const {buildCoordination,buildMapModel,Coordination,partitionPlanCards,planWorkflowState}=require('./test-bundle.cjs')
const {PlanRow}=require('./test-panel-bundle.cjs')
const now=Date.now(), stamp=new Date(now).toISOString()
const waiting={id:'P-0001',title:'Sample',status:'ACTIVE',effective:'WAITING',waiting:{on:'event',text:'night'},wait:{kind:'event',reason:'night',until:'2099-01-08 09:00'},tasks:['T-0001'],path:'plans/sample.md',work:{state:'running',label:'work'}}
const idle={id:'P-0002',title:'Idle but active',status:'ACTIVE',effective:'ACTIVE',waiting:{on:'agent'},tasks:[],path:'plans/idle.md'}
const task={id:'T-0001',status:'RUNNING',title:'Linked task',path:'tasks/sample.md'}
const snapshot={generated_at:stamp,plans:{items:[waiting,idle],recent:{items:[waiting,idle]},total:2,owner_total:0},tasks:{items:[task]},open_tasks:{items:[task],total:1}}
const o={status:'ok',generated_at:stamp,runs:[]}
const model=buildMapModel(snapshot,buildCoordination(snapshot,o,now))
assert.equal(model.planInfo.get(waiting.id).state,'event-wait')
assert.match(model.planInfo.get(waiting.id).label,/night/)
assert.equal(model.planInfo.get(idle.id).state,'wait')
// После согласованной унификации статусов ACTIVE без выполняемой задачи ожидает следующего шага.
assert.ok(model.planInfo.get(idle.id).label.includes('В ожидании'))
assert.equal(partitionPlanCards(snapshot).owner.length,0)
const stale={...snapshot,generated_at:new Date(now-300000).toISOString()}
assert.equal(buildMapModel(stale,buildCoordination(stale,o,now)).planInfo.get(waiting.id).state,'snapshot')
const row=renderToStaticMarkup(React.createElement(PlanRow,{item:waiting,onOpen:()=>{},workflow:planWorkflowState(waiting,partitionPlanCards(snapshot).cards)}))
assert.match(row,/В ожидании/);assert.match(row,/night/);assert.match(row,/2099-01-08 09:00/);assert.match(row,/overflow-wrap:anywhere/)
const idleRow=renderToStaticMarkup(React.createElement(PlanRow,{item:idle,onOpen:()=>{},workflow:planWorkflowState(idle,partitionPlanCards(snapshot).cards)}));assert.ok(idleRow.includes('В ожидании'))
const html=renderToStaticMarkup(React.createElement(Coordination,{tasks:snapshot,openCard:()=>{},readObservation:async()=>o}))
// Ожидающие планы находятся в нижней полосе, не в активных ветвях.
assert.match(html,/data-waiting-ids="P-0001,P-0002"/);assert.match(html,/data-plan="P-0001" data-workflow="waiting"/);assert.doesNotMatch(html,/night/) // reason is available in Pult row, compact floor shows only IDs
assert.match(html,/overflow-wrap:anywhere/)
console.log('PASS plan explicit/idle/stale/independent linked tasks, SSR reason/due and compact wrapping')
