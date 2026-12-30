import {roleState} from './role-state'
import * as React from 'react'

const h = React.createElement
export const TASK_SNAPSHOT_TTL = 90_000
const TTL = TASK_SNAPSHOT_TTL
const FUTURE = 5_000
const WORKFLOW = new Set(['RUNNING', 'QUEUED', 'WAITING_APPROVAL', 'REVIEW', 'BLOCKED', 'PLANNING'])
const EXECUTING = new Set(['start', 'heartbeat'])
const TASK_ID = /^T-[0-9]{4,12}$/
const PLAN_ID = /^P-[0-9]{4,12}$/
const DIRECT_LABEL = {
  checking: 'Идёт проверка', result_ready: 'Результат готов', accepted: 'Передача принята', running: 'Клиент сообщил о работе',
  unknown_status: 'Статус неизвестен', completed: 'Работа исполнителя завершена', failed: 'Ошибка исполнителя',
}
const EVENT_LABEL = {
  ...DIRECT_LABEL,
  start: 'Запуск наблюдается', heartbeat: 'Связь с процессом', finish: 'Квитанция сохранена',
  error: 'Выполнение завершилось ошибкой', blocked: 'Запуск заблокирован', launch_error: 'Ошибка запуска',
}
const BRANCH_LABEL = {
  ...DIRECT_LABEL,
  active: 'Процесс запущен', stale: 'Статус неизвестен', returned: 'Квитанция сохранена',
  error: 'Ошибка выполнения', blocked: 'Запуск заблокирован', launch_error: 'Ошибка запуска',
  unobserved: 'Исполнитель не наблюдается',
}
const WORKFLOW_LABEL = {
  RUNNING: 'В работе', QUEUED: 'В очереди', WAITING_APPROVAL: 'Ждёт решения', REVIEW: 'На проверке',
  BLOCKED: 'Заблокирована', PLANNING: 'Планируется', COMPLETED: 'Завершена', FAILED: 'Ошибка',
  CANCELLED: 'Отменена', DEFERRED: 'Отложена',
}
const items = value => Array.isArray(value) ? value : []
const fresh = (stamp, now) => {
  const age = now - Date.parse(stamp)
  return age >= -FUTURE && age <= TTL
}
// Independent task snapshot transport status: no balance fallback may prove live work.
export function validTaskSnapshot(snapshot){
  return !!snapshot&&typeof snapshot.generated_at==='string'&&Number.isFinite(Date.parse(snapshot.generated_at))&&Array.isArray(snapshot.tasks?.items)&&Array.isArray(snapshot.open_tasks?.items)&&Array.isArray(snapshot.plans?.items)
}
export function taskSnapshotFresh(snapshot,now=Date.now()){
  return snapshot?.task_read_failed!==true&&fresh(snapshot?.generated_at,now)
}
export function lastKnownTaskSnapshot(snapshot,readStatus){
  return readStatus==='ok'?snapshot:{...(snapshot||{}),task_read_failed:true}
}
const clock = stamp => new Date(stamp).toLocaleString('ru-RU', {
  day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
})

// Shared workflow palette: card lifecycle, not proof of executor presence.
export const WORKFLOW_PALETTE=Object.freeze({owner:'#f5bd59',running:'#51e59a',waiting:'#a78bfa',deferred:'#8798ad',terminal:'#6b7280',unknown:'#b0bac8'})
export const WORKFLOW_NAMES=Object.freeze({owner:'Ждут меня',running:'В работе',waiting:'В ожидании',deferred:'Отложенные',terminal:'Завершено',unknown:'Статус неизвестен'})
export function workflowBucket(state){return ['event','pending'].includes(state)?'waiting':state}
export function workflowColor(state){return WORKFLOW_PALETTE[workflowBucket(state)]||WORKFLOW_PALETTE.unknown}
export function workflowLabel(state){return WORKFLOW_NAMES[workflowBucket(state)]||WORKFLOW_NAMES.unknown}
export function workflowCardLabel(state,kind='task'){return workflowBucket(state)==='deferred'?(kind==='plan'?'Отложен':'Отложена'):workflowLabel(state)}
export function taskWorkflowState(t) {
  if(!t)return 'unknown'
  if(t.status==='RUNNING')return t.wait?.kind==='event'&&typeof t.wait.reason==='string'&&t.wait.reason.trim()?'event':'running'
  if(['REVIEW','WAITING_APPROVAL'].includes(t.status))return 'owner'
  if(t.status==='DEFERRED')return 'deferred'
  if(['QUEUED','PLANNING','BLOCKED'].includes(t.status))return 'pending'
  if(['COMPLETED','FAILED','CANCELLED'].includes(t.status))return 'terminal'
  return 'unknown'
}
export function planWorkflowState(p,cards) {
  if(!p)return 'unknown'
  if(p.status==='PAUSED')return 'deferred'
  if(['DONE','CANCELLED','REJECTED'].includes(p.status))return 'terminal'
  if(p.waiting?.on==='owner'||p.status==='DRAFT')return 'owner'
  if(p.status!=='ACTIVE'&&p.effective!=='ACTIVE')return 'unknown'
  if(p.wait?.kind==='event'&&p.wait.reason)return 'event'
  return items(p.tasks).some(id=>taskWorkflowState(cards.get(id))==='running')?'running':'event'
}
export function partitionPlanCards(snapshot) {
  const plans = items(snapshot?.plans?.items)
  const cards=new Map([...items(snapshot?.tasks?.items),...items(snapshot?.open_tasks?.items)].map(c=>[c.id,c]))
  const owner=plans.filter(p=>planWorkflowState(p,cards)==='owner')
  const active=plans.filter(p=>['running','event'].includes(planWorkflowState(p,cards)))
  const working=active.filter(p=>planWorkflowState(p,cards)==='running')
  const waiting=active.filter(p=>planWorkflowState(p,cards)==='event')
  const total = Number(snapshot?.plans?.total) || plans.length
  const ownerTotal = Number(snapshot?.plans?.owner_total) || owner.length
  return {plans, owner, active, working, waiting, cards, ownerTotal, activeTotal: Math.max(active.length, total - ownerTotal)}
}

export function buildCoordination(snapshot, observation, now = Date.now()) {
  const tasksFresh = taskSnapshotFresh(snapshot,now)
  const sourceFresh = observation?.status === 'ok' && fresh(observation.generated_at, now)
  const byTask = new Map()
  const relations = new Map()
  for (const card of [...items(snapshot?.tasks?.items), ...items(snapshot?.open_tasks?.items)]) {
    if (TASK_ID.test(card?.id)) byTask.set(card.id, card)
  }
  for (const plan of partitionPlanCards(snapshot).plans) {
    if (!PLAN_ID.test(plan?.id)) continue
    for (const taskId of items(plan.tasks)) {
      if (typeof taskId !== 'string' || !TASK_ID.test(taskId)) continue
      if (!relations.has(taskId)) relations.set(taskId, new Map())
      relations.get(taskId).set(plan.id, plan)
    }
  }

  const observedTasks = new Set()
  const runs = new Map()
  for (const run of items(observation?.runs)) {
    const event = run?.latest
    if (!event || !TASK_ID.test(event.task_id) || !/^[A-Za-z0-9_-]{1,120}$/.test(event.run_id)
        || !Object.hasOwn(EVENT_LABEL, event.kind)) continue
    const task = byTask.get(event.task_id)
    const recent = fresh(event.observed_at, now)
    const direct = event.source === 'direct'
    if (direct !== Object.hasOwn(DIRECT_LABEL, event.kind)) continue
    if(direct&&deepSeekWorker(event.worker)&&items(observation?.runs).some(x=>x.latest?.task_id===event.task_id&&x.latest.run_id!==event.run_id&&Date.parse(x.latest.observed_at)>=Date.parse(event.observed_at)))continue
    const executing = EXECUTING.has(event.kind) || (direct && !['completed', 'failed'].includes(event.kind))
    if (!recent && (!executing || !WORKFLOW.has(task?.status))) continue
    const status = direct ? (executing && !(sourceFresh && recent) ? 'stale' : event.kind)
      : executing ? (sourceFresh && recent ? 'active' : 'stale')
      : event.kind === 'finish' && event.receipt_written === true && event.ok === true ? 'returned'
      : event.kind === 'finish' ? 'unknown' : event.kind
    runs.set(event.run_id, {
      key: 'run:' + event.run_id, taskId: event.task_id, task, event, status,
      plans: [...(relations.get(event.task_id)?.values() || [])],
      history: items(run.events),
    })
    observedTasks.add(event.task_id)
  }
  const branches = [...runs.values()]
  for (const [taskId, task] of byTask) {
    if (WORKFLOW.has(task.status) && !observedTasks.has(taskId)) {
      branches.push({
        key: 'task:' + taskId, taskId, task, plans: [...(relations.get(taskId)?.values() || [])],
        status: sourceFresh ? 'unobserved' : 'unknown', history: [],
      })
    }
  }
  const priority = {checking: 0, result_ready: 1, accepted: 0, running: 0, completed: 1, failed: 2, unknown_status: 3, active: 0, returned: 1, error: 2, launch_error: 2, blocked: 2, stale: 3, unobserved: 4, unknown: 4}
  branches.sort((a, b) => priority[a.status] - priority[b.status]
    || Number(b.task?.status === 'RUNNING' && b.plans.length > 0) - Number(a.task?.status === 'RUNNING' && a.plans.length > 0)
    || (Date.parse(b.event?.observed_at) || 0) - (Date.parse(a.event?.observed_at) || 0)
    || a.key.localeCompare(b.key))
  return {
    branches, visible: branches.slice(0, 2), extra: branches.slice(2), sourceFresh, tasksFresh,
    idle: sourceFresh && tasksFresh && !observation.truncated && branches.length === 0,
  }
}

const points = Array.from({length: 100}, (_, i) => {
  const angle = i * 2.399963
  const radius = Math.sqrt((i + 0.5) / 100)
  return [150 + Math.cos(angle) * radius * 97, 134 + Math.sin(angle) * radius * 81]
})
const edges = points.flatMap(([x, y], i) => points.slice(i + 1).flatMap(([a, b], j) =>
  Math.hypot(x - a, y - b) < (i < 22 && j + i < 33 ? 44 : 20)
    ? ['M' + x.toFixed(1) + ' ' + y.toFixed(1) + 'L' + a.toFixed(1) + ' ' + b.toFixed(1)] : []))
export const Core = React.memo(function Core({large,roleNodesJson='[]',dotJson='null',dotState='unknown',dotEpoch=null,dotProofJson='null',dotUnconfirmedAt=null,dotUnconfirmedTasks=0,deepSeekJson='[]',openCard,energized=false,display=false}) {
  const dot=JSON.parse(dotJson)
  const directSeek=JSON.parse(deepSeekJson)
  const dotSlot=React.useRef(null)
  const unconfirmed=!dot&&Number.isFinite(dotUnconfirmedAt)
  // A real standalone orchestrator also connects to the core.
  useDotPresence(dotSlot,!!dot,dotState,dotEpoch,dot?.members||null,JSON.parse(dotProofJson),false)
  return h('div', {className: 'ahpc-core' + (large ? ' ahpc-core-large' : '')+(dot?' ahpc-core-dot':'')+(directSeek.length?' ahpc-core-whale':'')+(directSeek.length&&(dot||unconfirmed)?' whale-with-dot':'')+(energized||dot||directSeek.length?' ahpc-core-energized':'')},
    h('div',{className:'coreDotSlot',ref:dotSlot,key:'dot-slot','data-live':dot?'yes':'no','data-unconfirmed':unconfirmed?'yes':undefined,'data-dot-epoch':dot?dotEpoch:undefined},dot&&h(DotCoordinatorNode,{...dot,openCard,display,key:'dot'}),unconfirmed&&h('div',{className:'dotUnconfirmed','data-last-dot-tasks':dotUnconfirmedTasks||undefined,'data-last-dot-status':'running',title:display?undefined:(dotUnconfirmedTasks?'Карточка в работе, последнее подтверждение: ':'Последнее подтверждение: ')+clock(dotUnconfirmedAt)},h('span',{className:'dotUnconfirmedArt','aria-hidden':true},h(DotNeuralArt)),h('strong',null,'Dot'),h('span',null,'Последний статус: в работе'),h('span',null,'Свежесть сигнала неизвестна · '+clock(dotUnconfirmedAt)))),
    directSeek.length>0&&h(DeepSeekDock,{rows:directSeek,openCard,display,key:'deepseek-direct'}),
    h('svg', {key:'plasma',viewBox: '0 0 300 268', 'aria-hidden': 'true', focusable: 'false'},
      h('ellipse', {className: 'ahpc-orbit', cx: 150, cy: 134, rx: 144, ry: 103, transform: 'rotate(-15 150 134)'}),
      h('ellipse', {className: 'ahpc-orbit', cx: 150, cy: 134, rx: 139, ry: 111, transform: 'rotate(25 150 134)'}),
      h('ellipse', {className: 'ahpc-orbit', cx: 150, cy: 134, rx: 121, ry: 101}),
      h('path', {className: 'ahpc-mesh', d: edges.join(' ')}),
      points.map(([cx, cy], i) => h('circle', {
        key: i, cx, cy, r: i % 7 === 0 ? 2.7 : i % 3 === 0 ? 1.5 : 0.9,
        fill: i % 3 === 0 ? '#c8b3ff' : '#9deaff', opacity: i % 7 === 0 ? 1 : 0.75,
        className: i % 7 === 0 ? 'ahpc-bright' : undefined,
      }))),
    h('strong', {className: 'ahpc-core-label aihub-brand',key:'label','aria-label':'AI-Hub — Координатор'}, 'AI-Hub'),
    h(CoreRoleNodes,{rows:JSON.parse(roleNodesJson),display,key:'roles'}))
})

const LIVE_AGENT_STATES = new Set(['active','running','checking'])
const deepSeekWorker=value=>['deepseek','deepseek-harness'].includes(String(value||'').toLowerCase())
const SESSION_RUN=/^session_[0-9a-f]{64}$/
function sessionDeepSeekRows(observation){
  const now=Date.parse(observation?.generated_at)
  const runs=items(observation?.runs).filter(r=>{
    const e=r?.latest
    return e?.source==='direct-session'&&deepSeekWorker(e.worker)&&SESSION_RUN.test(e.run_id)&&Number.isFinite(Date.parse(e.observed_at))
  }).sort((a,b)=>Date.parse(b.latest.observed_at)-Date.parse(a.latest.observed_at))
  const run=runs[0],e=run?.latest
  if(!e||e.evidence!=='read'||!['running','checking'].includes(e.kind))return []
  const age=now-Date.parse(e.observed_at)
  return [{task:{id:'direct-chat',title:'Работа в чате'},event:e,stale:!(age>=-FUTURE&&age<=TTL),session:true}]
}
export function directDeepSeekRows(working,graph,complete,observation){
  if(!graph.sourceFresh||observation?.truncated)return []
  const sessions=sessionDeepSeekRows(observation)
  if(!complete||!graph.tasksFresh)return sessions
  const rows=new Map()
  for(const b of working)for(const r of [...(b.agentRuns||[]),...(b.faded||[])]){
    const e=r.event
    if(e?.source!=='direct'||!deepSeekWorker(e.worker)||e.evidence!=='read'||!['running','checking'].includes(e.kind))continue
    if(b.task?.status!=='RUNNING'||eventWait(b.task))continue
    if((observation?.runs||[]).some(x=>x.latest?.task_id===b.taskId&&x.latest.run_id!==e.run_id&&Date.parse(x.latest.observed_at)>=Date.parse(e.observed_at)))continue
    const old=rows.get(b.taskId)
    if(!old||Date.parse(e.observed_at)>Date.parse(old.event.observed_at))rows.set(b.taskId,{task:b.task,event:e,stale:r.status==='stale'})
  }
  return [...sessions,...[...rows.values()].sort((a,b)=>a.task.id.localeCompare(b.task.id))]
}
// A stable primary beam exists even without cards; each additional confirmed card adds one lane.
export function orchestratorLanes(ids,rootId){
 const keys=[...new Set(ids.filter(id=>TASK_ID.test(id)))].slice(0,16)
 return [{id:rootId,taskId:keys[0]||null,root:true},...keys.slice(1).map(taskId=>({id:rootId+':'+taskId,taskId,root:false}))]
}
const isDirectWhale=r=>r?.event?.source==='direct'&&deepSeekWorker(r.event.worker)&&r.event.evidence==='read'&&['running','checking'].includes(r.event.kind)

const ownerTask=t=>['REVIEW','WAITING_APPROVAL'].includes(t?.status)
const eventWait=t=>taskWorkflowState(t)==='event'
const agentLabel=event=>{
  const worker=String(event?.worker||'')
  if(event?.confirmed_model)return event.confirmed_model
  if(worker.toLowerCase()==='codex')return 'Codex'
  return worker||'Исполнитель'
}
const agentTone=event=>String(event?.confirmed_model||event?.worker).toLowerCase().includes('deepseek')?'#6de3bd':
  String(event?.worker).toLowerCase()==='codex'?'#bdadff':'#7ce5ff'
export function mapTaskState(b,graph,confirmedRole=false) {
  if(!graph.tasksFresh)return 'snapshot'
  if(eventWait(b.task))return 'wait'
  if(b.task.status==='QUEUED')return 'queued'
  if(b.task.status==='PLANNING')return 'planning'
  if(b.task.status==='BLOCKED')return 'blocked'
  // Workflow is authoritative for the card. Observations label the executor separately.
  if(taskWorkflowState(b.task)==='running')return 'active'
  if(!graph.sourceFresh)return 'unknown'
  return b.agentRuns[0]?.status||b.runs[0]?.status||'unobserved'
}
export function buildMapModel(snapshot,graph) {
  const part=partitionPlanCards(snapshot),activePlans=part.active,ownerPlans=part.owner
  const activeIds=new Set(activePlans.map(p=>p.id))
  const rows=new Map()
  for(const b of graph.branches){
    if(!b.task||!WORKFLOW.has(b.task.status))continue
    if(!rows.has(b.taskId))rows.set(b.taskId,{...b,runs:[],agentRuns:[],activePlanIds:[]})
    if(b.event)rows.get(b.taskId).runs.push(b)
  }
  const owner=[],working=[]
  for(const b of rows.values()){
    if(ownerTask(b.task)){owner.push(b);continue}
    b.activePlanIds=b.plans.filter(p=>activeIds.has(p.id)).map(p=>p.id).sort()
    b.agentRuns=graph.tasksFresh&&graph.sourceFresh&&b.task.status==='RUNNING'&&!eventWait(b.task)
      ?b.runs.filter(r=>LIVE_AGENT_STATES.has(r.status)):[]
    b.faded=b.task.status==='RUNNING'&&!eventWait(b.task)?b.runs.filter(r=>
      (r.status==='stale'||r.status==='unknown_status'||!graph.tasksFresh)&&
      ['running','checking','start','heartbeat','unknown_status'].includes(r.event.kind)&&Number.isFinite(Date.parse(r.event.observed_at))
    ).map(r=>({...r,status:'stale'})):[]
    working.push(b)
  }
  const groups=new Map(activePlans.map(p=>[p.id,{id:p.id,plan:p,children:[]}]))
  const planInfo=new Map(),relatedByPlan=new Map()
  for(const b of working){
    for(const pid of b.activePlanIds){if(!relatedByPlan.has(pid))relatedByPlan.set(pid,[]);relatedByPlan.get(pid).push(b)}
    const id=b.activePlanIds[0]||b.taskId
    if(!groups.has(id))groups.set(id,{id,children:[]})
    groups.get(id).children.push(b)
  }
  for(const p of activePlans){
    const related=relatedByPlan.get(p.id)||[]
    const live=related.some(b=>b.agentRuns.length)
    const explicit=p.status==='ACTIVE'&&p.wait?.kind==='event'&&Boolean(p.wait.reason)
    const workflow=planWorkflowState(p,part.cards)
    const state=!graph.tasksFresh?'snapshot':explicit?'event-wait':workflow==='running'?'active':'wait'
    const eventText=explicit?['В ожидании',p.wait.reason,p.wait.until&&'до '+p.wait.until].filter(Boolean).join(' · '):''
    const label=state==='snapshot'?'Снимок устарел':explicit?eventText:workflow==='running'?'В работе'+(live?' · исполнитель подтверждён':''):
      related.length?'В ожидании · Задачи '+related.length:'В ожидании · следующий шаг'
    planInfo.set(p.id,{state,label})
  }
  return {working,owner,activePlans,ownerPlans,planInfo,groups:[...groups.values()].sort((a,b)=>b.children.length-a.children.length||a.id.localeCompare(b.id)),
    pending:working.filter(b=>eventWait(b.task)).length,
    queued:working.filter(b=>b.task.status==='QUEUED').length,planning:working.filter(b=>b.task.status==='PLANNING').length,
    blocked:working.filter(b=>b.task.status==='BLOCKED').length,
    agents:working.reduce((n,b)=>n+b.agentRuns.length,0),sourceFresh:graph.sourceFresh,tasksFresh:graph.tasksFresh}
}

// A visual lifecycle is derived from the same logical rows, not from DOM
// mount/unmount (which can happen through pagination or compact owner cards).
export function transitionDelta(previous,current,knownStates,enabled=true) {
  const arrivals=[],handoffs=[],departures=[]
  if(!enabled||!previous)return {arrivals,handoffs,departures}
  for(const [id,row] of current){
    const old=previous.get(id)
    if(!old)arrivals.push(id)
    else if(old.zone!==row.zone||old.state!==row.state)handoffs.push(id)
  }
  for(const [id] of previous){
    if(!current.has(id)&&['COMPLETED','FAILED','CANCELLED','DEFERRED','DONE','REJECTED','PAUSED'].includes(knownStates.get(id)))
      departures.push(id)
  }
  return {arrivals,handoffs,departures}
}

export function completeOpenSnapshot(snapshot) {
  const open=snapshot?.open_tasks
  return Array.isArray(open?.items)&&typeof open.total==='number'&&Number.isFinite(open.total)&&open.total>=0&&open.total<=open.items.length
}

export function completePlanSnapshot(snapshot) {
  const plans=snapshot?.plans,rows=plans?.items
  if(!Array.isArray(rows)||!Number.isInteger(plans.total)||plans.total<0||plans.total!==rows.length||
     !Number.isInteger(plans.owner_total)||plans.owner_total<0||plans.owner_total>plans.total)return false
  const ids=new Set(rows.map(p=>p?.id))
  return ids.size===rows.length&&[...ids].every(id=>typeof id==='string'&&PLAN_ID.test(id))&&
    rows.filter(p=>p.waiting?.on==='owner').length===plans.owner_total
}
export function completeMotionSnapshot(snapshot){
  return completeOpenSnapshot(snapshot)&&completePlanSnapshot(snapshot)
}

export function connectorPath(a,b,side,narrow=false,lane=0) {
  const [x,y]=a,[u,v]=b
  if(narrow){
    const r=Math.min(12,Math.abs(x-lane)*.45,Math.abs(u-lane)*.45,Math.abs(v-y)*.25)
    const dx=Math.sign(lane-x)||1,dy=Math.sign(v-y)||1,dend=Math.sign(u-lane)||1
    return 'M'+x+' '+y+' H'+(lane-dx*r)+' Q'+lane+' '+y+' '+lane+' '+(y+dy*r)+' V'+(v-dy*r)+' Q'+lane+' '+v+' '+(lane+dend*r)+' '+v+' H'+u
  }
  const bend=Math.max(12,Math.abs(u-x)*.50)
  return 'M'+x+' '+y+' C'+(x+side*bend)+' '+y+' '+(u-side*bend)+' '+v+' '+u+' '+v
}

export function dotBeamPath(a,b){
  const [x,y]=a,[u,v]=b,m=(y+v)/2
  return 'M'+x+' '+y+' C'+x+' '+m+' '+u+' '+m+' '+u+' '+v
}

export function connectorDelta(previous,next,enabled=true){
  const added=[],removed=[],retained=[]
  for(const id of next.keys()) (previous.has(id)?retained:added).push(id)
  for(const id of previous.keys())if(!next.has(id))removed.push(id)
  return {added:enabled?added:[],removed:enabled?removed:[],retained}
}

export function flipVector(before,after){
  if(!before||!after)return null
  const x=before.left-after.left,y=before.top-after.top
  return Number.isFinite(x)&&Number.isFinite(y)&&Math.hypot(x,y)>2?{x,y}:null
}

// Screen-relative sampled route of a previously rendered, real connector.
function returnRoute(root,id){
 const edges=[...root.querySelectorAll('.threads [data-edge-target]')]
 const select=target=>{const choices=edges.filter(e=>e.dataset.edgeTarget===target&&e.dataset.leave!=='yes');return choices.find(e=>e.dataset.dim==='no')||choices[0]}
 const sample=edge=>{
   const path=edge?.querySelector?.('.beamMain')
   if(!path?.getTotalLength||!path?.getPointAtLength||!path?.getScreenCTM||typeof DOMPoint!=='function')return []
   try{const length=path.getTotalLength(),matrix=path.getScreenCTM(),base=root.getBoundingClientRect()
     if(!matrix||!Number.isFinite(length)||length<=0)return []
     return Array.from({length:11},(_,i)=>{
       const n=path.getPointAtLength(length*(1-i/10)),q=new DOMPoint(n.x,n.y).matrixTransform(matrix)
       return {x:q.x-base.left,y:q.y-base.top}
     }).filter(v=>Number.isFinite(v.x)&&Number.isFinite(v.y))
   }catch{return []}
 }
 const child=select(id),segment=sample(child)
 if(!segment.length)return []
 const parent=child?.dataset.edgeParent
 if(!parent)return segment
 const trunk=sample(select(parent))
 if(!trunk.length)return []
 const route=segment.concat(trunk);route.childEnd=segment.length-1;return route
}
function routeProgress(points){
 const distance=[0]
 for(let i=1;i<points.length;i++)distance.push(distance.at(-1)+Math.hypot(points[i].x-points[i-1].x,points[i].y-points[i-1].y))
 const total=distance.at(-1)||0
 return distance.map((n,i)=>total?n/total:i/Math.max(1,points.length-1))
}
function neuralPort(pos,point){
 const x0=pos.left,x1=pos.left+pos.width,y0=pos.top,y1=pos.top+pos.height
 const x=Number.isFinite(point?.x)?point.x:x0
 const edge=Math.abs(x-x0)<=Math.abs(x-x1)?'left':'right'
 return {edge,x:edge==='left'?x0:x1,y:Math.max(y0,Math.min(y1,Number.isFinite(point?.y)?point.y:(y0+y1)/2))}
}
function neuralReturnFrames(pos,route,target,port=neuralPort(pos,route?.[0])){
 const x=port.x,y=port.y
 const valid=Array.isArray(route)?route.filter(p=>Number.isFinite(p?.x)&&Number.isFinite(p?.y)):[]
 const transform=(q,sx,sy=sx)=>'translate('+(q.x-x).toFixed(1)+'px,'+(q.y-y).toFixed(1)+'px) scale('+sx.toFixed(3)+','+sy.toFixed(3)+')'
 const frames=[{offset:0,transform:'translate(0px,0px) scale(1)',opacity:1},
  {offset:.065,transform:'translate(0px,0px) scale(.97,1.035)',opacity:1},
  {offset:.14,transform:'translate(0px,0px) scale(.38,.82)',opacity:.98}]
 const progress=routeProgress(valid)
 valid.forEach((q,i)=>{const t=progress[i];frames.push({offset:.20+.57*t,transform:transform(q,.25-.188*t,.72-.58*t),opacity:1-.27*t})})
 if(target&&Number.isFinite(target.x)&&Number.isFinite(target.y))frames.push({offset:1,transform:transform(target,.035,.035),opacity:0})
 else frames.push({offset:1,transform:transform(valid.at(-1)||{x,y},.04,.04),opacity:0})
 return frames
}
// Visual-only wait for a new, proven-linked card while its orchestrator beam is forming.
export function orchestratorArrivalDelay(root,node,id,now=performance.now()){
 const dot=node.dataset.dotTask==='yes'||node.dataset.dotPlan==='yes'
 const whale=root.querySelector('.coreWhaleDock[data-direct-deepseek=yes]')
 const whaleIds=new Set((whale?.dataset.whaleTaskIds||'').split(',').filter(Boolean))
 const deep=whaleIds.has(id)||PLAN_ID.test(id)&&[...root.querySelectorAll('.mapNode[data-id]')].some(n=>whaleIds.has(n.dataset.id)&&(n.dataset.plans||'').split(',').includes(id))
 const remaining=(kind,born)=>{const e=root.querySelector('.threads [data-orchestrator-root='+kind+'][data-enter=yes]');const until=Number(e?.dataset.revealUntil);return Number.isFinite(until)&&until>now?Math.min(1330,Math.ceil(until-now)):born?1330:0}
 return Math.max(dot?remaining('dot',!!root.querySelector('.coreDotSlot.dotBorn')):0,deep?remaining('deepseek',whale?.dataset.whaleBorn==='yes'):0)
}
function useNodeLifecycle(mapRef,ghostRef,logical,knownStates,fresh,stamp,layoutKey) {
  const old=React.useRef(null)
  const positions=React.useRef(new Map())
  const timers=React.useRef(new Set())
  const paintTokens=React.useRef(new WeakMap())
  const motions=React.useRef(new Map())
  const ghosts=React.useRef(new Map())
  const latestLogical=React.useRef(logical)
  latestLogical.current=logical
  const signature=[...logical.entries()].map(([key,r])=>[key,r.zone,r.state].join(':')).sort().join('|')
  const capture=()=>{
    const root=mapRef.current
    const found=new Map()
    if(!root)return found
    const base=root.getBoundingClientRect()
    for(const node of root.querySelectorAll('.mapNode[data-id],.mapNode[data-owner-id],.mapPlan[data-plan]')){
      const id=node.dataset.id||node.dataset.ownerId||node.dataset.plan
      // Only task nodes, not plan cards. DOM visibility is independent of
      // logical membership when the owner list is collapsed.
      if(!latestLogical.current.has(id))continue
      const r=node.getBoundingClientRect()
      if(!r.width||!r.height)continue
      const stack=node.closest?.('.floorStack');if(stack){const q=stack.getBoundingClientRect();if(r.right<=q.left||r.left>=q.right)continue}
      const br=node.querySelector('.ahpc-branch,.ownerTask,.floorTask')?.getBoundingClientRect?.()||r
      found.set(id,{left:r.left-base.left,top:r.top-base.top,width:r.width,height:r.height,node,
        card:{left:br.left-base.left,top:br.top-base.top,width:br.width,height:br.height},
        title:node.querySelector('strong')?.textContent||id})
    }
    for(const [zone,selector] of [['floor','.mapFloor:not(.mapOwner)'],['owner','.mapOwner']]){
      const anchor=root.querySelector(selector+' .floorMore')||root.querySelector(selector)
      if(anchor){const r=anchor.getBoundingClientRect();if(r.width&&r.height)for(const [id,row] of latestLogical.current){
        if(row.zone===zone&&!found.has(id))found.set(id,{left:r.left-base.left+r.width/2,top:r.top-base.top+r.height/2,fallback:true})
      }}
    }
    return found
  }
  function later(callback,delay) {
    const timer=setTimeout(()=>{timers.current.delete(timer);callback()},delay)
    timers.current.add(timer)
    return timer
  }
  function removeGhost(id){
    const found=ghosts.current.get(id)
    if(!found)return
    clearTimeout(found.timer)
    found.motion?.cancel()
    timers.current.delete(found.timer)
    found.node.remove()
    ghosts.current.delete(id)
  }
  function clearEffects() {
    for(const motion of motions.current.values())motion.cancel()
    motions.current.clear()
    for(const timer of timers.current)clearTimeout(timer)
    timers.current.clear()
    for(const found of ghosts.current.values())found.motion?.cancel()
    ghosts.current.clear()
    paintTokens.current=new WeakMap()
    ghostRef.current?.replaceChildren()
    for(const el of mapRef.current?.querySelectorAll('.mapArrive,.mapHandoff')||[]){el.classList.remove('mapArrive','mapHandoff');delete el.dataset.birthEdge;for(const prop of ['--birth-ox','--birth-oy','--birth-x','--birth-y','--orchestrator-delay'])el.style.removeProperty?.(prop)}
  }
  React.useLayoutEffect(()=>{
    const root=mapRef.current
    if(!root)return
    const reduced=window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const enabled=fresh&&!reduced&&!document.hidden
    for(const id of logical.keys())removeGhost(id)
    const delta=transitionDelta(old.current,logical,knownStates,enabled)
    const change=delta.arrivals.length||delta.handoffs.length||delta.departures.length
    // Cancel an in-flight FLIP only on a new actual topology/state change.
    if(change) {
      for(const motion of motions.current.values())motion.cancel()
      motions.current.clear()
    }
    const next=capture()
    if(!enabled){clearEffects();old.current=null;positions.current=new Map();return}
    // A single transition on a real logical change. No reanimation on
    // polling, CSS resize, an observed-run heartbeat or initial render.
    const paint=(id,cls)=>{
      const node=next.get(id)?.node
      if(!node)return
      node.classList.remove('mapArrive','mapHandoff');delete node.dataset.birthEdge
      for(const prop of ['--birth-ox','--birth-oy','--birth-x','--birth-y','--orchestrator-delay'])node.style.removeProperty?.(prop)
      if(cls==='mapArrive'&&logical.get(id)?.zone==='map'){
        const core=root.querySelector('.mapScene .ahpc-core>canvas')||root.querySelector('.mapScene .ahpc-core>svg')||root.querySelector('.mapScene .ahpc-core')
        const b=core?.getBoundingClientRect(),n=node.getBoundingClientRect()
        if(b&&b.width&&b.height){
          const card=node.querySelector('.ahpc-branch,.ownerTask')?.getBoundingClientRect?.()||n
          const scene=root.querySelector('.mapScene'),narrow=typeof getComputedStyle==='function'&&scene&&(scene.dataset.layout==='narrow'||scene.dataset.narrow==='yes')
          const edge=narrow||b.left+b.width/2<=card.left+card.width/2?'left':'right'
          const portX=edge==='left'?card.left:card.right??card.left+card.width,portY=card.top+card.height/2
          node.dataset.birthEdge=edge;node.style.setProperty('--birth-ox',(portX-n.left)+'px');node.style.setProperty('--birth-oy',(portY-n.top)+'px')
          node.style.setProperty('--birth-x',(b.left+b.width/2-portX)+'px');node.style.setProperty('--birth-y',(b.top+b.height*.52-portY)+'px')
        }
      }
      const delay=cls==='mapArrive'&&logical.get(id)?.zone==='map'?orchestratorArrivalDelay(root,node,id):0
      if(delay)node.style.setProperty('--orchestrator-delay',delay+'ms')
      node.classList.add(cls)
      const token={};paintTokens.current.set(node,token)
      if(delay)later(()=>{if(paintTokens.current.get(node)===token&&node.isConnected)root.dispatchEvent(new CustomEvent('map-geometry-motion',{bubbles:true}))},delay)
      later(()=>{if(paintTokens.current.get(node)===token){node.classList.remove(cls);delete node.dataset.birthEdge;for(const prop of ['--birth-ox','--birth-oy','--birth-x','--birth-y','--orchestrator-delay'])node.style.removeProperty?.(prop)}},1260+delay)
    }
    if(change&&old.current){
      for(const [id,pos] of next){
        if(!old.current.has(id)||!pos.node?.animate)continue
        const prior=positions.current.get(id)
        // Only an actual waiting -> work handoff can originate at the compact strip's fallback anchor.
        if(prior?.fallback&&(old.current.get(id)?.zone!=='floor'||logical.get(id)?.zone!=='map'))continue
        const before=prior?.fallback?{left:prior.left-pos.width/2,top:prior.top-pos.height/2}:prior
        const v=flipVector(before,pos)
        if(!v)continue
        const motion=pos.node.animate([{transform:'translate('+v.x+'px,'+v.y+'px)'},{transform:'translate(0,0)'}],
          {duration:760,easing:'cubic-bezier(.2,.72,.22,1)'})
        motions.current.set(pos.node,motion)
        const done=()=>{if(motions.current.get(pos.node)===motion)motions.current.delete(pos.node)}
        motion.onfinish=done;motion.oncancel=done
      }
      // Keep connectors attached to moving cards for the finite FLIP window.
      root.dispatchEvent(new CustomEvent('map-geometry-motion',{bubbles:true}))
    }
    delta.arrivals.forEach(id=>paint(id,'mapArrive'))
    if(delta.arrivals.length)root.dispatchEvent(new CustomEvent('map-geometry-motion',{bubbles:true}))
    delta.handoffs.forEach(id=>paint(id,'mapHandoff'))
    for(const id of delta.departures){
      const prior=positions.current.get(id)
      const host=ghostRef.current
      if(!prior||prior.fallback||!host)continue
      const pos={...prior,...prior.card}
      removeGhost(id)
      const ghost=document.createElement('div')
      ghost.className='mapDissolve';ghost.dataset.returnId=id
      ghost.setAttribute('aria-hidden','true')
      ghost.style.left=pos.left+'px'
      ghost.style.top=pos.top+'px'
      ghost.style.width=pos.width+'px'
      ghost.style.height=pos.height+'px'
      const core=root.querySelector('.mapScene .ahpc-core>canvas')||root.querySelector('.mapScene .ahpc-core>svg')||root.querySelector('.mapScene .ahpc-core')
      let target=null,route=[],port=null
      if(core&&old.current?.get(id)?.zone==='map'&&['COMPLETED','DONE'].includes(knownStates.get(id))){
        ghost.dataset.returnToCore='yes'
        const box=root.getBoundingClientRect(),r=core.getBoundingClientRect()
        route=returnRoute(root,id)
        if(route.length){
          const progress=routeProgress(route);ghost.dataset.pullMs=String(Math.max(120,Math.round(1260*.57*(progress[route.childEnd??route.length-1]||1))))
          target={x:r.left-box.left+r.width*.5,y:r.top-box.top+r.height*.52};port=neuralPort(pos,route[0])
          const px=port.x-pos.left,py=port.y-pos.top
          ghost.dataset.anchorEdge=port.edge;ghost.style.transformOrigin=px+'px '+py+'px'
          ghost.style.setProperty('--port-x',px+'px');ghost.style.setProperty('--port-y',py+'px')
          ghost.style.setProperty('--return-x',(target.x-port.x)+'px');ghost.style.setProperty('--return-y',(target.y-port.y)+'px')
          ghost.classList.add('mapPull')
        }else delete ghost.dataset.returnToCore
      }
      const name=document.createElement('span')
      name.textContent=pos.title
      ghost.append(name)
      // Decorative fragments are not buttons, nodes, runs or map wires.
      for(let i=0;i<(port?15:7);i++){
         const spark=document.createElement('i')
         const sx=((i*31)%95+3),sy=((i*23)%82+7)
         spark.style.setProperty('--x',sx+'%')
         spark.style.setProperty('--y',sy+'%')
         if(port){spark.style.setProperty('--drain-x',(port.x-pos.left-pos.width*sx/100)+'px');spark.style.setProperty('--drain-y',(port.y-pos.top-pos.height*sy/100)+'px');spark.style.setProperty('--spark-delay',(i%5*18)+'ms')}
        spark.style.setProperty('--dx',((i%2?1:-1)*(12+i*4))+'px')
        spark.style.setProperty('--dy',((i%3-1)*(12+i*3))+'px')
        ghost.append(spark)
      }
      host.append(ghost)
      let motion=null
      if(target&&route.length&&typeof ghost.animate==='function'){
        motion=ghost.animate(neuralReturnFrames(pos,route,target,port),{duration:1260,easing:'linear',fill:'both'})
      }else ghost.classList.remove('mapPull')
      const timer=later(()=>{if(ghosts.current.get(id)?.node===ghost)removeGhost(id)},1320)
      ghosts.current.set(id,{node:ghost,timer,motion})
    }
    old.current=new Map(logical)
    if(change||motions.current.size===0)positions.current=next
  },[signature,fresh,stamp,layoutKey])
  React.useEffect(()=>{
    const media=window.matchMedia('(prefers-reduced-motion: reduce)')
    const reset=()=>{clearEffects();old.current=null;positions.current=new Map()}
    const resize=()=>{if(!motions.current.size)positions.current=capture()}
    const observer=typeof ResizeObserver==='function'?new ResizeObserver(resize):null
    if(mapRef.current)observer?.observe(mapRef.current)
    document.addEventListener('visibilitychange',reset)
    media.addEventListener?.('change',reset)
    window.addEventListener('resize',resize)
    const scroll=()=>{clearEffects();positions.current=capture()}
    mapRef.current?.addEventListener?.('scroll',scroll,true)
    return()=>{mapRef.current?.removeEventListener?.('scroll',scroll,true);document.removeEventListener('visibilitychange',reset);media.removeEventListener?.('change',reset);window.removeEventListener('resize',resize);observer?.disconnect();clearEffects()}
  },[])
}

// One in-flight request per consumer. Poll only visible documents; on return
// invalidate earlier transport evidence and demand an immediate fresh response.
export function pollVisible(read, onValue, onLost, {interval=2500, timeout=4500, doc=document, now=Date.now, later=setTimeout, cancel=clearTimeout}={}) {
 let stopped=false, scheduled=null, current=null, generation=0
 const clear=()=>{if(scheduled!==null){cancel(scheduled);scheduled=null}}
 const schedule=delay=>{clear();if(!stopped&&!doc.hidden)scheduled=later(()=>{scheduled=null;refresh()},delay)}
 const invalidate=()=>{generation++;clear();current?.abort();onLost()}
 async function refresh(){
   if(stopped||doc.hidden||current||!read)return
   const begin=now(), epoch=generation, controller=new AbortController();current=controller
   const deadline=later(()=>controller.abort(),timeout)
   try{
     const value=await read(controller.signal)
     if(!stopped&&!doc.hidden&&epoch===generation){
       if(controller.signal.aborted)onLost();else onValue(value)
     }
   }catch{if(!stopped&&!doc.hidden&&epoch===generation)onLost()}
   finally{
     cancel(deadline);current=null
     if(!stopped&&!doc.hidden)schedule(epoch!==generation?0:Math.max(500,interval-(now()-begin)))
   }
 }
 const visibility=()=>{invalidate();if(!doc.hidden&&!current)refresh()}
 doc.addEventListener('visibilitychange',visibility);if(!doc.hidden)refresh()
 return()=>{stopped=true;generation++;clear();current?.abort();doc.removeEventListener('visibilitychange',visibility)}
}

const DISPLAY_ROLES=Object.freeze({'coordinator':'Координатор','conductor':'Координатор','analyst':'Аналитик','developer':'Разработчик','auditor':'Аудитор','backup':'Бэкапы','model-watch':'Мониторинг моделей','technician':'Сисадмин','creative-producer':'Дизайнер','dot-work':'Dot'})
const DISPLAY_PROVIDER=Object.freeze({dot:'Dot',codex:'Codex',deepseek:'DeepSeek','deepseek-harness':'DeepSeek',claude:'Claude',opencode:'OpenCode',zcode:'ZCode',local:'Локально',other:'Исполнитель'})
const DISPLAY_STATES=new Set([...WORKFLOW,'COMPLETED','FAILED','CANCELLED','DEFERRED','ACTIVE','DRAFT','PAUSED','DONE','REJECTED'])
const displayValue=(v,allowed)=>allowed.includes(v)?v:undefined
const displayTime=v=>typeof v==='string'&&Number.isFinite(Date.parse(v))?new Date(v).toISOString():undefined
const displayNum=v=>typeof v==='number'&&Number.isSafeInteger(v)&&v>=0?v:undefined
const displayBool=v=>typeof v==='boolean'?v:undefined
// Explicit demonstration policy: retain validated real task/plan IDs; alias run/execution IDs and omit titles and private fields.
export function createDisplayProjection(){
  const runIds=new Map(),executionIds=new Map()
  const alias=(map,v,pattern,format)=>{
    if(typeof v!=='string'||!pattern.test(v))return undefined
    if(!map.has(v)){if(map.size>=8192)return undefined;map.set(v,format(map.size+1))}
    return map.get(v)
  }
  const task=v=>typeof v==='string'&&TASK_ID.test(v)?v:undefined
  const plan=v=>typeof v==='string'&&PLAN_ID.test(v)?v:undefined
  const run=v=>typeof v==='string'&&SESSION_RUN.test(v)?alias(runIds,v,SESSION_RUN,n=>'session_'+n.toString(16).padStart(64,'0')):alias(runIds,v,/^[A-Za-z0-9_-]{1,120}$/,n=>'run-'+n)
  const exec=v=>alias(executionIds,v,/^[a-f0-9]{64}$/,n=>n.toString(16).padStart(64,'0'))
  const nullable=(fn,v)=>v===null?null:fn(v)
  const wait=v=>v?.kind==='event'&&typeof v.reason==='string'&&v.reason.trim()?{kind:'event',reason:'Событие'}:undefined
  const card=(v,isPlan=false)=>{
    const id=(isPlan?plan:task)(v?.id);if(!id)return null
    return {id,title:isPlan?'План '+Number(id.slice(2)):'Задача '+Number(id.slice(2)),status:DISPLAY_STATES.has(v.status)?v.status:undefined,
      ...(v.path?{path:true}:{}),wait:wait(v.wait),...(isPlan?{effective:displayValue(v.effective,['ACTIVE']),tasks:items(v.tasks).map(task).filter(Boolean),waiting:v.waiting?.on==='owner'?{on:'owner'}:undefined}:{})}
  }
  const group=(g,isPlan=false)=>g&&Array.isArray(g.items)?{items:g.items.map(v=>card(v,isPlan)).filter(Boolean),total:displayNum(g.total),...(isPlan?{owner_total:displayNum(g.owner_total)}:{})}:undefined
  const snapshot=v=>({generated_at:displayTime(v?.generated_at),tasks:group(v?.tasks),open_tasks:group(v?.open_tasks),plans:v?.plans?{...group(v.plans,true),recent:group(v.plans.recent,true),paused:group(v.plans.paused,true)}:undefined})
  const evt=v=>v&&({task_id:task(v.task_id),run_id:run(v.run_id),kind:Object.hasOwn(EVENT_LABEL,v.kind)?v.kind:undefined,
    source:displayValue(v.source,['direct','direct-session','gateway','worker','runner','local','delegate']),observed_at:displayTime(v.observed_at),evidence:displayValue(v.evidence,['admission','read','callback']),
    receipt_written:displayBool(v.receipt_written),ok:displayBool(v.ok),worker:Object.hasOwn(DISPLAY_PROVIDER,String(v.worker||'').toLowerCase())?DISPLAY_PROVIDER[String(v.worker).toLowerCase()]:'Исполнитель'})
  const observation=v=>({status:displayValue(v?.status,['ok','unavailable']),generated_at:displayTime(v?.generated_at),truncated:displayBool(v?.truncated),
    runs:items(v?.runs).map(r=>({latest:evt(r?.latest),events:items(r?.events).map(evt)}))})
  const row=v=>({role:Object.hasOwn(DISPLAY_ROLES,v?.role)?v.role:undefined,name:Object.hasOwn(DISPLAY_ROLES,v?.role)?DISPLAY_ROLES[v.role]:undefined,source:displayValue(v?.source,['coordinator-report','local-copy','office-event','role-v1','coordinator-execution-v1'])||(v?.source===undefined?undefined:'invalid'),
    phase:displayValue(v?.phase,['start','heartbeat','done','error']),task_id:nullable(task,v?.task_id),plan_id:nullable(plan,v?.plan_id),
    started:displayNum(v?.started),heartbeat:displayNum(v?.heartbeat),execution_id:exec(v?.execution_id),lost:displayBool(v?.lost),
    client:v?.client===null?null:displayValue(v?.client,[...EXEC_CLIENTS]),evidence:displayValue(v?.evidence,['observed-running','callback']),
    source_role:displayValue(v?.source_role,['technician','model-watch','backup']),freshness:displayValue(v?.freshness,['fresh','stale','terminal']),reported_active:displayBool(v?.reported_active),workflow:displayValue(v?.workflow,['running','inactive','unknown','standalone'])})
  const role=v=>({...row(v),...(Array.isArray(v?.capabilities)?{capabilities:v.capabilities.map(row)}:{}),...(Object.hasOwn(v||{},'executions_status')?{executions_status:displayValue(v.executions_status,['ok','partial','unavailable'])||'unavailable',executions:Array.isArray(v.executions)?v.executions.map(row):undefined}:{})})
  const dot=v=>({...row(v),dot_workflow_v1:displayBool(v?.dot_workflow_v1),dot_status:displayValue(v?.dot_status,['ok','partial','unavailable'])||'unavailable',dot_attempts:items(v?.dot_attempts).map(row),dot_transport_lost:displayBool(v?.dot_transport_lost)})
  return Object.freeze({snapshot,observation,roles:v=>items(v).filter(r=>Object.hasOwn(DISPLAY_ROLES,r?.role)&&r.role!=='dot-work').map(role),dot})
}

function useRoleData(ownClock=true,projection=null){
 const [signal,set]=React.useState({data:null,status:'loading'}),[tick,time]=React.useState(Date.now)
 const [dot,setDot]=React.useState(null)
 React.useEffect(()=>{
   const stop=pollVisible(async signal=>{
     const res=await fetch('/api/roles?without_dot=1',{cache:'no-store',signal})
     if(!res.ok)throw Error()
     const rows=await res.json();if(!Array.isArray(rows))throw Error();return projection?projection.roles(rows):rows
   },rows=>{set({data:rows,status:'ok'});time(Date.now())},()=>{
     set(previous=>({data:previous.data?.map(r=>({...r,lost:true}))||null,status:'unavailable'}));time(Date.now())
   },{timeout:7000})
   const stopDot=pollVisible(async signal=>{
     const res=await fetch('/api/dot',{cache:'no-store',signal})
     if(!res.ok)throw Error('Dot transport')
     const row=await res.json().catch(()=>null);if(row?.role!=='dot-work'||row.dot_workflow_v1!==true||!['ok','partial','unavailable'].includes(row.dot_status)||!Array.isArray(row.dot_attempts))return {role:'dot-work',source:'coordinator-report',name:'Dot',dot_workflow_v1:true,dot_status:'unavailable',dot_attempts:[]}
     return projection?projection.dot(row):row
   },row=>{setDot(row);time(Date.now())},()=>{setDot(previous=>previous?.dot_status==='ok'?{...previous,dot_transport_lost:true}:previous);time(Date.now())},{interval:5000,timeout:7000})
   const clock=ownClock?setInterval(()=>{if(!document.hidden)time(Date.now())},1000):null
   return()=>{stop();stopDot();if(clock!==null)clearInterval(clock)}
 },[ownClock,projection])
 // Once supported, the dedicated projection owns Dot; do not resurrect from the heavier role endpoint.
 const data=dot?[...(signal.data||[]).filter(r=>r.role!=='dot-work'),dot]:signal.data
 return {...signal,data,tick}
}
const EXEC_CLIENTS=new Set(['dot','codex','deepseek','claude','opencode','local','other'])
const roleKey=row=>row.key||row.role
const CLIENT_NAMES=Object.freeze({dot:'Dot',codex:'Codex',deepseek:'DeepSeek',claude:'Claude',opencode:'OpenCode',local:'Локально',other:'Другой клиент'})
const clientName=client=>CLIENT_NAMES[client]||null
// A short completed request must be visible even if it finished between refreshes.
// Only terminal facts from the current checked projection, never stale or inferred work.
export function recentClientResults(data,tick){
  return nestedRoleExecutions(data,tick).rows
    .filter(r=>clientName(r.client)&&r.client!=='dot'&&['done','error'].includes(r.phase)&&tick-r.heartbeat<=45000)
    .sort((a,b)=>b.heartbeat-a.heartbeat||a.key.localeCompare(b.key)).slice(0,2)
}
export function kernelActivity({roles,working,tasksFresh,sourceFresh,roleData,roleStatus,now,unconfirmedAt}){
  const names=new Set()
  if(roles.dot)names.add(roles.dot.sourceLost?'Dot (последнее подтверждение; связь недоступна)':roles.dot.savedStatus?'Dot (статус сохранён)':roles.dot.mixedStatus?'Dot (часть статусов сохранена)':'Dot')
  const roleNames=new Map()
  for(const r of [...roles.core,...[...roles.byTask.values()].flat()]){
    const name=clientName(r.client)||r.label,prev=roleNames.get(name)||{fresh:false,saved:false}
    roleNames.set(name,{fresh:prev.fresh||!r.savedStatus,saved:prev.saved||!!r.savedStatus})
  }
  for(const [name,state] of roleNames)names.add(name+(state.saved?(state.fresh?' (часть статусов сохранена)':' (статус сохранён)'):''))
  for(const b of working)for(const r of b.agentRuns||[])names.add(deepSeekWorker(r.event?.worker)?"DeepSeek":agentLabel(r.event))
  const partial=roleStatus!=='ok'||!Array.isArray(roleData)||roleData.some(r=>r?.lost||r?.dot_transport_lost||r?.executions_status&&r.executions_status!=='ok'||r?.dot_status&&r.dot_status!=='ok')||nestedRoleExecutions(roleData,now).issues.size>0
  const unavailable=!tasksFresh||!sourceFresh||partial
  const inWork=working.some(b=>b.task?.status==='RUNNING'&&!eventWait(b.task))
  const stale=!!unconfirmedAt||nestedRoleExecutions(roleData,now).rows.some(r=>r.label==='Сигнал устарел')||working.some(b=>(b.faded||[]).length)
  const active=[...names].filter(Boolean)
  const status=active.length?'Работают: '+active.join(' · ')+(unavailable?' · часть сигналов недоступна':''):
    unavailable?'Сигналы работы недоступны':stale?'Нет свежего сигнала':inWork?'Задачи в работе · исполнитель не подтверждён':'Нет подтверждённой активной работы'
  const recent=partial?[]:recentClientResults(roleData,now)
  return {status,active,recent,unavailable,stale}
}
const SYSADMIN_CAPS=new Set(['technician','model-watch','backup'])
export function sysadminCapabilityRows(data){
 const parent=(Array.isArray(data)?data:[]).find(r=>r?.role==='technician'&&Array.isArray(r.capabilities));
 if(!parent)return [];
 const caps=parent.capabilities;
 if(caps.length!==3||new Set(caps.map(r=>r?.source_role)).size!==3||caps.some(r=>!SYSADMIN_CAPS.has(r?.source_role)||r.role!==r.source_role))return [];
 return caps.filter(r=>r.source_role!=='technician').map(r=>{
   const source=r.source_role==='backup'?'local-copy':'role-v1';
   if(r.source!==source&&!['unknown','unavailable'].includes(r.phase))return null;
   if(r.source!==undefined&&r.source!==source)return null;
   return {...r,role:'technician',name:'Сисадмин',key:'capability:'+r.source_role,lost:parent.lost===true||r.lost===true};
 }).filter(Boolean)
}
export function nestedRoleExecutions(data,tick){
 const byId=new Map(),conflicts=new Set(),issues=new Set()
 for(const parent of Array.isArray(data)?data:[]){
   if(!parent||typeof parent.role!=='string'||!/^[a-z][a-z-]{0,39}$/.test(parent.role)||
       ['dot-work','backup'].includes(parent.role)||!Object.hasOwn(parent,'executions_status'))continue
   if(!['role-v1',undefined].includes(parent.source)||typeof parent.name!=='string'||parent.lost||
       parent.executions_status!=='ok'||!Array.isArray(parent.executions)){
     issues.add(parent.role);continue
   }
   for(const e of parent.executions){
     if(!e||e.source!=='coordinator-execution-v1'||e.role!==parent.role||
        (e.source_role!==undefined&&(parent.role!=='technician'||!['technician','model-watch'].includes(e.source_role)))||
        (parent.role==='technician'&&Array.isArray(parent.capabilities)&&!['technician','model-watch'].includes(e.source_role))||
        typeof e.execution_id!=='string'||!/^[a-f0-9]{64}$/.test(e.execution_id)||
        !TASK_ID.test(e.task_id)||!(e.plan_id===null||PLAN_ID.test(e.plan_id))||
        !(e.client===null||EXEC_CLIENTS.has(e.client))||
        !Number.isSafeInteger(e.started)||!Number.isSafeInteger(e.heartbeat)||
        e.started<=0||e.heartbeat<e.started||e.heartbeat>tick||
        e.phase==='heartbeat'&&e.heartbeat===e.started){issues.add(parent.role);continue}
     if(e.reported_active!==undefined&&typeof e.reported_active!=='boolean'){issues.add(parent.role);continue}
     const active=['start','heartbeat'].includes(e.phase)&&e.evidence==='observed-running'&&['fresh','stale'].includes(e.freshness)
     const terminal=['done','error'].includes(e.phase)&&e.evidence==='callback'&&e.freshness==='terminal'
     if(!active&&!terminal){issues.add(parent.role);continue}
     if(terminal&&tick-e.heartbeat>86400000)continue
     const label=terminal?(e.phase==='done'?'Завершено':'Ошибка'):
       e.freshness==='fresh'&&tick-e.heartbeat<120000?'Работает':'Сигнал устарел'
     // Never display the opaque execution ID; store only as an internal React key.
     const row={role:parent.role,name:parent.name,source_role:e.source_role,source:e.source,task_id:e.task_id,plan_id:e.plan_id,
       client:e.client,phase:e.phase,started:e.started,heartbeat:e.heartbeat,label,reportedActive:e.reported_active,key:'execution:'+e.execution_id}
     const previous=byId.get(e.execution_id)
     if(previous&&['role','source_role','task_id','plan_id','client','started'].some(key=>row[key]!==previous[key])){
       conflicts.add(e.execution_id);issues.add(parent.role);issues.add(previous.role);continue
     }
     const previousTerminal=previous&&['done','error'].includes(previous.phase)
     if(previousTerminal&&!terminal)continue
     if(!previous||terminal&&!previousTerminal||row.heartbeat>previous.heartbeat||row.heartbeat===previous.heartbeat&&
       (terminal||row.label==='Сигнал устарел'))byId.set(e.execution_id,row)
   }
 }
 const checked=[...byId.entries()].filter(([id,row])=>!conflicts.has(id)&&!issues.has(row.role)).map(([,row])=>row)
 // For each role/card/plan/client the newest attempt wins; explicit false is authoritative even after terminal history expires.
 const winners=new Map(),key=r=>JSON.stringify([r.source_role??r.role,r.task_id,r.plan_id,r.client]),terminal=r=>['done','error'].includes(r.phase)
 const compare=(a,b)=>a.started-b.started||a.heartbeat-b.heartbeat||Number(terminal(a))-Number(terminal(b))
 for(const r of checked){const k=key(r),old=winners.get(k);if(!old||compare(r,old)>0)winners.set(k,r);else if(compare(r,old)===0&&r.key!==old.key)winners.set(k,{...old,ambiguous:true})}
 return {rows:checked.filter(r=>terminal(r)||r.reportedActive!==false&&winners.get(key(r))===r),issues}

}

export function RoleStrip({tasks,openCard,renderTeam}){
 const {data,tick,status}=useRoleData()
 const graph=buildCoordination(tasks,null,tick)
 const model=buildMapModel(tasks,graph)
 return h(RoleView,{working:[...model.working,...model.owner],knownTasks:[...items(tasks?.tasks?.items),...items(tasks?.open_tasks?.items)],knownPlans:items(tasks?.plans?.recent?.items),plans:partitionPlanCards(tasks).plans,fresh:graph.tasksFresh,openCard,data,tick,status,renderTeam})
}
export function RoleView({working=[],knownTasks=[],plans=[],knownPlans=[],fresh=false,openCard,data,tick,status,renderTeam}){
 const expiry=Math.max(tick,Date.now())
 const nested=nestedRoleExecutions(data,expiry)
 const attempts=dotAttemptRows(data,expiry)
 const savedDots=new Map(reportedDotRows(data,expiry,working,fresh).map(r=>[r.execution_id,r]))
 const separate=nested.rows.concat(attempts.map(r=>({...r,dotWorkflow:r.workflow,dotSourceLost:savedDots.get(r.execution_id)?.transportLost===true,reportedActive:r.reported_active===true,name:'Dot',key:'dot:'+r.execution_id,label:roleState(r,expiry)})))
 const rows=[...(data||[]).concat(sysadminCapabilityRows(data)).filter(r=>!(r.role==='dot-work'&&Object.hasOwn(r,'dot_status'))&&
   !separate.some(x=>x.role===r.role&&(x.source_role??x.role)===(r.source_role??r.role)&&x.task_id===r.task_id&&x.plan_id===r.plan_id))
   .map(r=>({...r,key:roleKey(r),label:r.lost&&['start','heartbeat'].includes(r.phase)?'Сигнал устарел':roleState(r,expiry)})),...separate]
 const visible=rows.filter(r=>r.label!=='Нет подтверждения'&&r.label!=='Завершено')
 const ended=rows.filter(r=>r.label==='Завершено')
 const quiet=rows.filter(r=>r.label==='Нет подтверждения')
 const unavailable=!data||data.length>0&&data.every(r=>r.lost)
 const described=visible.map(r=>{
     const live=r.label==='Работает',stale=r.label==='Сигнал устарел'
     const branch=fresh&&r.task_id&&working.find(b=>b.taskId===r.task_id)
     const known=fresh&&(r.task_id?(branch?.task||knownTasks.find(t=>t.id===r.task_id)):(plans.find(p=>p.id===r.plan_id)||knownPlans.find(p=>p.id===r.plan_id)))
     const closed=known&&['COMPLETED','FAILED','CANCELLED','DEFERRED','DONE','REJECTED'].includes(known.status)
     const waiting=known&&!closed&&(eventWait(known)||ownerTask(known)||known.waiting?.on==='owner'||(r.task_id?known.status!=='RUNNING':known.status!=='ACTIVE'))
     const exactPlan=!r.task_id||!r.plan_id||branch?.activePlanIds?.includes(r.plan_id)
     const target=exactPlan?known:null
     const saved=(!waiting&&!closed)&&r.reportedActive===true&&(r.role==='dot-work'&&r.dotWorkflow==='running'?(stale||r.dotSourceLost):!!target&&target.status==='RUNNING'&&stale)
     const unverifiedLink=!fresh&&!!(r.task_id||r.plan_id)&&['start','heartbeat'].includes(r.phase)
     const state=unverifiedLink?'stale':closed?'stale':waiting||r.dotWorkflow==='inactive'?'wait':r.dotWorkflow==='unknown'||r.role==='dot-work'&&r.reportedActive===false?'stale':live||saved?'active':stale?'stale':'error'
     const label=unverifiedLink?(live?'Сигнал свежий · карточка не проверена':'Последний сигнал · карточка не проверена'):!closed&&!waiting&&r.dotWorkflow==='inactive'?'Ожидание':!closed&&!waiting&&r.dotWorkflow==='unknown'?'Статус карточки неизвестен':!closed&&!waiting&&r.role==='dot-work'&&r.reportedActive===false?'История сигнала':!closed&&!waiting&&r.dotSourceLost?'Последнее подтверждение · связь недоступна':closed?'Карточка закрыта':waiting?'Ожидает':saved?(clientName(r.client)?clientName(r.client)+' · статус сохранён':'Статус работы сохранён'):stale?'Нет свежего сигнала':r.label
     const id=r.task_id||r.plan_id
     return {r,state,label,id,target,stale:stale||unverifiedLink}
   })
 const statusText=status==='loading'?'Загрузка сигналов…':unavailable?'Источник сигналов недоступен':nested.issues.size||data.some(r=>r.dot_status&&r.dot_status!=='ok')?'Часть сигналов недоступна':!visible.length?'Нет свежих сигналов':null
 if(renderTeam)return renderTeam({activities:described,ended,quiet,statusText})
 return h('section',{className:'roleStrip','aria-label':'Агенты'},
   h('div',{className:'roleStripHead'},h('strong',null,'Агенты'),
      h('span',{role:'status'},statusText)),
   visible.length>0&&h('div',{className:'roleStripItems'},described.map(({r,state,label,id,target,stale})=>{     const props=target?.path&&openCard?{type:'button',onClick:()=>openCard(target)}:{}
     return h(props.onClick?'button':'span',{...props,className:'roleStripItem',key:roleKey(r),'data-role':r.role,'data-agent-state':state,
       title:stale?'Последний сигнал '+clock(r.heartbeat):undefined},
       h('i',{'aria-hidden':true}),h('b',null,r.name||r.role),h('span',null,label),id&&h('span',{className:'roleStripRef'},id))
   })),
   (ended.length>0||quiet.length>0)&&h('div',{className:'roleStripHistory'},
     ended.length>0&&h('details',null,h('summary',null,'Завершения · '+ended.length),ended.map(r=>h('div',{key:roleKey(r)},[r.name,r.task_id,clock(r.heartbeat)].filter(Boolean).join(' · ')))),
     quiet.length>0&&h('details',null,h('summary',null,'Без отдельного сигнала · '+quiet.length),quiet.map(r=>r.name).join(', '))))
}
// Roles are local reports, separate from provider-run counters. Only fresh
// confirmed activity creates a node; no extra inferred provider or task.
export function selectMapRoles(data,tick,working=[],fresh=false,allowUnlinkedDot=false,knownTasks=[],linkDot=true) {
 const valid=new Map()
 for(const row of Array.isArray(data)?data:[]){
   if(!row||typeof row.role!=='string'||!/^[a-z][a-z-]{0,39}$/.test(row.role))continue
   if((row.role==='dot-work')!==(row.source==='coordinator-report'))continue
   const previous=valid.get(row.role)
   // API normally has one row per role. On duplicate/missing observations prefer
   // the newest fact, and a non-working state over an equal-time active claim.
   if(!previous||!Number.isFinite(row.heartbeat)||
      Number.isFinite(previous.heartbeat)&&(row.heartbeat>previous.heartbeat||
      row.heartbeat===previous.heartbeat&&(row.lost||!['start','heartbeat'].includes(row.phase))))valid.set(row.role,row)
 }
 const core=[],byTask=new Map(),sysadmin=[]
  let dot=null
  const parent=valid.get('dot-work'),hasModern=!!parent&&Object.hasOwn(parent,'dot_status')
  const dotRows=hasModern?reportedDotRows(data,tick,working,fresh): (parent?[parent]:[])
  const dotLinks=[]
  const cards=new Map([...working.map(b=>b.task),...knownTasks].map(t=>[t.id,t]))
  for(const row of [...valid.values()].filter(r=>r.role!=='dot-work').concat(sysadminCapabilityRows(data),nestedRoleExecutions(data,tick).rows,dotRows)){
   const known=fresh&&cards.get(row.task_id)
   const inactiveCard=known&&(known.status!=='RUNNING'||eventWait(known))
   const linked=fresh&&row.task_id&&working.find(b=>b.taskId===row.task_id&&b.task?.path&&
     b.task.status==='RUNNING'&&!eventWait(b.task)&&(!row.plan_id||b.activePlanIds?.includes(row.plan_id)))
   const savedRole=!!linked&&row.source==='coordinator-execution-v1'&&row.reportedActive===true&&row.label==='Сигнал устарел'
   const observed=row.source==='coordinator-execution-v1'?row.label==='Работает'||savedRole:roleState(row,tick)==='Работает'||row.role==='dot-work'&&row.reportedStatus===true
   if(!['start','heartbeat'].includes(row.phase)||row.lost||!observed)continue
   if(row.role==='dot-work'){
      // A fresh report may precede its card. Only a verified card receives a ray.
      if(inactiveCard&&(hasModern||allowUnlinkedDot)||hasModern&&row.task_id&&!linked&&!allowUnlinkedDot)continue
      if(row.transportLost&&row.task_id&&!allowUnlinkedDot&&!linked)continue
      const branch=linkDot&&linked
      dotLinks.push({target:branch?branch.task:null,taskId:row.task_id,planId:row.plan_id,
        activePlanIds:branch?(branch.activePlanIds||[]).filter(id=>!row.plan_id||row.plan_id===id):[],
        key:row.task_id||row.plan_id||'core', member:row.execution_id||String(row.started), saved:row.reportedStatus===true, sourceLost:row.transportLost===true, lastSignal:row.heartbeat, started:row.started})
      continue
   }
   if(inactiveCard)continue
   const item={role:row.role,label:row.name||row.role,key:roleKey(row),placement:linked?'task':'core',target:linked?linked.task:null,planId:row.plan_id,taskId:row.task_id,client:row.source==='coordinator-execution-v1'?row.client:null,savedStatus:savedRole,lastSignal:row.heartbeat}
   if(row.role==='technician'&&Array.isArray(valid.get('technician')?.capabilities)){sysadmin.push(item);continue}
   if(linked){
     if(!byTask.has(linked.taskId))byTask.set(linked.taskId,[])
     byTask.get(linked.taskId).push(item)
   }else core.push(item)
 }
  if(sysadmin.length){
    const first=sysadmin[0],sameTask=first.target&&sysadmin.every(x=>x.target&&x.taskId===first.taskId);
    const node={...first,role:'technician',label:'Сисадмин',key:'role:technician',placement:sameTask?'task':'core',target:sameTask?first.target:null,taskId:sameTask?first.taskId:null,planId:sameTask?first.planId:null,client:null,savedStatus:sysadmin.every(x=>x.savedStatus),lastSignal:Math.max(...sysadmin.map(x=>x.lastSignal||0))};
    if(sameTask){if(!byTask.has(first.taskId))byTask.set(first.taskId,[]);byTask.get(first.taskId).push(node)}else core.push(node);
  }
  if(dotLinks.length){
    const visible=dotVisibleLinks(dotLinks),one=visible.length===1?visible[0]:null
    dot={role:'dot-work',label:'Dot',placement:'above-coordinator',target:one?.target||null,
      taskId:one?.taskId||null,planId:one?.planId||null,
      activePlanIds:[...new Set(dotLinks.flatMap(x=>x.activePlanIds))],links:dotLinks, savedStatus:visible.every(x=>x.saved), mixedStatus:visible.some(x=>x.saved)&&visible.some(x=>!x.saved), sourceLost:dotLinks.some(x=>x.sourceLost), lastSignal:Math.max(...visible.map(x=>x.lastSignal||0)),
      ...(hasModern?{streams:[...new Set(dotLinks.filter(x=>x.target).map(x=>x.key))].sort(),members:dotLinks.map(x=>x.member).sort()}:{}),
    }
  }
  return {core,byTask,dot}
}
// A standalone handle keeps the avatar alive across the real session; it is not another task stream.
// Preserve all original members for lifecycle proof.
export function dotVisibleLinks(links=[]){
  const cardLinks=links.filter(x=>x.taskId||x.planId)
  return cardLinks.length?cardLinks:links
}
// Derive each task's eligible role-linked plan IDs separately; a global
// plan activity flag must never energize a different task's relationship.
export function eligibleRolePlanIds(branch,linkedRoles,activePlans){
  if(branch?.task?.status!=='RUNNING'||eventWait(branch.task)||!linkedRoles?.length)return []
  const allowed=new Set(activePlans.filter(p=>p.wait?.kind!=='event'&&p.waiting?.on!=='owner').map(p=>p.id))
  return [...new Set((branch.activePlanIds||[]).filter(id=>allowed.has(id)&&linkedRoles.some(r=>!r.planId||r.planId===id)))]
}
// Dot reports are explicit local observations, not inferred card activity.
// Card completeness gates outgoing task/plan links, not an independently
// confirmed personal-assistant observation. Keep the core honest and useful.
export function resolveDotObservation(data,now,working,tasksFresh,motionReady,knownTasks=[]){
  const observation=dotObservationState(data,now,true)
  const roles=selectMapRoles(data,now,working,tasksFresh,true,knownTasks,motionReady)
  if(roles.dot){
    // Explicit recorded work is not ended by the heartbeat TTL. Keep the same member and epoch.
    observation.state='active'; observation.epoch=Math.min(...roles.dot.links.map(x=>x.started));
    if(Array.isArray(observation.proof))observation.proof=observation.proof.map(x=>roles.dot.links.some(l=>l.member===x.id)?{...x,state:'active'}:x);
    roles.dot.linkageUnavailable=!motionReady||dotVisibleLinks(roles.dot.links).every(link=>link.taskId&&!link.target)
  }else if(observation.state!=='active')roles.dot=null
  if(observation.state==='active'&&!roles.dot)observation.state='unknown'
  const lastDotTasks=lastConfirmedDotTasks(data,now,working,motionReady)
  const represented=new Set(roles.dot?.links.map(link=>link.taskId)||[])
  const otherDotTasks=[...lastDotTasks].filter(([id])=>!represented.has(id))
  const staleNotice=otherDotTasks.length?{count:otherDotTasks.length,at:Math.max(...otherDotTasks.map(([,at])=>at))}:null
  const standalone=observation.state==='expired'?dotAttemptRows(data,now).filter(r=>!r.task_id&&!r.plan_id&&r.reported_active!==false&&roleState(r,now)==='Сигнал устарел'&&now-r.heartbeat<86400000):[]
  // Last-known identity remains visible only while the corresponding card is actually RUNNING.
  // It does not become a live role or a travelling pulse merely because the card remains open.
  const unconfirmedAt=!roles.dot?(staleNotice?.at??(standalone.length?Math.max(...standalone.map(r=>r.heartbeat)):null)):null
  return {roles,observation,staleNotice,unconfirmedAt,lastDotTasks}
}
export function lastConfirmedDotTasks(data,now,working,complete){
  const result=new Map()
  if(!complete||!Array.isArray(data))return result
  const parent=data.filter(r=>r?.role==='dot-work')
  if(parent.length!==1||parent[0].lost)return result
  const row=parent[0]
  const attempts=Object.hasOwn(row,'dot_status')?dotAttemptRows(data,now):row.source==='coordinator-report'?[row]:[]
  const latest=new Map()
  for(const r of attempts){
    if(!r.task_id||r.reported_active===false)continue
    const prev=latest.get(r.task_id)
    if(!prev||r.heartbeat>prev.heartbeat||(r.heartbeat===prev.heartbeat&&['done','error'].includes(r.phase)))latest.set(r.task_id,r)
  }
  for(const [taskId,r] of latest){
    // Terminal proofs are retained for 24h; older stale attempts must not reappear when a newer terminal ages out.
    if(roleState(r,now)!=='Сигнал устарел'||now-r.heartbeat>=86400000)continue
    if(working.some(b=>b.taskId===taskId&&b.task?.path&&b.task.status==='RUNNING'&&!eventWait(b.task)&&(!r.plan_id||b.activePlanIds?.includes(r.plan_id))))result.set(taskId,r.heartbeat)
  }
  return result
}
export function staleDotNotice(data,now,working,complete){
  const map=lastConfirmedDotTasks(data,now,working,complete)
  return map.size?{count:map.size,at:Math.max(...map.values())}:null
}
export function dotObservationState(data,now,complete){
  if(!complete||!Array.isArray(data))return {state:'unknown',epoch:null}
  const matches=data.filter(r=>r?.role==='dot-work')
  if(matches.length!==1)return {state:'unknown',epoch:null}
  const r=matches[0]
  if(r.lost)return {state:'unknown',epoch:null}
  if(Object.hasOwn(r,'dot_status')){
    const rows=dotAttemptRows(data,now)
    const active=rows.filter(x=>roleState(x,now)==='Работает')
    const proof=rows.map(x=>({id:x.execution_id,state:roleState(x,now)==='Работает'?'active':roleState(x,now)==='Сигнал устарел'?'expired':'terminal'}))
    if(active.length)return {state:'active',epoch:Math.min(...active.map(x=>x.started)),proof}
    if(!rows.length)return {state:'unknown',epoch:null,proof:[]}
    const newest=rows.reduce((a,b)=>a.heartbeat>=b.heartbeat?a:b)
    return {state:roleState(newest,now)==='Сигнал устарел'?'expired':'terminal',epoch:newest.started,proof}
  }
  if(r.source!=='coordinator-report')return {state:'unknown',epoch:null}
  const value=roleState(r,now)
  const state=value==='Работает'?'active':value==='Сигнал устарел'?'expired':['Завершено','Ошибка'].includes(value)?'terminal':'unknown'
  return {state,epoch:state==='unknown'?null:r.started}
}
// A bounded nested projection, not a local scan or inferred RUNNING card.
export function reportedDotRows(data,now,working,fresh){
  const rows=dotAttemptRows(data,now),latest=new Map()
  const parent=Array.isArray(data)?data.find(r=>r?.role==='dot-work'):null
  const authoritative=parent?.dot_workflow_v1===true,transportLost=parent?.dot_transport_lost===true
  for(const r of rows){
    const key=r.task_id||r.plan_id||'core',prev=latest.get(key)
    if(!prev||r.started>prev.started||r.started===prev.started&&(r.heartbeat>prev.heartbeat||r.heartbeat===prev.heartbeat&&['done','error'].includes(r.phase)))latest.set(key,r)
  }
  return [...latest.values()].filter(r=>['start','heartbeat'].includes(r.phase)&&r.reported_active!==false).flatMap(r=>{
    const state=roleState(r,now)
    if(authoritative){
      if(r.reported_active!==true||!['running','standalone'].includes(r.workflow))return []
      // An exact validated workflow is durable; heartbeat age is only freshness.
      // After network loss retain the saved identity, never a fresh observation.
      return [{...r,reportedStatus:transportLost||state!=='Работает',transportLost}]
    }
    if(state==='Работает')return [r]
    if(state!=='Сигнал устарел'||r.reported_active!==true&&now-r.heartbeat>=86400000)return []
    if(r.task_id&&(!fresh||!working.some(b=>b.taskId===r.task_id&&b.task?.path&&b.task.status==='RUNNING'&&!eventWait(b.task)&&(!r.plan_id||b.activePlanIds?.includes(r.plan_id)))))return []
    if(!r.task_id&&r.plan_id)return [] // no persistent plan-only claim without a verified card
    return [{...r,reportedStatus:true}]
  })
}
export function dotAttemptRows(data,now){
  const parents=Array.isArray(data)?data.filter(r=>r?.role==='dot-work'):[]
  if(parents.length!==1||parents[0].lost||parents[0].dot_status!=='ok'||!Array.isArray(parents[0].dot_attempts)||parents[0].dot_attempts.length>512)return []
  const seen=new Set(),freshKeys=new Set(),rows=[]
  for(const e of parents[0].dot_attempts){
    if(e?.source!=='coordinator-report'||e.role!=='dot-work'||typeof e.execution_id!=='string'||!/^[a-f0-9]{64}$/.test(e.execution_id)||seen.has(e.execution_id)||
       !['fresh','stale','terminal'].includes(e.freshness)||!Number.isSafeInteger(e.started)||!Number.isSafeInteger(e.heartbeat)||e.started<=0||e.heartbeat<e.started||e.heartbeat>now||
       (e.task_id!==null&&!/^T-[0-9]{4,8}$/.test(e.task_id))||(e.plan_id!==null&&!/^P-[0-9]{4,8}$/.test(e.plan_id))||
       (e.phase==='start'&&e.started!==e.heartbeat)||(e.phase==='heartbeat'&&e.started>=e.heartbeat)||
       (e.freshness==='terminal'?!['done','error'].includes(e.phase):!['start','heartbeat'].includes(e.phase)))return []
    if(parents[0].dot_workflow_v1===true&&(typeof e.reported_active!=='boolean'||e.reported_active&&!['running','inactive','unknown','standalone'].includes(e.workflow)))return []
    seen.add(e.execution_id)
    if(e.freshness==='terminal'&&now-e.heartbeat>=86400000)continue
    const state=roleState(e,now)
    if(state==='Нет подтверждения')return []
    if(e.freshness==='stale'){
      // A declared stale event must not become fresh merely by local clock skew.
      if(state==='Работает')continue
    }
    if(state==='Работает'){
      const key=e.task_id||e.plan_id||'core'
      if(freshKeys.has(key))return []
      freshKeys.add(key)
    }
    rows.push(e)
  }
  return rows
}
// Exact prior member ending, not an unrelated historical termination.
export function dotMembersEnded(previous,proof){
  if(!Array.isArray(previous)||!previous.length||!Array.isArray(proof))return false
  const states=new Map(proof.map(x=>[x.id,x.state]))
  return previous.every(id=>['terminal','expired'].includes(states.get(id)))
}
// Convert exact public execution identity to an internal monotonic token. We
// never render the opaque hash into user-facing markup/DOM data attributes.
// This registry lives for the mounted map and never reuses an attempt token.
export function projectDotEpochs(registry,dot,proof){
  if(!Array.isArray(proof))return {streams:undefined,proof:undefined}
  const token=id=>{
    if(!registry.ids.has(id))registry.ids.set(id,++registry.next)
    return String(registry.ids.get(id))
  }
  const entries=proof.map(x=>[token(x.id),x.state])
  return {streams:dot?.streams?dot.links.filter(x=>dot.streams.includes(x.key)).map(x=>x.key+':'+token(x.member)).join(','):undefined,
    proof:entries.map(([id,state])=>id+':'+state).join(',')}
}
// One finite, noninteractive ghost. Keep the layout slot during its dissolve.
export function useDotPresence(slotRef,active,state,epoch,members=null,proof=null,independent=false){
  const last=React.useRef(null),ghost=React.useRef(null),timer=React.useRef(null),birthCycle=React.useRef(false),departingMembers=React.useRef(null)
  const signature=members?members.join(','):null
  const proofSignature=Array.isArray(proof)?proof.map(x=>x.id+':'+x.state).join(','):null
  const latest=React.useRef({active,state,epoch,members,independent});latest.current={active,state,epoch,members,independent}
  const clear=()=>{
    clearTimeout(timer.current);timer.current=null
    ghost.current?.remove();ghost.current=null;departingMembers.current=null
    slotRef.current?.classList.remove('dotBorn','dotBornAlt','dotReturning')
  }
  const enabled=()=>!document.hidden&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const follow=()=>slotRef.current?.dispatchEvent(new CustomEvent('map-geometry-motion',{bubbles:true}))
  const particles=(node)=>{
    for(let i=0;i<8;i++){
      const spark=document.createElement('i'),angle=i*Math.PI/4
      spark.style.setProperty('--dx',Math.round(Math.cos(angle)*30)+'px')
      spark.style.setProperty('--dy',Math.round(Math.sin(angle)*22)+'px')
      node.append(spark)
    }
  }
  React.useLayoutEffect(()=>{
    const slot=slotRef.current;if(!slot)return
    const previous=last.current
    const artwork=active?(previous?.active&&previous.artwork?previous.artwork:slot.querySelector?.('.dotNeuralArt')?.cloneNode?.(true)):null
    last.current={active,state,epoch,members,independent,artwork}
    if(!enabled()||state==='unknown'){clear();return}
    if(departingMembers.current&&!dotMembersEnded(departingMembers.current,proof))clear()
    const overlap=members&&previous?.members&&members.some(id=>previous.members.includes(id))
    if(active&&(!previous?.active||(members&&previous.members?!overlap:previous.epoch!==epoch))){
      clear();birthCycle.current=!birthCycle.current;slot.classList.add('dotBorn');if(birthCycle.current)slot.classList.add('dotBornAlt')
      const node=document.createElement('span');node.className='dotBirthParticles';node.setAttribute('aria-hidden','true');particles(node)
      ghost.current=node;slot.append(node);follow()
      timer.current=setTimeout(()=>{clear()},700)
    }else if(!active&&previous?.active&&(previous.members?dotMembersEnded(previous.members,proof):previous.epoch===epoch)&&['terminal','expired'].includes(state)){
      clear()
      const node=document.createElement('span');node.className='dotReturnGhost'+(previous.independent?' dotSelfGhost':'');node.setAttribute('aria-hidden','true');if(previous.artwork){node.append(previous.artwork.cloneNode(true));node.dataset.neuralGhost='yes'}particles(node)
      ghost.current=node;departingMembers.current=previous.members;slot.append(node);slot.classList.add('dotReturning');follow()
      timer.current=setTimeout(()=>{clear();follow()},1240)
    }else if(!active&&previous?.active){clear()}
  },[active,state,epoch,signature,proofSignature,independent])
  React.useEffect(()=>{
    const media=window.matchMedia('(prefers-reduced-motion: reduce)')
    const reset=()=>{clear();const state=latest.current;last.current={...state,artwork:state.active?slotRef.current?.querySelector?.('.dotNeuralArt')?.cloneNode?.(true):null}}
    document.addEventListener('visibilitychange',reset);media.addEventListener?.('change',reset);window.addEventListener('pagehide',reset)
    return()=>{document.removeEventListener('visibilitychange',reset);media.removeEventListener?.('change',reset);window.removeEventListener('pagehide',reset);clear()}
  },[])
}
// A friendly, original flower avatar. The existing Dot lifecycle owns its visibility.
// Animation is cosmetic: no new execution signal or fake heartbeat is emitted.
function DotNeuralArt(){
 const id='dot-flower-'+React.useId().replace(/[^a-zA-Z0-9_-]/g,'')
 const gradient=(name)=>'url(#'+id+'-'+name+')'
 return h('svg',{className:'dotNeuralArt dotFlowerArt',viewBox:'0 0 120 120','aria-hidden':true,focusable:false},
  h('defs',null,
   h('radialGradient',{id:id+'-halo'},h('stop',{offset:'0%',stopColor:'#6df8d0',stopOpacity:'.32'}),h('stop',{offset:'65%',stopColor:'#76cbff',stopOpacity:'.11'}),h('stop',{offset:'100%',stopColor:'#5480d0',stopOpacity:'0'})),
   h('linearGradient',{id:id+'-petal',x1:'18%',y1:'4%',x2:'84%',y2:'96%'},h('stop',{offset:'0%',stopColor:'#f3ffe4'}),h('stop',{offset:'39%',stopColor:'#b6ffde'}),h('stop',{offset:'76%',stopColor:'#55dbb1'}),h('stop',{offset:'100%',stopColor:'#56bde1'})),
   h('radialGradient',{id:id+'-face',cx:'43%',cy:'32%',r:'65%'},h('stop',{offset:'0%',stopColor:'#f3ffe5'}),h('stop',{offset:'65%',stopColor:'#a1f3c3'}),h('stop',{offset:'100%',stopColor:'#91eac3',stopOpacity:'0'}))),
  h('circle',{cx:60,cy:60,r:58,fill:gradient('halo'),className:'dotFlowerHalo'}),
  h('g',{className:'dotFlowerBody'},
   h('path',{d:'M60 11 C74 4 86 14 86 29 C101 24 114 35 111 50 C123 60 113 79 98 83 C99 99 85 110 71 101 C60 115 43 112 35 100 C20 105 7 93 13 78 C-1 69 1 49 16 43 C13 27 26 16 41 22 C44 10 52 8 60 11Z',fill:gradient('petal'),stroke:'#d5ffe6',strokeWidth:'.85',strokeOpacity:'.75'}),
   h('circle',{cx:60,cy:59,r:36,fill:gradient('face')}),
   h('path',{d:'M36 28 Q44 20 52 22 M78 25 Q87 30 90 38',fill:'none',stroke:'#faffef',strokeWidth:'1.7',strokeLinecap:'round',opacity:'.68'}),
   h('g',{className:'dotFlowerEyes'},
    h('ellipse',{cx:47,cy:56,rx:5.1,ry:7.0,fill:'#182b36'}),h('ellipse',{cx:73,cy:56,rx:5.1,ry:7.0,fill:'#182b36'}),
    h('circle',{cx:48.5,cy:53.4,r:1.55,fill:'#fff'}),h('circle',{cx:74.5,cy:53.4,r:1.55,fill:'#fff'})),
   h('path',{d:'M54 69 Q60 75 66 69',fill:'none',stroke:'#254748',strokeWidth:'2.3',strokeLinecap:'round'}),
   h('ellipse',{cx:37,cy:66,rx:5.5,ry:2.7,fill:'#42b897',opacity:'.35'}),h('ellipse',{cx:83,cy:66,rx:5.5,ry:2.7,fill:'#42b897',opacity:'.35'})),
  h('g',{className:'dotFlowerSparkles'},
   h('path',{d:'M106 12v12m-6-6h12',stroke:'#f2ffdc',strokeWidth:'1.8',strokeLinecap:'round'}),
   h('path',{d:'M17 11v8m-4-4h8',stroke:'#b9fef1',strokeWidth:'1.5',strokeLinecap:'round'}),
   h('circle',{cx:106,cy:99,r:2,fill:'#ccfff1'})))
}
function DeepSeekWhaleArt(){
 const id='whale-'+React.useId().replace(/[^a-zA-Z0-9_-]/g,'')
 const url=s=>'url(#'+id+'-'+s+')'
 return h('svg',{className:'deepSeekWhaleArt',viewBox:'0 0 160 120','aria-hidden':true,focusable:false},
  h('defs',null,
   h('radialGradient',{id:id+'-halo'},h('stop',{offset:'8%',stopColor:'#71ddff',stopOpacity:'.35'}),h('stop',{offset:'100%',stopColor:'#3b73e9',stopOpacity:'0'})),
   h('linearGradient',{id:id+'-body',x1:'18%',y1:'15%',x2:'82%',y2:'100%'},h('stop',{offset:'0%',stopColor:'#dcfaff'}),h('stop',{offset:'32%',stopColor:'#65d4ff'}),h('stop',{offset:'70%',stopColor:'#4286f1'}),h('stop',{offset:'100%',stopColor:'#405fc6'})),
   h('linearGradient',{id:id+'-fin',x1:'0%',y1:'0%',x2:'100%',y2:'100%'},h('stop',{offset:'0%',stopColor:'#7decff'}),h('stop',{offset:'100%',stopColor:'#4569db'}))),
  h('ellipse',{cx:80,cy:62,rx:77,ry:56,fill:url('halo'),className:'whaleHalo'}),
  h('g',{className:'whaleBody'},
   h('path',{d:'M116 66 Q134 47 145 44 Q148 52 142 60 Q150 64 151 73 Q138 78 123 72Z',fill:url('fin'),stroke:'#93daff',strokeWidth:'1.1',className:'whaleTail'}),
   h('path',{d:'M13 65 C12 44 31 30 57 30 C92 29 102 46 119 55 Q133 61 126 71 Q118 87 83 94 C46 102 14 87 13 65Z',fill:url('body'),stroke:'#b6ecff',strokeWidth:'1.1'}),
   h('path',{d:'M18 73 Q31 91 74 94 Q107 94 122 77 Q88 85 56 81 Q29 80 18 73Z',fill:'#c4f3ff',opacity:'.73'}),
   h('path',{d:'M75 79 Q84 80 95 77 Q91 96 78 100 Q72 91 75 79Z',fill:url('fin'),stroke:'#8ddfff',strokeWidth:'1.1',className:'whaleFlipper'}),
   h('path',{d:'M31 45 Q46 31 65 36',fill:'none',stroke:'#f5fdff',strokeWidth:'2.5',strokeLinecap:'round',opacity:'.74'}),
   h('g',{className:'whaleEye'},h('ellipse',{cx:39,cy:59,rx:5.8,ry:7.0,fill:'#112b54'}),h('circle',{cx:40.9,cy:56.4,r:1.8,fill:'#fff'})),
   h('path',{d:'M24 69 Q33 78 45 71',fill:'none',stroke:'#28558c',strokeWidth:'2.3',strokeLinecap:'round'}),h('ellipse',{cx:48,cy:70,rx:6.5,ry:3,fill:'#80c6ff',opacity:'.65'}),
   h('g',{className:'whaleSpray'},h('path',{d:'M61 27 Q49 18 51 10 M62 27 Q68 11 79 10 M62 26 Q61 17 63 11',fill:'none',stroke:'#b6f5ff',strokeWidth:'2.6',strokeLinecap:'round'}),h('circle',{cx:48,cy:8,r:2.1,fill:'#c5efff'}),h('circle',{cx:82,cy:7,r:2.4,fill:'#c5efff'}))),
  h('g',{className:'whaleBubbles'},h('circle',{cx:18,cy:24,r:2.2,fill:'#9adfff'}),h('circle',{cx:142,cy:22,r:3,fill:'none',stroke:'#81dcff'}),h('circle',{cx:145,cy:101,r:2.1,fill:'#9adfff'})))
}
function DeepSeekDock({rows,openCard,display}){
 const cards=rows.filter(r=>!r.session&&TASK_ID.test(r.task.id)),visible=cards.length?cards:rows
 const one=visible.length===1?visible[0]:null,clickable=!!one?.task?.path&&typeof openCard==='function'&&!display
 const staleRows=visible.filter(r=>r.stale),lastSignal=staleRows.length?Math.max(...staleRows.map(r=>Date.parse(r.event.observed_at)||0)):0
 const dockRef=React.useRef(null)
 React.useLayoutEffect(()=>{const node=dockRef.current;if(!node||document.hidden||window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;node.dataset.whaleBorn='yes';node.dispatchEvent(new CustomEvent('map-geometry-motion',{bubbles:true}));const t=setTimeout(()=>{delete node.dataset.whaleBorn},700);return()=>clearTimeout(t)},[])
 return h('div',{ref:dockRef,className:'coreWhaleDock','data-direct-deepseek':'yes','data-whale-session':rows.some(r=>r.session)?'yes':undefined,'data-whale-task-ids':cards.map(r=>r.task.id).join(','),'data-whale-stale':staleRows.length?'yes':undefined},
   h(clickable?'button':'span',{className:'mapAgent coreWhaleOrb',type:clickable?'button':undefined,onClick:clickable?()=>openCard(one.task):undefined,
      'aria-label':'DeepSeek · Оркестратор · '+visible.map(r=>r.session?'Работа в чате':r.task.id).join(', ')+(staleRows.length?' · последний сигнал '+clock(lastSignal):''),title:display?undefined:visible.map(r=>r.session?'Работа в чате':r.task.id).join(', ')+(staleRows.length?' · последний сигнал '+clock(lastSignal):'')},
    h('span',{className:'agentCaption'},h('strong',null,'DeepSeek'),
      h('span',null,(staleRows.length===visible.length?'Работает по сохранённому статусу':'Подключён к AI-Hub')+(visible.length>1?' · потоки: '+visible.length:'')),
      staleRows.length>0&&h('span',{className:'whaleFreshness'},'последний сигнал · '+clock(lastSignal))),
    h('span',{className:'whaleLivingSphere','aria-hidden':true},h(DeepSeekWhaleArt))))
}
export function DotCoordinatorNode({target,taskId,planId,links=[],streams,streamEpochs,linkageUnavailable=false,savedStatus=false,mixedStatus=false,sourceLost=false,lastSignal=0,openCard,display=false}){
 const clickable=!!target&&typeof openCard==='function'
  const visible=dotVisibleLinks(links),count=visible.length||1
  const linkedCount=visible.filter(x=>x.target).length
  const partial=linkedCount>0&&linkedCount<count
  const independent=visible.length>0&&visible.every(x=>!x.taskId&&!x.planId)
  const details=['Dot · Оркестратор · '+(sourceLost?'Последнее подтверждение; связь недоступна':savedStatus?'В работе по сохранённому статусу; последний сигнал '+clock(lastSignal):'Работает'),count>1?'Параллельные потоки: '+count:null,...(linkageUnavailable?['Связь с карточками не подтверждена']:count>1?visible.map(x=>x.taskId||x.planId||'Отдельная работа'):[taskId,planId]),clickable?'Открыть карточку задачи':null].filter(Boolean).join(' · ')
 return h('div',{className:'coreDotDock','data-role-node':'dot-work','data-placement':'above-coordinator',
    'data-role-target':clickable||display?target?.id:undefined,'data-dot-independent':independent?'yes':undefined,'data-dot-streams':streams?.join(','),'data-dot-stream-epochs':streamEpochs,'data-dot-stream-count':count,'data-dot-source-lost':sourceLost?'yes':undefined},
   h(clickable?'button':'span',{className:'mapAgent coreDotOrb',type:clickable?'button':undefined,title:display?undefined:details,'aria-label':details,
       onClick:clickable?()=>openCard(target):undefined,style:{'--orb-tone':'#93f0cd'}},
     h('span',{className:'agentPlasma dotLivingSphere','aria-hidden':true},h(DotNeuralArt)),
     h('span',{className:'agentCaption'},h('strong',null,'Dot'),h('span',null,sourceLost?'Статус сохранён · связь недоступна':savedStatus?'В работе · статус сохранён':mixedStatus?'В работе · часть статусов сохранена':independent?'Подключён к AI-Hub':linkageUnavailable?'Работает · без связи с карточками':partial?'Работает · связано '+linkedCount+' из '+count:count>1?'Работает · потоки: '+count:'Работает'))))
}
export function MapRoleNode({role,label,placement,target,taskId,planId,client,savedStatus=false,lastSignal=0,openCard,display=false}) {
 const linked=placement==='task'&&target
 const clickable=linked&&typeof openCard==='function'
 return h('div',{className:'mapRoleDock','data-placement':placement,'data-role-node':role,'data-role-target':linked?target.id:undefined},
   h(clickable?'button':'span',{className:'mapAgent mapRoleOrb',type:clickable?'button':undefined,
     onClick:clickable?()=>openCard(target):undefined,title:display?undefined:[label,savedStatus?'В работе · статус сохранён; последний сигнал '+clock(lastSignal):'Работает',taskId,planId,clientName(client)].filter(Boolean).join(' · '),'aria-label':clickable?label+(savedStatus?' · В работе, статус сохранён':' · Работает')+' · открыть '+target.id:undefined,
     style:{'--orb-tone':client==='deepseek'?'#75d8ff':'#7cf1c9'}},
     h('span',{className:'agentPlasma'+(client==='deepseek'?' whaleWorkerArt':''),'data-whale-stale':savedStatus?'yes':undefined,'aria-hidden':true},client==='deepseek'?h(DeepSeekWhaleArt):[h('i',{key:1}),h('i',{key:2}),h('i',{key:3})]),
     h('span',{className:'agentCaption'},h('strong',null,label),h('span',null,clientName(client)?clientName(client)+(savedStatus?' · статус сохранён':' · работает'):savedStatus?'В работе · статус сохранён':'Работает · '+(role==='dot-work'?'помощник':'агент')))))
}
export function CoreRoleNodes({rows=[],display=false}){
 return rows.length?h('div',{className:'mapCoreRoles','aria-label':'Подтверждённая работа у Координатора'},
   rows.map(r=>h(MapRoleNode,{...r,key:roleKey(r),display}))):null
}
export function TaskRoleNodes({rows=[],openCard,display=false}){
 return rows.length?h('div',{className:'mapTaskRoles','aria-label':'Подтверждённые роли задачи'},
   rows.map(r=>h(MapRoleNode,{...r,key:roleKey(r),openCard,display}))):null
}
// A deterministic presentation budget, not a change to task status or graph membership.
export function adaptiveMapLayout(groups,width,height,priority=()=>0){
 const narrow=width<820,total=groups.reduce((n,g)=>n+Math.max(1,g.children.length),0),compact=narrow||total>5||height<550;
 const stacked=!narrow&&compact&&total>=2*Math.max(1,Math.floor((height-42)/69));
 const row=stacked?42:compact?62:142,gap=stacked?2:compact?7:12;
 const capacity=narrow?Math.max(1,Math.min(3,Math.floor((height-Math.min(260,height*.58)-30)/(row+gap)))):Math.max(1,Math.min(stacked?18:compact?10:3,Math.floor((height-42)/(row+gap))));
 const costOf=b=>stacked&&b&&priority(b)>0?1.5:1;
 const sides=[[],[]],used=[0,0],visible=new Set(),allocated=new Map();
 const ordered=groups.map(g=>({...g,children:[...g.children].sort((a,b)=>priority(b)-priority(a)||a.taskId.localeCompare(b.taskId))})).sort((a,b)=>Math.max(0,...b.children.map(priority))-Math.max(0,...a.children.map(priority))||a.id.localeCompare(b.id));
 // First distribute groups (one real child per visible plan when capacity permits).
 for(const g of ordered){
   const hidePlan=narrow&&g.plan&&g.children.length&&(capacity===1||priority(g.children[0])>0&&ordered.filter(x=>x.children.some(b=>priority(b)>0)).length>2&&capacity<=3);const cost=narrow&&g.plan&&g.children.length&&!hidePlan?2:costOf(g.children[0]);
   const side=used[0]<=used[1]?0:1;
   const i=used[side]+cost<=capacity?side:used[1-side]+cost<=capacity?1-side:-1;
   if(i<0){continue;}
   const children=g.children.slice(0,1),item={...g,plan:hidePlan?undefined:g.plan,children};sides[i].push(item);allocated.set(g.id,{item,i,g});used[i]+=cost;
   if(item.plan)visible.add(item.plan.id);for(const b of children)visible.add(b.taskId);
   // Prefer a second genuinely executing child over a group without observed work.
   for(const b of g.children.slice(1).filter(x=>priority(x)>0)){const cost=costOf(b);if(used[i]+cost>capacity)break;item.children.push(b);visible.add(b.taskId);used[i]+=cost;}
 }
 // At narrowest height a plan+task may not fit together: keep the task, plan in the list.
 if(narrow&&capacity===1)for(const g of ordered){if(allocated.has(g.id)||!g.children.length)continue;const i=used[0]<capacity?0:used[1]<capacity?1:-1;if(i<0)break;const child=g.children[0];sides[i].push({id:g.id,children:[child]});used[i]++;visible.add(child.taskId);}
 const pending=ordered.flatMap(g=>g.children.slice(1).map(b=>({g,b}))).sort((a,b)=>priority(b.b)-priority(a.b)||a.b.taskId.localeCompare(b.b.taskId));
 for(const {g,b} of pending){const a=allocated.get(g.id);const cost=costOf(b);if(!a||visible.has(b.taskId)||used[a.i]+cost>capacity)continue;a.item.children.push(b);used[a.i]+=cost;visible.add(b.taskId)}
 const hidden=ordered.flatMap(g=>[...(g.plan&&!visible.has(g.plan.id)?[{card:g.plan,plan:true}]:[]),...g.children.filter(b=>!visible.has(b.taskId)).map(b=>({card:b.task,branch:b,plan:false}))]);
 if(hidden.length){
   const full=[[],[]],counts=[0,0],all=new Set();
   // Cards of one plan normally stay together; split only an oversized group to balance
   // fixed screen space. The single actual plan remains once; linked child rays keep its ID.
   const target=Math.ceil(ordered.reduce((n,g)=>n+g.children.length+Number(!!g.plan),0)/2);
   for(const g of ordered){const i=counts[0]<=counts[1]?0:1,other=1-i,space=Math.max(1,target-counts[i]-Number(!!g.plan));
     const first=g.children.length+Number(!!g.plan)>target&&g.children.length>space?g.children.slice(0,space):g.children,rest=g.children.slice(first.length);
     full[i].push({...g,children:first});counts[i]+=first.length+Number(!!g.plan);if(g.plan)all.add(g.plan.id);for(const b of first)all.add(b.taskId);
     if(rest.length){full[other].push({id:g.id+':continued',children:rest});counts[other]+=rest.length;for(const b of rest)all.add(b.taskId)}
   }
   const sideWidth=Math.max(95,narrow?(width-24)/2:(width*.35-24)),cols=Math.max(2,Math.min(narrow?4:8,Math.floor(sideWidth/(narrow?43:130))));
   const groupRows=gs=>{let rows=0,pending=0;for(const g of gs){if(g.plan){rows+=Math.ceil(pending/cols)+1;pending=0}pending+=g.children.length}return rows+Math.ceil(pending/cols)};
   const grouped=Math.max(1,...full.map(groupRows)),microHeaders=!narrow&&grouped*21<=height-15,rows=microHeaders?grouped:Math.max(1,...counts.map(n=>Math.ceil(n/cols)));
   const rowHeight=narrow?Math.max(14,Math.min(28,Math.floor((height-125)/rows)-1)):Math.max(19,Math.min(32,Math.floor((height-35)/rows)-2));
   const microPan=rows*(rowHeight+(narrow?1:2))>(height-(narrow?73:1));return {sides:full,used:counts,visible:all,hidden:[],narrow,compact:true,stacked:!narrow,micro:true,microPan,microHeaders,microCols:cols,microRows:rows,microHeight:rowHeight,capacity:Math.max(...counts)};
 }
 return {sides,used,visible,hidden,narrow,compact,stacked,micro:false,capacity};
}
// Measure a stable budget: optional overflow control must not toggle density on and off.
function useMapSize(ref){
 const [size,set]=React.useState({width:1450,height:600});
 React.useLayoutEffect(()=>{const node=ref.current;if(!node)return;let frame=0;const read=()=>{frame=0;const r=node.getBoundingClientRect(),width=Math.round(r.width),isScene=node.classList.contains('mapScene'),height=Math.round(r.height-(isScene?27:0));if(width>0&&height>0)set(old=>old.width===width&&old.height===height?old:{width,height})};const queue=()=>{if(!frame)frame=requestAnimationFrame(read)};read();const ro=new ResizeObserver(queue);ro.observe(node);return()=>{ro.disconnect();if(frame)cancelAnimationFrame(frame)}},[ref]);return size;
}
// A bounded-height stack of real cards. The only horizontal pan is inside the
// strip itself when there are too many physical tabs for the available width.
export function floorStackGeometry(count,width){
 const card=Math.max(54,Math.min(280,Math.floor(width))),single=count<=1;
 const spaced=single||count*(card+6)-6<=width;
 const peek=spaced?card+6:Math.max(width<480?19:25,Math.min(card+6,Math.floor((width-card)/Math.max(1,count-1))));
 return {card,peek,spaced};
}
// An owner goal is metadata on an existing plan, never an executor or
// another graph node. The demo view must not expose goal titles.
export function goalMarkerText(markers,id,tasksFresh,displayProjection){
 const titles=tasksFresh&&!displayProjection&&PLAN_ID.test(id)&&markers instanceof Map?markers.get(id):null;
 if(!Array.isArray(titles)||!titles.length)return null;
 const clean=[...new Set(titles.filter(t=>typeof t==='string'&&t.trim()&&t.length<=120))];
 if(!clean.length)return null;
 return {short:clean.length===1?'Цель: '+clean[0]:'Цели: '+clean.length,full:(clean.length>1?'Цели':'Цель')+': '+clean.join(' / ')};
}
function GoalMarker({markers,id,tasksFresh,displayProjection}){
 const value=goalMarkerText(markers,id,tasksFresh,displayProjection);if(!value)return null;
 return h('span',{className:'ahpc-goal-marker',title:value.full,'aria-label':value.full},'◇ '+value.short);
}
function FloorStack({rows,zone,tasksFresh,displayProjection,detailEvents,openCard,goalMarkers}){
 const ref=React.useRef(null),size=useMapSize(ref),g=floorStackGeometry(rows.length,size.width);
 const bring=(el)=>{const root=ref.current;if(!root||!el)return;const b=root.getBoundingClientRect(),r=el.getBoundingClientRect();if(r.left<b.left)root.scrollLeft-=b.left-r.left;else if(r.right>b.right)root.scrollLeft+=r.right-b.right;};
 const nav=(event,i)=>{const key=event.key,idx=key==='ArrowRight'?i+1:key==='ArrowLeft'?i-1:key==='Home'?0:key==='End'?rows.length-1:null;if(idx===null)return;event.preventDefault();const next=ref.current?.querySelectorAll('.floorTask')[Math.max(0,Math.min(rows.length-1,idx))];if(next){bring(next);next.focus({preventScroll:true})}};
 return h('div',{ref,className:'mapFloorList floorStack','data-stack-count':rows.length,'data-stack-overlap':g.spaced?'no':'yes','aria-label':zone==='owner'?'Карточки, ждут меня':'Карточки в ожидании','style':{'--stack-card':g.card+'px','--stack-peek':g.peek+'px'},onWheel:e=>{if(ref.current&&ref.current.scrollWidth>ref.current.clientWidth&&Math.abs(e.deltaY)>Math.abs(e.deltaX))ref.current.scrollLeft+=e.deltaY}},h('div',{className:'floorStackTrack'},rows.map((r,i)=>{
   const t=r.card,owner=zone==='owner',events=detailEvents(t),goal=r.plan?goalMarkerText(goalMarkers,t.id,tasksFresh,displayProjection):null;
   return h('div',{key:r.key,className:(owner?'mapNode':r.plan?'mapPlan':'mapNode')+' floorCard','data-owner-id':owner?t.id:undefined,'data-plan':!owner&&r.plan?t.id:undefined,'data-id':!owner&&!r.plan?t.id:undefined,'data-workflow':!tasksFresh?'unknown':zone,style:{zIndex:i+1}},
    h('button',{className:(owner?'ownerTask ':'')+'floorTask',type:'button',disabled:!!displayProjection||!t.path,...events,onFocus:displayProjection?undefined:e=>{bring(e.currentTarget);events.onFocus?.(e)},onKeyDown:displayProjection?undefined:e=>{events.onKeyDown?.(e);nav(e,i)},'aria-label':displayProjection?undefined:[t.id,tasksFresh?r.kind:'Данные не свежие',t.title,goal?.full].filter(Boolean).join(' · ')},h('span',{className:'ahpc-floor-label'},t.id+' · '+(tasksFresh?r.kind:'Данные не свежие'),r.plan&&h(GoalMarker,{markers:goalMarkers,id:t.id,tasksFresh,displayProjection})),h('strong',null,t.title||t.id)))
 })));
}
export function Coordination({tasks, tasksLoading=false, openCard, readObservation, displayProjection=null,goalMarkers=null}) {
  const [observation, setObservation] = React.useState(null)
  const [now, setNow] = React.useState(Date.now)
  const {data:roleData,tick:roleTick,status:roleStatus}=useRoleData(false,displayProjection)

  React.useEffect(() => {
    const stop=pollVisible(readObservation,value=>{
      setObservation(previous=>value?.status==='ok'?value:{...previous,status:'unavailable'});setNow(Date.now())
    },()=>{setObservation(previous=>({...previous,status:'unavailable'}));setNow(Date.now())})
    const clockTick=setInterval(()=>{if(!document.hidden)setNow(Date.now())},1000)
    return()=>{stop();clearInterval(clockTick)}
  }, [readObservation])
  const graph = React.useMemo(() => buildCoordination(tasks, observation, now), [tasks, observation, now])
  const {working,owner,activePlans,ownerPlans,planInfo,groups,sourceFresh,tasksFresh}=React.useMemo(()=>buildMapModel(tasks,graph),[tasks,graph])
  const roleNow=Math.max(now,roleTick,Date.now()),motionReady=tasksFresh&&completeMotionSnapshot(tasks)
  const directWhales=directDeepSeekRows(working,graph,motionReady,observation),directWhaleIds=new Set(directWhales.filter(r=>!r.session).map(r=>r.task.id))
  const knownTasks=[...items(tasks?.tasks?.items),...items(tasks?.open_tasks?.items)]
  const {roles,observation:dotObservation,staleNotice,unconfirmedAt,lastDotTasks}=resolveDotObservation(roleData,roleNow,working,tasksFresh,tasksFresh,knownTasks)
  const dotEpochRegistry=React.useRef({ids:new Map(),next:0})
  const dotProjection=projectDotEpochs(dotEpochRegistry.current,roles.dot,dotObservation.proof)
  if(roles.dot&&dotProjection.streams!==undefined)roles.dot.streamEpochs=dotProjection.streams
  const coreRolesJson=JSON.stringify(roles.core)
  const dotJson=JSON.stringify(roles.dot)
  const rolePlansByTask=new Map(working.map(b=>[b.taskId,eligibleRolePlanIds(b,roles.byTask.get(b.taskId)||[],activePlans)]))
  const dotPlansByTask=new Map(working.map(b=>[b.taskId,eligibleRolePlanIds(b,(roles.dot?.links||[]).filter(x=>x.target?.id===b.taskId),activePlans)]))
  const liveDotPlans=new Set([...dotPlansByTask.values()].flat()),liveRolePlans=new Set([...rolePlansByTask.values()].flat())
  const workflowCards=partitionPlanCards(tasks).cards
  const reflowPlanIds=new Set(activePlans.filter(p=>planWorkflowState(p,workflowCards)==='running').map(p=>p.id))
  const floorPlans=activePlans.filter(p=>!reflowPlanIds.has(p.id))
  const floorTasks=working.filter(b=>workflowBucket(taskWorkflowState(b.task))==='waiting')
  const displayGroups=new Map(activePlans.filter(p=>reflowPlanIds.has(p.id)).map(p=>[p.id,{id:p.id,plan:p,children:[]}]))
  for(const b of working.filter(b=>workflowBucket(taskWorkflowState(b.task))!=='waiting')){
    const id=b.activePlanIds.find(pid=>reflowPlanIds.has(pid))||b.taskId
    if(!displayGroups.has(id))displayGroups.set(id,{id,children:[]})
    displayGroups.get(id).children.push(b)
  }
  const deferredRecords=[...new Map([...knownTasks.filter(t=>taskWorkflowState(t)==='deferred'),...items(tasks?.plans?.items),...items(tasks?.plans?.paused?.items),...items(tasks?.plans?.recent?.items)].filter(t=>taskWorkflowState(t)==='deferred'||planWorkflowState(t,workflowCards)==='deferred').map(t=>[t.id,t])).values()]
  const hasWaiting=floorPlans.length+floorTasks.length>0
  const deferredCorner=!hasWaiting&&deferredRecords.length>0
  const sceneRef=React.useRef(null),mapRef=React.useRef(null),ghostRef=React.useRef(null),size=useMapSize(sceneRef)
  const priority=b=>roles.dot?.links.some(x=>x.target?.id===b.taskId)||directWhaleIds.has(b.taskId)?3:b.agentRuns.length>0||roles.byTask.has(b.taskId)?2:0
  const allocation=adaptiveMapLayout([...displayGroups.values()],size.width,Math.max(1,size.height-(deferredCorner?27:0)),priority),sides=allocation.sides,sizes=allocation.used
  const [listOpen,setListOpen]=React.useState(null),listDialog=React.useRef(null),listOrigin=React.useRef(null),raised=React.useRef(null)
  // FLIP on the original button only. Keep the raised element in the same
  // coordinate space until its fold finishes, so the strip cannot clip it mid-return.
  const tileMotion=()=>!window.matchMedia('(prefers-reduced-motion: reduce)').matches&&!document.hidden
  const tileTransform=(from,to)=>`translate(${(from.left-to.left).toFixed(2)}px,${(from.top-to.top).toFixed(2)}px) scale(${(from.width/to.width).toFixed(4)},${(from.height/to.height).toFixed(4)})`
  const tileAnimate=(active,from,to,fold=false)=>{const node=active.node;if(!tileMotion()||!node.animate||!node.isConnected||!from.width||!from.height||!to.width||!to.height)return false;
    const start=tileTransform(from,to),finish=fold?tileTransform(active.slotRect(),to):'none';active.phase=fold?'fold':'grow';node.dataset.raiseMotion=active.phase;
    const motion=node.animate([{transform:start,transformOrigin:'0 0'},{transform:finish,transformOrigin:'0 0'}],{duration:fold?170:190,easing:fold?'cubic-bezier(.3,.05,.65,1)':'cubic-bezier(.16,.84,.28,1)',fill:'both'});active.motion=motion;
    motion.onfinish=()=>{if(raised.current!==active||active.motion!==motion)return;active.motion=null;motion.cancel();delete node.dataset.raiseMotion;if(fold)clearTile(active);else active.phase='raised'};
    return true
  }
  const clearTile=active=>{if(!active)return;if(raised.current===active)raised.current=null;active.motion?.cancel();active.motion=null;const {node,parent}=active;delete node.dataset.raised;delete node.dataset.raiseAnchor;delete node.dataset.raiseScene;delete node.dataset.raiseMotion;for(const key of ['--raise-left','--raise-top','--raise-bottom','--raise-width','--raise-local-left','--raise-local-top','--raise-local-bottom'])node.style.removeProperty(key);if(parent){delete parent.dataset.tileRaised;parent.style.removeProperty('--raise-parent-height');parent.style.removeProperty('--raise-button-height')}}
  const lowerTile=(immediate=false)=>{const active=raised.current;if(!active)return;if(immediate||!active.node.isConnected||!tileMotion()){clearTile(active);return}if(active.phase==='fold')return;
    const from=active.node.getBoundingClientRect();active.motion?.cancel();active.motion=null;const to=active.node.getBoundingClientRect();if(!tileAnimate(active,from,to,true))clearTile(active)
  }
  const raiseTile=(event)=>{if(displayProjection||listOpen||event.pointerType==='touch')return;const node=event.currentTarget;if(!node?.isConnected||node.disabled)return;const old=raised.current;if(old?.node===node){if(old.phase==='fold'){const from=node.getBoundingClientRect();old.motion?.cancel();old.motion=null;const to=node.getBoundingClientRect();if(!tileAnimate(old,from,to))old.phase='raised'}return}
    // Only compressed or clipped tiles need a raise. Normal cards remain exactly as they are.
    const scene=node.closest('.mapScene'),floor=node.closest('.floorStack'),title=node.querySelector('strong')||node.querySelector('span:not(.mapNote)');
    if(!floor&&scene?.dataset.layout==='normal'&&title&&title.scrollHeight<=title.clientHeight+1&&title.scrollWidth<=title.clientWidth+1)return;
    if(floor?.dataset.stackOverlap==='no'&&title&&title.scrollWidth<=title.clientWidth+1)return;
    lowerTile(true);const r=node.getBoundingClientRect(),parent=node.parentElement,pr=parent?.getBoundingClientRect();if(!r.width||!r.height||!pr)return;
    const sr=scene?.getBoundingClientRect(),minX=sr?sr.left+6:8,maxX=sr?sr.right-6:window.innerWidth-8,width=Math.min(maxX-minX,Math.max(r.width,Math.min(420,window.innerWidth*.88))),preferLeft=scene&&node.closest('.side0'),left=Math.max(minX,Math.min(maxX-width,preferLeft?r.right-width:r.left));
    const bottom=r.bottom>(sr?sr.top+sr.height*.66:window.innerHeight*.66);parent.dataset.tileRaised='yes';parent.style.setProperty('--raise-parent-height',pr.height+'px');parent.style.setProperty('--raise-button-height',r.height+'px');node.dataset.raised='yes';node.dataset.raiseAnchor=bottom?'bottom':'top';if(scene){node.dataset.raiseScene='yes';node.style.setProperty('--raise-local-left',(left-pr.left)+'px');node.style.setProperty('--raise-local-top',(r.top-pr.top)+'px');node.style.setProperty('--raise-local-bottom',(pr.bottom-r.bottom)+'px');}node.style.setProperty('--raise-width',width+'px');node.style.setProperty('--raise-left',left+'px');node.style.setProperty('--raise-top',Math.max(8,r.top)+'px');node.style.setProperty('--raise-bottom',Math.max(8,window.innerHeight-r.bottom)+'px');const active={node,parent,phase:'raised',motion:null,slotRect:()=>{const q=parent.getBoundingClientRect();return {left:q.left+r.left-pr.left,top:q.top+r.top-pr.top,width:r.width,height:r.height}}};raised.current=active;tileAnimate(active,r,node.getBoundingClientRect())
  }
  const releaseTile=e=>{const node=e.currentTarget;if(raised.current?.node!==node)return;if(e.type==='pointerleave'&&node===document.activeElement)return;if(e.type==='blur'&&node.matches(':hover'))return;lowerTile()}
  const detailEvents=card=>displayProjection?{}:{onPointerEnter:raiseTile,onPointerLeave:releaseTile,onFocus:raiseTile,onBlur:releaseTile,onClick:()=>{lowerTile(true);openCard(card)},onKeyDown:e=>{if(e.key==='Escape'){lowerTile();e.stopPropagation()}}}
  const openList=(event,area)=>{lowerTile(true);listOrigin.current=event.currentTarget;setListOpen(area)}
  const closeList=()=>{setListOpen(null);listOrigin.current?.focus?.({preventScroll:true})}
  React.useEffect(()=>{const d=listDialog.current;if(!d)return;if(listOpen&&!d.open)d.showModal();else if(!listOpen&&d.open)d.close()},[listOpen]);
  // Unmount/promotion removes the single raised element; never retain stale geometry or focus.
  React.useLayoutEffect(()=>{if(raised.current&&!raised.current.node.isConnected)lowerTile(true)});
  React.useEffect(()=>{const reset=()=>lowerTile(true);const media=window.matchMedia('(prefers-reduced-motion: reduce)');media.addEventListener('change',reset);window.addEventListener('resize',reset);document.addEventListener('visibilitychange',reset);return()=>{reset();media.removeEventListener('change',reset);window.removeEventListener('resize',reset);document.removeEventListener('visibilitychange',reset)}},[]);
  const floorNarrow=size.width<680
  const plan=(p,floor=false)=>{
    const info=planInfo.get(p.id)
    const goal=goalMarkerText(goalMarkers,p.id,tasksFresh,displayProjection)
    const dotPlan=liveDotPlans.has(p.id)
    const rolePlan=liveRolePlans.has(p.id)
    const livePlan=!floor&&!!(dotPlan||rolePlan)&&info?.state==='wait'
    return h('button',{key:p.id,className:'mapPlan','data-plan':p.id,'data-state':livePlan?'active':info?.state||'wait','data-workflow':!tasksFresh?'unknown':floor?'waiting':'running','data-dot-plan':!floor&&dotPlan?'yes':undefined,'data-role-plan':!floor&&rolePlan?'yes':undefined,'data-plan-overflow':working.some(b=>b.activePlanIds.includes(p.id)&&!allocation.visible.has(b.taskId))?'yes':undefined,disabled:!!displayProjection||!p.path,...detailEvents(p)},
      h('b',{className:'microCardLabel','aria-label':p.id+' · '+(!tasksFresh?'Снимок устарел':floor?WORKFLOW_NAMES.waiting:WORKFLOW_NAMES.running)+(goal?' · '+goal.full:'')},h('span',{className:'microId'},p.id),h('span',{className:'microStatus'},' · '+(!tasksFresh?'Снимок устарел':floor?WORKFLOW_NAMES.waiting:WORKFLOW_NAMES.running)),h(GoalMarker,{markers:goalMarkers,id:p.id,tasksFresh,displayProjection})),h('span',{className:'mapTitle'},p.title||'Открыть план'),h('span',{className:'mapNote'},livePlan?'Работа наблюдается'+(dotPlan?' · Dot':''):info?.label||'Ожидает следующего шага'))
  }
  function agentOrb(r){
    const label=agentLabel(r.event),whale=deepSeekWorker(r.event?.worker)||String(r.event?.confirmed_model||'').toLowerCase().startsWith('deepseek')
    return h('span',{className:'mapAgent','data-agent-state':r.status,key:r.key,style:{'--orb-tone':whale?'#75d8ff':agentTone(r.event)}},
      h('span',{className:'agentPlasma'+(whale?' whaleWorkerArt':''),'data-whale-stale':r.status==='stale'?'yes':undefined,'aria-hidden':true},whale?h(DeepSeekWhaleArt):[h('i',{key:1}),h('i',{key:2}),h('i',{key:3})]),
      h('span',{className:'agentCaption'},h('strong',null,label),h('span',null,r.status==='stale'?'Нет свежего сигнала · '+clock(r.event.observed_at):r.status==='checking'?'Проверяет':'Выполняет'),
        r.status!=='stale'&&r.event.requested_model&&!r.event.confirmed_model&&h('span',null,'Запрошена '+r.event.requested_model)))
  }
  function card(b,floor=false){
    const t=b.task,w=t.wait
    const directWhale=directWhales.find(r=>!r.session&&r.task.id===b.taskId)
    const activeRuns=floor?[]:[...b.agentRuns,...b.faded].filter(r=>!(directWhaleIds.has(b.taskId)&&isDirectWhale(r)))
    const linkedRoles=floor?[]:(roles.byTask.get(b.taskId)||[])
    const dotTask=!floor&&roles.dot?.links.some(x=>x.target?.id===b.taskId)
    const lastDot=lastDotTasks.get(b.taskId)
     const recentRole=activity.recent.find(r=>r.task_id===b.taskId)
    const state=mapTaskState(b,graph,Boolean(linkedRoles.length||dotTask))
     const cardRunning=tasksFresh&&t.status==='RUNNING'&&!eventWait(t)
    const notes=state==='snapshot'?'Снимок устарел':state==='wait'?'◷ В ожидании · '+[w.reason,w.trigger,w.until].filter(Boolean).join(' · ')
      :state==='queued'?'В очереди':state==='planning'?'Планируется':state==='blocked'?'Заблокирована':dotTask?(roles.dot?.links.some(x=>x.target?.id===b.taskId&&x.saved)?'Dot · статус работы сохранён':'Dot работает над задачей'):directWhale?(directWhale.stale?'DeepSeek · статус сохранён':'DeepSeek работает напрямую'):state==='unknown'?null:(activeRuns.length||linkedRoles.length)?null:lastDot?'Dot · последний статус: в работе · свежесть сигнала неизвестна':b.runs.length?BRANCH_LABEL[b.runs[0].status]||'Нет подтверждённой работы':cardRunning&&recentRole?clientName(recentRole.client)+(recentRole.phase==='done'?' · этап завершён':' · ошибка этапа'):cardRunning?'В работе · нет подтверждения исполнителя':'Запуск не наблюдается'
    return h('div',{key:b.taskId,className:'mapNode','data-id':b.taskId,'data-workflow':tasksFresh?workflowBucket(taskWorkflowState(t)):'unknown','data-card-running':cardRunning?'yes':undefined,'data-state':state,'data-dot-task':dotTask?'yes':undefined,'data-dot-last':!dotTask&&lastDot?'yes':undefined,'data-provider-active':b.agentRuns.length?'yes':undefined,'data-dot-plans':(dotPlansByTask.get(b.taskId)||[]).join(','),'data-role-task':linkedRoles.length?'yes':undefined,'data-role-plans':(rolePlansByTask.get(b.taskId)||[]).join(','),'data-depth':cardRunning?'near':['wait','queued','planning','blocked'].includes(state)?'far':'neutral','data-plans':b.activePlanIds.join(',')},
      h('button',{className:'ahpc-branch',disabled:!!displayProjection||!t.path,'data-status':state,...detailEvents(t)},
        h('span',{className:'ahpc-branch-id microCardLabel'},h('span',{className:'microId'},t.id),h('span',{className:'microStatus'},' · '+(tasksFresh?workflowLabel(taskWorkflowState(t)):'Данные не свежие')+((allocation.compact&&!allocation.micro&&tasksFresh&&dotTask)?(roles.dot?.links.some(x=>x.target?.id===b.taskId&&x.saved)?' · Dot (сохранён)':' · Dot'):allocation.compact&&!allocation.micro&&tasksFresh&&directWhale?(directWhale.stale?' · DeepSeek (сохранён)':' · DeepSeek'):''))),h('strong',null,t.title||t.id),notes&&h('span',{className:'mapNote'},notes),allocation.micro&&(linkedRoles.length||activeRuns.length)>0&&h('span',{className:'microExecutor mapNote'},[...linkedRoles.map(r=>r.label+(r.client?' · '+clientName(r.client):'')+(r.savedStatus?' · статус сохранён':' · работает')),...activeRuns.map(r=>agentLabel(r.event)+(r.status==='stale'?' · нет свежего сигнала':' · выполняет'))].join('; ')),b.activePlanIds.length>0&&h('span',{className:'mapPlanRef'},'План: '+b.activePlanIds.join(', '))),
      (activeRuns.length>0||linkedRoles.length>0)&&h('div',{className:'mapAgents'+(linkedRoles.length?' withRoles':''),'aria-label':linkedRoles.length?'Исполнители и роли':'Исполнители'},
        h(TaskRoleNodes,{rows:linkedRoles.slice(0,allocation.compact?1:3),openCard,display:!!displayProjection}),activeRuns.slice(0,allocation.compact?Math.max(0,1-linkedRoles.length):Math.max(0,3-linkedRoles.length)).map(agentOrb),(linkedRoles.length+activeRuns.length>(allocation.compact?1:3))&&h('span',{className:'mapAgentExtra'},'+'+(linkedRoles.length+activeRuns.length-(allocation.compact?1:3)))))
  }
  const side=i=>h('div',{key:i,className:'mapSide side'+i},sides[i].map(g=>h('div',{key:g.id,className:'mapGroup'+(!g.plan?' direct':g.children.length?'':' planOnly')},
    g.plan&&h('div',{className:'mapHub'},plan(g.plan)),
    g.children.length>0&&h('div',{className:'mapKids'},g.children.map(b=>card(b))))))
  const floorListId=React.useId()
  const logical=new Map([...working.map(b=>[b.taskId,{zone:workflowBucket(taskWorkflowState(b.task))==='waiting'?'floor':'map',state:eventWait(b.task)?'event-wait':b.task.status}]),
    ...owner.map(b=>[b.taskId,{zone:'owner',state:b.task.status}]),
    ...activePlans.map(p=>[p.id,{zone:reflowPlanIds.has(p.id)?'map':'floor',state:p.effective||p.status}]),
    ...ownerPlans.map(p=>[p.id,{zone:'owner',state:p.status}])])
  const known=new Map([...items(tasks?.tasks?.items),...items(tasks?.open_tasks?.items),...items(tasks?.plans?.recent?.items)].filter(t=>TASK_ID.test(t?.id)||PLAN_ID.test(t?.id)).map(t=>[t.id,t.status]))
  useNodeLifecycle(mapRef,ghostRef,logical,known,tasksFresh&&completeMotionSnapshot(tasks),tasks?.generated_at,[allocation.capacity,allocation.compact,allocation.narrow,allocation.stacked,allocation.micro,floorNarrow].join(':'))
  const ownerPlanRows=ownerPlans.map(p=>({card:p,kind:'План',key:p.id,plan:true}))
  const ownerTaskRows=owner.map(b=>({card:b.task,kind:b.task.status==='REVIEW'?'Приёмка':'Согласование',key:b.taskId,plan:false}))
  const ownerRows=[...ownerPlanRows.slice(0,1),...ownerTaskRows.slice(0,1),...ownerPlanRows.slice(1),...ownerTaskRows.slice(1)]
  const deferredButton=()=>deferredRecords.length?h('button',{type:'button',className:'mapDeferredInline','data-deferred-count':deferredRecords.length,'aria-haspopup':'dialog','aria-expanded':listOpen==='deferred',onClick:e=>openList(e,'deferred')},(tasksFresh?WORKFLOW_NAMES.deferred:'Последние: отложенные')+' · '+deferredRecords.length):null
  const part=partitionPlanCards(tasks)
  const ownerBar=ownerRows.length||part.ownerTotal?h('section',{className:'mapOwner mapFloor','data-snapshot-known':tasksFresh?'yes':'no','aria-label':'Ждут меня','data-expanded':'no'},
    h('h3',null,(tasksFresh?'Ждут меня · ':'Последние: ждут меня · ')+(part.ownerTotal+owner.length),h('small',null,'Планы '+part.ownerTotal+' · задачи '+owner.length)),
    h(FloorStack,{rows:ownerRows,zone:'owner',tasksFresh,displayProjection,detailEvents,openCard,goalMarkers}),part.ownerTotal>ownerPlans.length&&h('span',{className:'floorSnapshot'},'По доступному снимку')):null
  const activity=kernelActivity({roles,working,tasksFresh,sourceFresh:sourceFresh&&!observation?.truncated,roleData,roleStatus,now:roleNow,unconfirmedAt})
  const any=displayGroups.size>0
  // Show at most one plan and one task, then explicitly reveal the rest. Compact height is independent of queue length.
  const waitingPlanRows=floorPlans.map(p=>({card:p,key:p.id,kind:'План',detail:planInfo.get(p.id)?.label||WORKFLOW_NAMES.waiting,plan:true}))
  const waitingTaskRows=floorTasks.map(b=>({card:b.task,key:b.taskId,kind:eventWait(b.task)?'Событие':WORKFLOW_LABEL[b.task.status]||'Ожидание',detail:eventWait(b.task)?[b.task.wait.reason,b.task.wait.until&&'до '+b.task.wait.until].filter(Boolean).join(' · '):[b.task.status_note,b.task.block_reason,b.task.reason].filter(Boolean).join(' · '),plan:false}))
  const waitingRows=[...waitingPlanRows.slice(0,1),...waitingTaskRows.slice(0,1),...waitingPlanRows.slice(1),...waitingTaskRows.slice(1)]
  const floor=waitingRows.length?h('section',{className:'mapFloor','data-snapshot-known':tasksFresh?'yes':'no','aria-label':WORKFLOW_NAMES.waiting,'data-expanded':'no'},
    h('h3',null,(tasksFresh?WORKFLOW_NAMES.waiting:'Последние: в ожидании')+' · '+waitingRows.length,h('small',null,'Планы '+floorPlans.length+' · задачи '+floorTasks.length)),
    h(FloorStack,{rows:waitingRows,zone:'waiting',tasksFresh,displayProjection,detailEvents,openCard,goalMarkers}),deferredButton(),!motionReady&&h('span',{className:'floorSnapshot'},'По доступному снимку')):null
  const detailState=r=>!tasksFresh?'Данные устарели':workflowCardLabel(r.plan?planWorkflowState(r.card,workflowCards):taskWorkflowState(r.card),r.plan?'plan':'task');
  const detailExecutors=r=>{if(!r.branch)return [];const b=r.branch;return [...new Set([...(roles.dot?.links.some(x=>x.target?.id===b.taskId)?['Dot'+(roles.dot.links.some(x=>x.target?.id===b.taskId&&x.saved)?' · статус сохранён':' · работает')]:[]),...(directWhales.some(x=>!x.session&&x.task.id===b.taskId)?['DeepSeek'+(directWhales.find(x=>!x.session&&x.task.id===b.taskId)?.stale?' · статус сохранён':' · работает напрямую')]:[]),...(roles.byTask.get(b.taskId)||[]).map(x=>x.label+(x.client?' / '+clientName(x.client):'')+(x.savedStatus?' · статус сохранён':' · работает')),...b.agentRuns.map(x=>agentLabel(x.event)+' · выполняет'),...b.faded.map(x=>agentLabel(x.event)+' · нет свежего сигнала')])];}
  const detailFields=r=>{const t=r.card,refs=r.branch?.activePlanIds||[];return [h('span',{key:'status',className:'detailStatus'},detailState(r)),...(!displayProjection?[h('strong',{key:'title'},t.title||t.id),r.plan&&goalMarkerText(goalMarkers,t.id,tasksFresh,displayProjection)?h('span',{key:'goal'},goalMarkerText(goalMarkers,t.id,tasksFresh,displayProjection).full):null,refs.length?h('span',{key:'plans'},'Планы: '+refs.join(', ')):null,r.plan&&t.tasks?.length?h('span',{key:'tasks'},'Задачи: '+t.tasks.join(', ')):null,t.wait?.reason?h('span',{key:'wait'},'Ожидание: '+[t.wait.reason,t.wait.until].filter(Boolean).join(' · ')):null,t.status_note?h('span',{key:'note'},t.status_note):null,h('span',{key:'exec'},(detailExecutors(r).length?'Исполнители: '+detailExecutors(r).join('; '):r.branch?'Исполнитель не подтверждён':'')),(r.branch?.faded?.length||!tasksFresh)?h('span',{key:'fresh'},'Свежесть сигнала не подтверждена'):null]:[])];}
  const listRecords=listOpen==='deferred'?deferredRecords.map(card=>({card,plan:PLAN_ID.test(card.id)})):listOpen==='active'?allocation.hidden:[]
  const deferredGroups=()=>{const plans=listRecords.filter(r=>r.plan).sort((a,b)=>a.card.id.localeCompare(b.card.id)),tasks=listRecords.filter(r=>!r.plan).sort((a,b)=>a.card.id.localeCompare(b.card.id)),used=new Set();return {plans:plans.map(r=>({...r,children:tasks.filter(t=>!used.has(t.card.id)&&r.card.tasks?.includes(t.card.id)).map(t=>{used.add(t.card.id);return t})})),free:tasks.filter(t=>!used.has(t.card.id))}}
  const listRow=(r,child=false)=>h('button',{key:r.card.id,type:'button',className:child?'deferredChild':undefined,disabled:!!displayProjection||!r.card.path,onClick:()=>{closeList();openCard(r.card)}},h('b',null,r.card.id),h('div',{className:'mapListRowDetail'},detailFields(r)),!displayProjection&&h('span',{className:'mapListAction'},'Открыть'))
  const deferredTree=()=>{const groups=deferredGroups();return [...groups.plans.map(r=>h('section',{key:r.card.id,className:'deferredGroup','aria-label':'План '+r.card.id},listRow(r),r.children.length>0&&h('div',{className:'deferredChildren'},r.children.map(x=>listRow(x,true))))),groups.free.length>0?h('section',{key:'free',className:'deferredGroup','aria-label':'Отдельные задачи'},h('div',{className:'deferredGroupHead'},'Отдельные задачи · '+groups.free.length),groups.free.map(r=>listRow(r))):null]}

  const listTitle=listOpen==='owner'?WORKFLOW_NAMES.owner:listOpen==='waiting'?WORKFLOW_NAMES.waiting:listOpen==='deferred'?WORKFLOW_NAMES.deferred:'Ещё активные карточки';
  const list=h('dialog',{ref:listDialog,className:'mapListDialog','aria-labelledby':floorListId+'-dialog',onCancel:closeList,onClose:closeList},h('header',null,h('b',{id:floorListId+'-dialog'},listTitle+' · '+listRecords.length),h('button',{type:'button','aria-label':'Закрыть список',onClick:closeList},'×')),h('div',{className:'mapListBody'+(listOpen==='deferred'?' deferredTree':'')},listOpen==='deferred'?deferredTree():listRecords.map(r=>listRow(r))))
  const idle=motionReady&&!any&&!ownerBar&&!roles.dot&&!roles.core.length&&!unconfirmedAt
  return h('div',{className:'ahpc mapped',ref:mapRef},h('style',null,CSS+MAPCSS),
    h('div',{className:'mapViewport'},ownerBar,
    h('div',{ref:sceneRef,className:'ahpc-scene mapScene'+(!sizes[1]?' mono':'')+(any?'':' empty'),style:{'--micro-cols':allocation.microCols||2,'--micro-rows':allocation.microRows||1,'--micro-height':(allocation.microHeight||20)+'px','--scene-height':size.height+'px','--core-narrow':Math.max(120,Math.min(220,(size.height-Math.max(...allocation.used)*63-92)*1.22))+'px'},'data-deferred-corner':deferredCorner?'yes':'no','data-layout':allocation.micro?'micro':allocation.narrow?'narrow':allocation.compact?'compact':'normal','data-narrow':allocation.narrow?'yes':'no','data-micro-pan':allocation.microPan?'yes':'no','data-micro-headers':allocation.microHeaders?'yes':'no','data-stacked':allocation.stacked?'yes':'no','data-capacity':allocation.capacity,'data-hidden-count':allocation.hidden.length,'data-waiting-ids':waitingRows.map(r=>r.key).join(','),'data-idle':idle?'yes':undefined,'data-motion-ready':motionReady?'yes':'no','data-dot-observation':dotObservation.state,'data-dot-proof':dotProjection.proof,'data-source-warning':!tasksLoading&&(activity.unavailable||activity.stale||directWhales.some(r=>r.stale))?(activity.unavailable?'unavailable':'stale'):undefined},side(0),h(Core,{large:idle,roleNodesJson:coreRolesJson,dotJson,dotState:dotObservation.state,dotEpoch:dotObservation.epoch,dotProofJson:JSON.stringify(dotObservation.proof||null),dotUnconfirmedAt:unconfirmedAt,dotUnconfirmedTasks:lastDotTasks.size,deepSeekJson:JSON.stringify(directWhales),openCard,display:!!displayProjection,energized:directWhales.length>0||working.some(b=>b.agentRuns.length||roles.byTask.has(b.taskId)||roles.dot?.links.some(x=>x.target?.id===b.taskId))}),side(1),deferredCorner&&h('div',{className:'mapDeferredCorner'},deferredButton())),floor),list,
    h('div',{className:'mapTransitionLayer',ref:ghostRef,'aria-hidden':'true'}))
}

const MAPCSS = `
 .mapSourceWarning{align-self:center;max-width:100%;font-size:11px;color:#cbd5e1;padding:3px 9px;border:1px solid #8798ad55;border-radius:7px;background:#162336;flex:none;text-align:center}
 @keyframes card-work-breathe{0%,100%{opacity:.25}50%{opacity:.76}}
 .threads [data-card-flow=yes]:not([data-leave=yes]) .beamMain{animation:card-work-breathe 4.6s ease-in-out infinite}
 @keyframes last-dot-breathe{0%,100%{opacity:.72}50%{opacity:1}}
 .dotUnconfirmed[data-last-dot-status=running] .dotUnconfirmedArt{animation:last-dot-breathe 4.6s ease-in-out infinite;filter:drop-shadow(0 0 13px #77f3e6)}
 .map-motion-paused [data-card-flow=yes] .beamMain,.map-motion-paused .dotUnconfirmedArt{animation-play-state:paused}
 @media(prefers-reduced-motion:reduce){.threads [data-card-flow=yes] .beamMain,.dotUnconfirmed[data-last-dot-status=running] .dotUnconfirmedArt{animation:none}}
  .ahpc.mapped{display:flex;flex-direction:column;flex:1 1 0;height:100%;min-height:0;min-width:0;overflow:hidden;position:relative;padding:clamp(9px,1.4vw,20px)}
 .coreNotices{display:flex;flex-wrap:wrap;gap:4px 14px;color:#bfcad9;font-size:12px}
 .coreNotices:not(:empty){padding-top:6px}
 .kernelActivity{flex:0 0 100%;min-width:0;display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:19px;font-size:12px;line-height:1.4;color:#bfcad9}
 .kernelActivityState,.kernelActivityRecent{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 .kernelActivityState[data-active=yes]{color:#9cebcf;font-weight:600}
 .kernelActivityRecent{color:#b7c9de;text-align:right;font-size:11px;flex:0 1 auto}
 @media(max-width:600px){.kernelActivity{gap:5px;flex-wrap:wrap;justify-content:flex-start}.kernelActivityRecent{text-align:left;flex:0 0 100%}}
 .mapViewport{display:flex;flex-direction:column;flex:1 1 0;min-height:0;min-width:0;overflow:auto;scrollbar-gutter:stable;border:1px solid #21415a;border-radius:14px;background:#0b1526;padding:0;overscroll-behavior:contain}
 .mapped .mapViewport>.mapOwner{flex:0 0 auto}
 .mapped .mapViewport>.mapScene{flex:1 0 auto;min-height:0;border:0;border-radius:0;overflow:hidden;align-content:center}
 .mapped .mapScene{display:grid!important;grid-template-columns:minmax(0,1fr) 25% minmax(0,1fr)!important;grid-template-rows:auto!important;align-items:center;gap:3%;padding:20px 16px;min-height:300px}
.mapped .mapScene.mono{grid-template-columns:minmax(0,1fr) 25% minmax(0,1fr)!important;gap:3%}
.mapped .mono .side1,.mapped .empty .mapSide{display:none}
.mapped .mapScene.empty{display:flex!important;justify-content:center;min-height:215px}
.mapped .empty .ahpc-core{max-width:270px}
.mapped .mapScene.empty:has(.ahpc-core-large){padding-inline:12px}
.mapped .mapScene.empty .ahpc-core-large{width:min(100%,540px,68vh);max-width:none}
.mapped .mapScene .ahpc-core{grid-column:2;grid-row:auto;min-width:0}
.mapSide,.mapGroup,.mapHub,.mapKids,.mapGrid{min-width:0;display:grid;gap:12px}
.mapGroup{align-items:center;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);column-gap:10%;--strand:#71e4ff}
.side1 .mapGroup{grid-template-columns:minmax(0,1fr) minmax(0,1.55fr);--strand:#b0b4ff}
.side0 .mapHub{grid-column:2;grid-row:1}
.side0 .mapKids{grid-column:1;grid-row:1}
.mapScene .mapGroup.direct{grid-template-columns:minmax(0,1fr);width:78%}
.side1 .direct{justify-self:end}
.mapNode,.mapHub{min-width:0;position:relative}
.mapped .mapNode .ahpc-branch,.mapped .mapPlan{display:grid;gap:5px;width:100%;padding:12px 15px;min-width:0;border-radius:16px;text-align:left;overflow-wrap:anywhere;white-space:normal}
.mapped .mapPlan{background:linear-gradient(125deg,#16394c,#121c32);color:#f2f8ff;border:1px solid var(--strand,#78bddd);font:500 13px/1.4 system-ui;cursor:pointer;box-shadow:0 0 15px #58bff017}
.mapPlan b{color:var(--strand,#a6edff)}
.mapNote,.mapped .mapRun{font:12px/1.4 system-ui;color:#bed4e6}
.mapped .mapRun{display:block;text-align:left;background:#132942;border:1px solid #365572;border-radius:10px;padding:5px 9px;width:100%;overflow-wrap:anywhere;margin-top:3px}
.mapped .mapRun:hover,.mapped .mapPlan:hover{border-color:white;color:white}
.mapped .mapNode[data-state=wait] .ahpc-branch{background:#242341;border-color:#9684db;--tone:#cfbfff}
.mapped .mapNode[data-state=wait] .mapNote{color:#e2d9ff}
.mapped .mapNode[data-depth=near] .mapNote{color:#8fffd8}

.mapTech h3{font-size:16px;margin:0 0 10px}
.mapGrid{grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr))}
.mapped .mapOwner .ahpc-branch{background:#382e1a;border-color:#d8aa4b;--tone:#ffdf83}
.mapped .mapGrid .mapPlan{display:block;padding:6px 10px;margin-top:4px;background:transparent;border:0}
.mapGrid .mapPlan b{margin-right:6px}
.mapped .ahpc-detail{margin-top:10px}
.mapped .mapScene>.threads{z-index:0}.mapped .mapScene>.mapSide{position:relative;z-index:2}.mapped .mapScene>.ahpc-core{z-index:1}
/* A restrained depth cue, never blur text. Individual scale composes with FLIP transform. */
.mapped .mapScene .mapNode,.mapped .mapScene .mapPlan{scale:1;transition:scale 680ms cubic-bezier(.2,.7,.2,1)}
.mapped .mapScene .mapNode[data-depth=near],.mapped .mapScene .mapPlan:is([data-state=active],[data-dot-plan=yes],[data-role-plan=yes]){scale:1.045;z-index:3}
.mapped .mapScene .mapNode[data-depth=far],.mapped .mapScene .mapPlan:is([data-state=wait],[data-state=event-wait]):not([data-dot-plan=yes],[data-role-plan=yes]){scale:.865;z-index:1}
.mapped .mapScene .mapNode[data-depth=near] .ahpc-branch,.mapped .mapScene .mapPlan:is([data-state=active],[data-dot-plan=yes],[data-role-plan=yes]){box-shadow:0 16px 32px #010914d0,0 0 27px #5edfff38,inset 0 1px 0 #baf4ff40}
.mapped .mapScene .mapNode[data-depth=far] .ahpc-branch,.mapped .mapScene .mapPlan:is([data-state=wait],[data-state=event-wait]):not([data-dot-plan=yes],[data-role-plan=yes]){box-shadow:0 3px 9px #01091455,inset 0 1px 0 #abb8fd10}
 .mapped .mapScene :is(.mapNode[data-depth=far],.mapPlan:is([data-state=wait],[data-state=event-wait])):is(:hover,:focus-within,:focus-visible){scale:1.045;z-index:8;box-shadow:0 14px 32px #010914bd}
 @media(max-width:1050px),(hover:none){.mapped .mapScene .mapNode,.mapped .mapScene .mapPlan{scale:1!important}}
 .mapped .mapScene .mapNode[data-depth=near] .ahpc-branch::after{content:"";pointer-events:none;position:absolute;top:20%;height:60%;width:7px;right:-2px;background:radial-gradient(ellipse,#a5feffb0,transparent 72%);animation:target-energy 2.4s ease-in-out infinite}
.mapped .mapScene .side1 .mapNode[data-depth=near] .ahpc-branch::after{right:auto;left:-2px}
@keyframes target-energy{0%,72%,100%{opacity:.20}44%{opacity:.84}}
.map-motion-paused .mapNode[data-depth=near] .ahpc-branch::after{animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){.mapNode[data-depth=near] .ahpc-branch::after{animation:none!important}}
.mapped .mapScene[data-motion-ready=no] .mapNode,.mapped .mapScene[data-motion-ready=no] .mapPlan{transition:none!important}
.mapped .mapScene[data-motion-ready=no] .mapNode[data-depth=near] .ahpc-branch::after,.mapped .mapScene[data-motion-ready=no]:not([data-dot-observation=active]) .ahpc-core-energized::before{animation:none!important}
 .dotStaleNotice{color:#bfcad9;font-weight:400;overflow-wrap:anywhere}
@media(prefers-reduced-motion:reduce){.mapped .mapScene .mapNode,.mapped .mapScene .mapPlan{transition:none!important}}
.mapped .mapTech{padding:15px}
.mapped .mapScene .mapNode[data-state=snapshot]{opacity:.8}
.mapGroup.planOnly{grid-template-columns:minmax(0,1fr);width:78%;justify-self:end}
.side1 .mapGroup.planOnly{justify-self:start}
.mapGroup.planOnly .mapHub{grid-column:1;grid-row:1}
.mapped .mapPlan[data-state=event-wait]{border-color:#9877db;background:linear-gradient(125deg,#342b50,#171e32)}
.mapped .mapPlan[data-state=wait]{border-color:#736d9e;background:linear-gradient(125deg,#222940,#151e30)}
.mapped .mapPlan .mapNote{font-size:11px;font-weight:400;color:#b3bdd0}
.mapped .mapOwner h3 small{display:block;font:400 11px/1.45 system-ui;color:#bdb6a5;margin-left:14px}
.mapAgents{display:flex;gap:7px;flex-wrap:wrap;padding:4px 0 0 13px;min-width:0;position:relative}
.mapAgent{display:flex;align-items:center;gap:7px;position:relative;border:1px solid color-mix(in srgb,var(--orb-tone) 25%,#28405c);background:#0e1b2b;border-radius:20px;padding:4px 8px 4px 4px;max-width:100%}
.mapAgents:before{content:"";position:absolute;left:15px;top:0;width:1px;height:5px;background:#7fb4d0}
.mapAgents.withRoles{padding-top:13px}
.mapAgents.withRoles:before{display:none}
.mapTaskRoles,.mapCoreRoles{display:flex;position:relative;flex-wrap:wrap;gap:7px;min-width:0;max-width:100%}
.mapTaskRoles{flex-basis:100%;align-items:center}
.mapTaskRoles::before,.mapCoreRoles::before{content:"";position:absolute;left:18px;top:-13px;width:1px;height:13px;background:#7cf1c9;pointer-events:none}
.mapRoleDock{display:inline-flex;min-width:0;max-width:100%}
.mapRoleOrb{font:inherit;color:inherit;text-align:left;max-width:100%;pointer-events:auto}
.mapRoleOrb:focus-visible{outline:2px solid #7cf1c9;outline-offset:2px}
.mapCoreRoles{margin-top:13px;justify-content:center;justify-self:center;pointer-events:none;width:100%}
.mapCoreRoles::before{left:50%}
.mapCoreRoles .mapRoleOrb{pointer-events:none}
 .mapped .ahpc-core{grid-template-rows:auto auto auto auto;row-gap:0;isolation:isolate}
 .coreDotSlot{grid-row:1;grid-column:1;position:relative;justify-self:stretch;display:grid;justify-items:center;align-items:start;height:0;min-width:0;pointer-events:none;z-index:3;transition:height 320ms ease}
 .coreDotSlot[data-live=yes]{height:auto;min-height:178px;padding-bottom:9px}.coreDotSlot.dotReturning{height:178px}
 .coreDotSlot[data-live=yes]{transition:none}
 .coreDotSlot[data-unconfirmed=yes]{height:auto;min-height:178px;padding-bottom:9px;pointer-events:auto}
 .dotUnconfirmed{display:grid;justify-items:center;align-items:center;color:#ccece9;font-size:11px;line-height:1.3;gap:1px;pointer-events:auto;text-align:center}
 .dotUnconfirmed strong{grid-row:1;font-size:14px;font-weight:650;letter-spacing:.10em;color:#e8fff8;text-shadow:0 0 9px #83fff18f}.dotUnconfirmed>span:nth-child(3){grid-row:2}.dotUnconfirmed>span:nth-child(4){grid-row:3}.dotUnconfirmedArt{grid-row:4;display:block;width:clamp(90px,10vw,132px);height:clamp(90px,10vw,132px);opacity:1;filter:drop-shadow(0 0 6px #77f3e675)}.dotUnconfirmedArt svg.dotNeuralArt{display:block;width:100%;height:100%}.dotUnconfirmedArt svg *{animation:none!important}.dotUnconfirmedArt .dotFilamentPulse{opacity:0!important}.coreDotSlot[data-unconfirmed=yes] .dotReturnGhost{display:none!important}
 .mapScene[data-dot-observation=unknown] .coreDotSlot{transition:none}
 .coreDotSlot>.coreDotDock{position:relative;z-index:3;pointer-events:auto;max-width:100%}
 .coreDotDock .coreDotOrb{display:grid;justify-items:center;gap:4px;padding:1px 9px 3px;min-width:0;max-width:100%;background:none;border:0;box-shadow:none;text-align:center;pointer-events:auto}
 .coreDotDock .coreDotOrb:hover{background:none;box-shadow:none}
 .coreDotDock .dotLivingSphere{--dot-size:clamp(90px,10vw,132px);position:relative;isolation:isolate;display:block;width:var(--dot-size);height:var(--dot-size);flex:none;overflow:visible;border:0;border-radius:0;background:none;box-shadow:none;animation:none}
 .coreDotDock svg.dotNeuralArt{width:100%;height:100%;overflow:visible;display:block;filter:drop-shadow(0 0 6px #77f3e675)}

 .mapped .ahpc-core-whale{grid-template-columns:repeat(2,minmax(0,1fr))}
 .mapped .ahpc-core-whale>.coreDotSlot{grid-column:1;min-width:0}
 .mapped .ahpc-core.ahpc-core-whale>:is(svg,canvas,.ahpc-core-label,.mapCoreRoles){grid-column:1/-1}
 .mapped .ahpc-core-whale::before{grid-column:1/-1}
 .coreWhaleDock{grid-row:1;grid-column:1/-1;position:relative;justify-self:center;align-self:start;text-align:center;z-index:3;padding-bottom:4px;min-width:0;max-width:100%;pointer-events:auto;animation:whale-entry .7s cubic-bezier(.18,.72,.24,1) both}
 .whale-with-dot .coreWhaleDock{grid-column:2}
 .coreWhaleDock .coreWhaleOrb{display:grid;justify-items:center;gap:3px;padding:0 5px;background:none;border:0;box-shadow:none;min-width:0;max-width:100%;text-align:center;pointer-events:auto;color:#dcf6ff}
 .coreWhaleDock .agentCaption{display:grid;justify-items:center;gap:2px;max-width:100%;font-size:11px;line-height:1.2;color:#bde7ff}
 .coreWhaleDock .agentCaption strong{font-size:15px;letter-spacing:.08em;color:#d9f5ff;text-shadow:0 0 10px #60b4ff88}
  .coreWhaleDock .whaleActivity{font-weight:650;color:#e5f7ff;max-width:150px;white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  .coreWhaleDock .whaleFreshness{font-size:10px;color:#8fb9cf;white-space:nowrap}
 .whaleLivingSphere{display:block;width:clamp(104px,11vw,150px);aspect-ratio:4/3;overflow:visible}
 .whale-with-dot .whaleLivingSphere{width:clamp(85px,9vw,122px)}
 .whale-with-dot .coreDotDock .dotLivingSphere{--dot-size:clamp(85px,8.8vw,110px)}
 .whale-with-dot .coreDotOrb .agentCaption .dotFlowerActivity{max-width:130px}
 .deepSeekWhaleArt,.ahpc-core:has(canvas) .coreWhaleDock svg.deepSeekWhaleArt{display:block;width:100%;height:100%;overflow:visible;filter:drop-shadow(0 0 7px #5995ff77)}
 .whaleBody{transform-origin:70px 66px;animation:whale-swim 4.8s ease-in-out infinite}
 .whaleTail{transform-origin:120px 65px;animation:whale-tail 2.8s ease-in-out infinite}
 .whaleFlipper{transform-origin:80px 79px;animation:whale-flipper 3.6s ease-in-out infinite}
 .whaleEye{transform-box:fill-box;transform-origin:center;animation:whale-blink 7s ease-in-out infinite}
 .whaleSpray,.whaleBubbles{transform-origin:62px 25px;animation:whale-spray 4.8s ease-in-out infinite}
 .whaleHalo{animation:whale-halo 4.8s ease-in-out infinite}
 .whaleWorkerArt.agentPlasma{width:40px;height:32px;border:0;background:none;box-shadow:none;animation:none;overflow:visible}
 .whaleWorkerArt[data-whale-stale=yes] svg *{animation:none!important}
 .map-motion-paused .deepSeekWhaleArt *{animation-play-state:paused!important}
 .coreWhaleOrb:focus-visible{outline:2px solid #75d8ff;outline-offset:3px;border-radius:12px}
 @keyframes whale-swim{0%,100%{transform:translateY(2px) rotate(-2deg)}50%{transform:translateY(-3px) rotate(2deg)}}
 @keyframes whale-tail{0%,100%{transform:rotate(-5deg)}50%{transform:rotate(8deg)}}
 @keyframes whale-flipper{0%,100%{transform:rotate(-4deg)}50%{transform:rotate(8deg)}}
 @keyframes whale-blink{0%,34%,39%,100%{transform:scaleY(1)}36%{transform:scaleY(.10)}}
 @keyframes whale-spray{0%,100%{opacity:.45;transform:translateY(2px) scale(.86)}45%,65%{opacity:.9;transform:translateY(-2px) scale(1.04)}}
 @keyframes whale-halo{0%,100%{opacity:.6}50%{opacity:1}}
 @keyframes whale-entry{from{opacity:0;transform:translateY(9px) scale(.86)}to{opacity:1;transform:none}}
 @media(max-width:680px){.whaleLivingSphere,.whale-with-dot .whaleLivingSphere{width:90px}.coreWhaleDock .agentCaption strong{font-size:13px}.whale-with-dot .coreDotDock .dotLivingSphere{--dot-size:85px}.coreWhaleDock .whaleActivity{max-width:115px}}
 @media(prefers-reduced-motion:reduce){.coreWhaleDock,.deepSeekWhaleArt *{animation:none!important;transition:none!important}}
 .dotFlowerArt{overflow:visible}
 .dotFlowerHalo{transform-origin:60px 60px;animation:dot-flower-halo 4.6s ease-in-out infinite}
 .dotFlowerBody{transform-origin:60px 64px;animation:dot-flower-float 4.8s ease-in-out infinite}
 .dotFlowerEyes{transform-box:fill-box;transform-origin:center;animation:dot-flower-blink 7.1s ease-in-out infinite}
 .dotFlowerSparkles{transform-origin:60px 60px;animation:dot-flower-sparkle 4.2s ease-in-out infinite}
 .coreDotOrb:hover .dotFlowerBody{filter:brightness(1.10)}
 .coreDotDock[data-dot-source-lost=yes] .dotFlowerSparkles{animation:none;opacity:.30}
 @keyframes dot-flower-halo{0%,100%{transform:scale(.94);opacity:.62}48%{transform:scale(1.08);opacity:1}}
 @keyframes dot-flower-float{0%,100%{transform:translateY(2px) rotate(-2deg) scale(1)}27%{transform:translateY(-3px) rotate(2deg) scale(1.025,.99)}54%{transform:translateY(1px) rotate(-1deg) scale(.985,1.02)}72%{transform:translateY(-5px) rotate(2deg) scale(1.02)}}
 @keyframes dot-flower-blink{0%,35%,39%,74%,78%,100%{transform:scaleY(1)}37%,76%{transform:scaleY(.12)}}
 @keyframes dot-flower-sparkle{0%,100%{opacity:.30;transform:scale(.93)}45%,63%{opacity:.95;transform:scale(1.05)}}
 .coreDotOrb .agentCaption{grid-row:1;display:grid;gap:1px;max-width:100%;text-align:center}.coreDotDock .dotLivingSphere{grid-row:2}
 .coreDotOrb .agentCaption strong{color:#e4fff8;letter-spacing:.15em;font-size:15px;line-height:1.1;text-shadow:0 0 12px #80f5d888}
 .coreDotOrb .agentCaption span{color:#bde7e3;font-size:11px;line-height:1.15;white-space:normal;overflow-wrap:anywhere}
 .coreDotOrb .agentCaption .dotFlowerActivity{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;max-width:min(220px,30vw);color:#e7fcf2;font-size:12px;font-weight:600;line-height:1.22;margin:2px auto 1px}
 @media(max-width:680px){.coreDotOrb .agentCaption .dotFlowerActivity{max-width:min(220px,55vw);font-size:11px}}
 .map-motion-paused .dotNeuralArt *{animation-play-state:paused!important}
 @media(prefers-reduced-motion:reduce){.dotNeuralArt *{animation:none!important}}
 @media(max-width:680px){.coreDotSlot[data-live=yes],.coreDotSlot[data-unconfirmed=yes]{min-height:142px;margin-top:24px}.coreDotSlot.dotReturning{height:142px}.coreDotDock .dotLivingSphere{--dot-size:92px}.dotUnconfirmedArt{width:92px;height:92px}}
 .coreDotDock button:focus-visible{outline:2px solid #93f0cd;outline-offset:2px}
 .mapped .ahpc-core>svg,.mapped .ahpc-core>canvas{grid-row:2;grid-column:1;position:relative;z-index:1}
 .mapped .ahpc-core>.ahpc-core-label{grid-row:3;grid-column:1}
  .mapped .ahpc-core>.aihub-brand{color:#d8f8ff;background:linear-gradient(100deg,#a3dbff 0%,#f1f8ff 42%,#c3b7ff 100%);background-clip:text;-webkit-background-clip:text;-webkit-text-fill-color:transparent;font-weight:750;font-size:clamp(19px,2.25vw,30px);letter-spacing:.105em;line-height:1.2;text-shadow:none;filter:drop-shadow(0 0 8px #93c4ff75);white-space:nowrap}
  @media(max-width:680px){.mapped .ahpc-core>.aihub-brand{font-size:20px}}
 .mapped .ahpc-core>.mapCoreRoles{grid-row:4;grid-column:1}
 .mapped .ahpc-core-energized::before{content:"";grid-row:2;grid-column:1;align-self:center;justify-self:center;z-index:0;width:88%;aspect-ratio:1;border-radius:50%;background:radial-gradient(circle,#c5ffe1 0,#6de2ff40 28%,transparent 70%);opacity:.36;pointer-events:none;animation:dot-core-breathe 2.4s ease-in-out infinite}
 .dotBirthParticles{position:absolute;top:18px;left:50%;width:1px;height:1px;pointer-events:none;opacity:0;animation:dot-birth-glow 700ms ease both}
 .dotBirthParticles i,.dotReturnGhost i{position:absolute;left:50%;top:50%;height:3px;width:3px;border-radius:50%;background:#caffeb;box-shadow:0 0 9px 2px #8fffd4;pointer-events:none}
 .dotBorn .coreDotOrb{transform-origin:50% 70%;animation:dot-orb-birth 700ms cubic-bezier(.18,.7,.26,1) both}
 .dotBorn.dotBornAlt .coreDotOrb{animation-name:dot-orb-birth-alt}
 .dotBirthParticles i{animation:dot-birth-particle 660ms ease-out both}
 .dotReturnGhost{position:absolute;top:23px;left:calc(50% - 55px);width:110px;height:110px;background:none;border:0;box-shadow:none;pointer-events:none;animation:dot-return 850ms 360ms cubic-bezier(.38,.12,.72,.9) both}
 .dotReturnGhost svg.dotNeuralArt{display:block;width:100%;height:100%;filter:drop-shadow(0 0 6px #77f3e675)}
 .dotReturnGhost svg.dotNeuralArt *{animation:none!important}
 @media(max-width:680px){.dotReturnGhost{width:92px;height:92px;left:calc(50% - 46px)}}
 .dotReturnGhost i{animation:dot-return-particle 700ms 360ms ease-in both}
  .dotSelfGhost{animation-name:dot-self-fade;animation-delay:0ms}.dotSelfGhost i{animation-name:dot-self-particle;animation-delay:0ms}
  @keyframes dot-self-fade{0%{opacity:1;transform:scale(1)}100%{opacity:0;transform:scale(.45)}}
  @keyframes dot-self-particle{0%{opacity:.8;transform:translate(0,0)}100%{opacity:0;transform:translate(var(--dx),var(--dy)) scale(.1)}}
 @keyframes dot-orb-birth{0%{opacity:0;transform:translateY(19px) scale(.34);filter:blur(5px)}34%{opacity:.8;filter:blur(1px)}100%{opacity:1;transform:none;filter:none}}
 @keyframes dot-orb-birth-alt{0%{opacity:0;transform:translateY(19px) scale(.34);filter:blur(5px)}34%{opacity:.8;filter:blur(1px)}100%{opacity:1;transform:none;filter:none}}
 @keyframes dot-birth-glow{0%{opacity:0}20%{opacity:.86}100%{opacity:0}}
 @keyframes dot-birth-particle{0%{transform:translate(var(--dx),var(--dy)) scale(.5)}100%{transform:translate(0,0) scale(.15);opacity:0}}
 @keyframes dot-return{0%{opacity:1;transform:scale(1)}30%{opacity:.65}100%{opacity:0;transform:translateY(54px) scale(.12);filter:blur(3px)}}
 @keyframes dot-return-particle{0%{opacity:.8;transform:translate(0,0)}100%{opacity:0;transform:translate(var(--dx),calc(var(--dy) + 36px)) scale(.1)}}
 @media(prefers-reduced-motion:reduce){.coreDotSlot,.coreDotSlot *{animation:none!important;transition:none!important}.dotReturnGhost{display:none}}
 @keyframes dot-core-breathe{45%{opacity:.68;scale:1.07}}
.map-motion-paused .ahpc-core-energized::before{animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){.ahpc-core-energized::before{animation:none!important}}
.mapped [data-agent-state=stale] .agentPlasma,.mapped [data-agent-state=stale] .agentPlasma i{animation:none!important;transition:none!important}
.mapped [data-agent-state=stale] .agentPlasma{filter:grayscale(.8);opacity:.52}
.agentPlasma{position:relative;display:block;flex:none;width:27px;height:27px;border-radius:50%;overflow:hidden;background:radial-gradient(circle at 45% 40%,#fff 0,var(--orb-tone) 18%,#0a192d 65%);box-shadow:0 0 8px color-mix(in srgb,var(--orb-tone) 55%,transparent);animation:agent-breathe 2.6s ease-in-out infinite}
.agentPlasma i{position:absolute;inset:2px;border:1px solid var(--orb-tone);border-radius:45% 55% 65% 35%;animation:agent-spin 3.7s linear infinite}
.agentPlasma i:nth-child(2){inset:5px;animation-direction:reverse}
.agentPlasma i:nth-child(3){inset:1px 7px;animation-duration:2s}
.agentCaption{display:grid;min-width:0;color:#c2d6e4;font:11px/1.3 system-ui;overflow-wrap:anywhere}
.agentCaption strong{color:var(--orb-tone);font-weight:650}
@keyframes agent-spin{to{transform:rotate(360deg)}} @keyframes agent-breathe{50%{filter:brightness(1.3)}}
@media(prefers-reduced-motion:reduce){.agentPlasma,.agentPlasma i{animation:none}}
@media(max-width:1050px){.mapGroup.planOnly{width:100%}}

/* Discrete lifecycle only. Motion is decorative, not execution evidence. */
.ahpc.mapped{position:relative}
.mapTransitionLayer{position:absolute;inset:0;pointer-events:none;overflow:hidden;z-index:5}
 .ahpc.mapped{--card-neural-lattice:url('data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20160%2080%22%20preserveAspectRatio%3D%22none%22%3E%3Cdefs%3E%3CradialGradient%20id%3D%22a%22%3E%3Cstop%20stop-color%3D%22%23fff%22%2F%3E%3Cstop%20offset%3D%22.3%22%20stop-color%3D%22%23a8fff7%22%2F%3E%3Cstop%20offset%3D%221%22%20stop-color%3D%22%2373c8fd%22%20stop-opacity%3D%220%22%2F%3E%3C%2FradialGradient%3E%3C%2Fdefs%3E%3Ccircle%20cx%3D%22127.1%22%20cy%3D%2254.3%22%20r%3D%225.7%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%22127.1%22%20cy%3D%2254.3%22%20r%3D%221.7%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.84%22%2F%3E%3Ccircle%20cx%3D%22107.9%22%20cy%3D%2251.8%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%22106.6%22%20cy%3D%2239.5%22%20r%3D%220.8%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.79%22%2F%3E%3Ccircle%20cx%3D%2225.0%22%20cy%3D%2249.7%22%20r%3D%221.9%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.77%22%2F%3E%3Ccircle%20cx%3D%22146.5%22%20cy%3D%2251.5%22%20r%3D%221.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.60%22%2F%3E%3Ccircle%20cx%3D%2290.9%22%20cy%3D%2250.5%22%20r%3D%221.4%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.79%22%2F%3E%3Ccircle%20cx%3D%2274.1%22%20cy%3D%2237.4%22%20r%3D%221.4%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.68%22%2F%3E%3Ccircle%20cx%3D%2225.9%22%20cy%3D%2238.9%22%20r%3D%222.5%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2225.9%22%20cy%3D%2238.9%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.96%22%2F%3E%3Ccircle%20cx%3D%2214.7%22%20cy%3D%2226.2%22%20r%3D%220.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.80%22%2F%3E%3Ccircle%20cx%3D%2299.9%22%20cy%3D%2226.0%22%20r%3D%220.8%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.58%22%2F%3E%3Ccircle%20cx%3D%22123.4%22%20cy%3D%2235.0%22%20r%3D%220.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%2221.2%22%20cy%3D%2265.8%22%20r%3D%220.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.91%22%2F%3E%3Ccircle%20cx%3D%2221.7%22%20cy%3D%2216.3%22%20r%3D%221.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.75%22%2F%3E%3Ccircle%20cx%3D%2270.2%22%20cy%3D%2231.0%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.46%22%2F%3E%3Ccircle%20cx%3D%22127.5%22%20cy%3D%2220.8%22%20r%3D%226.0%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%22127.5%22%20cy%3D%2220.8%22%20r%3D%221.8%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.68%22%2F%3E%3Ccircle%20cx%3D%22110.2%22%20cy%3D%2237.8%22%20r%3D%221.0%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.50%22%2F%3E%3Ccircle%20cx%3D%2247.6%22%20cy%3D%2267.3%22%20r%3D%220.7%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.83%22%2F%3E%3Ccircle%20cx%3D%22109.7%22%20cy%3D%2230.1%22%20r%3D%221.2%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.57%22%2F%3E%3Ccircle%20cx%3D%22126.2%22%20cy%3D%2249.0%22%20r%3D%220.8%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.67%22%2F%3E%3Ccircle%20cx%3D%22108.8%22%20cy%3D%2250.5%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.65%22%2F%3E%3Ccircle%20cx%3D%2272.4%22%20cy%3D%2236.6%22%20r%3D%222.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.64%22%2F%3E%3Ccircle%20cx%3D%2210.7%22%20cy%3D%2214.1%22%20r%3D%223.7%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2210.7%22%20cy%3D%2214.1%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.93%22%2F%3E%3Ccircle%20cx%3D%22117.2%22%20cy%3D%2228.5%22%20r%3D%221.3%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.47%22%2F%3E%3Ccircle%20cx%3D%2274.4%22%20cy%3D%2211.7%22%20r%3D%221.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.71%22%2F%3E%3Ccircle%20cx%3D%22140.9%22%20cy%3D%2237.2%22%20r%3D%220.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.61%22%2F%3E%3Ccircle%20cx%3D%22131.5%22%20cy%3D%2227.9%22%20r%3D%221.4%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.69%22%2F%3E%3Ccircle%20cx%3D%2280.2%22%20cy%3D%2257.7%22%20r%3D%220.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.49%22%2F%3E%3Ccircle%20cx%3D%2298.0%22%20cy%3D%2245.6%22%20r%3D%221.6%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.48%22%2F%3E%3Ccircle%20cx%3D%2285.2%22%20cy%3D%2264.8%22%20r%3D%223.3%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2285.2%22%20cy%3D%2264.8%22%20r%3D%221.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.85%22%2F%3E%3Ccircle%20cx%3D%22143.9%22%20cy%3D%2243.2%22%20r%3D%221.5%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.98%22%2F%3E%3Ccircle%20cx%3D%22115.3%22%20cy%3D%2231.6%22%20r%3D%221.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.76%22%2F%3E%3Ccircle%20cx%3D%2260.9%22%20cy%3D%2236.6%22%20r%3D%221.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.79%22%2F%3E%3Ccircle%20cx%3D%2261.5%22%20cy%3D%2229.8%22%20r%3D%221.3%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.46%22%2F%3E%3Ccircle%20cx%3D%2243.3%22%20cy%3D%2244.0%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.56%22%2F%3E%3Ccircle%20cx%3D%2264.5%22%20cy%3D%228.3%22%20r%3D%221.3%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.98%22%2F%3E%3Ccircle%20cx%3D%2278.5%22%20cy%3D%2249.7%22%20r%3D%225.5%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2278.5%22%20cy%3D%2249.7%22%20r%3D%221.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%2296.8%22%20cy%3D%2257.4%22%20r%3D%221.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.66%22%2F%3E%3Ccircle%20cx%3D%2264.5%22%20cy%3D%2249.7%22%20r%3D%221.2%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.96%22%2F%3E%3Ccircle%20cx%3D%2275.6%22%20cy%3D%2229.3%22%20r%3D%221.5%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.61%22%2F%3E%3Ccircle%20cx%3D%22120.6%22%20cy%3D%2243.6%22%20r%3D%221.6%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.86%22%2F%3E%3Ccircle%20cx%3D%2245.9%22%20cy%3D%2225.4%22%20r%3D%221.2%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.74%22%2F%3E%3Ccircle%20cx%3D%22123.5%22%20cy%3D%2228.4%22%20r%3D%221.3%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.49%22%2F%3E%3Ccircle%20cx%3D%22117.3%22%20cy%3D%2265.2%22%20r%3D%224.9%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%22117.3%22%20cy%3D%2265.2%22%20r%3D%221.5%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.71%22%2F%3E%3Ccircle%20cx%3D%2223.8%22%20cy%3D%2229.2%22%20r%3D%221.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.59%22%2F%3E%3Ccircle%20cx%3D%2274.9%22%20cy%3D%2224.9%22%20r%3D%221.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.90%22%2F%3E%3Ccircle%20cx%3D%22137.8%22%20cy%3D%2248.3%22%20r%3D%221.8%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.73%22%2F%3E%3Ccircle%20cx%3D%2292.4%22%20cy%3D%2242.6%22%20r%3D%221.3%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.70%22%2F%3E%3Ccircle%20cx%3D%2230.7%22%20cy%3D%2252.4%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%221.00%22%2F%3E%3Ccircle%20cx%3D%2254.2%22%20cy%3D%2231.0%22%20r%3D%221.5%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.48%22%2F%3E%3Ccircle%20cx%3D%2286.3%22%20cy%3D%2253.7%22%20r%3D%222.3%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2286.3%22%20cy%3D%2253.7%22%20r%3D%220.7%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%2221.6%22%20cy%3D%2268.0%22%20r%3D%221.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.60%22%2F%3E%3Ccircle%20cx%3D%22142.2%22%20cy%3D%2215.4%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.96%22%2F%3E%3Ccircle%20cx%3D%22145.2%22%20cy%3D%2244.6%22%20r%3D%222.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.97%22%2F%3E%3Ccircle%20cx%3D%2299.4%22%20cy%3D%2223.3%22%20r%3D%221.6%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.95%22%2F%3E%3Ccircle%20cx%3D%22121.3%22%20cy%3D%2263.3%22%20r%3D%221.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.95%22%2F%3E%3Ccircle%20cx%3D%22126.8%22%20cy%3D%2265.5%22%20r%3D%221.6%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.79%22%2F%3E%3C%2Fsvg%3E')}
.mapArrive{transform-origin:var(--birth-ox,50%) var(--birth-oy,50%);animation:map-assemble 1150ms linear both;will-change:transform,opacity}
 .mapArrive[style*="--orchestrator-delay"],.mapArrive[style*="--orchestrator-delay"]::before,.mapArrive[style*="--orchestrator-delay"]::after,.mapArrive[style*="--orchestrator-delay"]>.ahpc-branch,.mapArrive[style*="--orchestrator-delay"]>.mapAgentDock,.mapArrive[style*="--orchestrator-delay"].mapPlan>*{animation-delay:var(--orchestrator-delay,0ms)!important}
.mapHandoff{animation:map-handoff 850ms ease-out both}
.mapArrive::after,.mapHandoff::after{content:"";position:absolute;inset:0;border-radius:17px;pointer-events:none;z-index:3;box-shadow:inset 0 0 22px #91eaff24,0 0 19px #83defb32;animation:map-glow 1080ms ease-out both}
.mapDissolve{position:absolute;pointer-events:none;display:flex;align-items:center;padding:9px 12px;border-radius:16px;border:1px solid #72c5e5;background:linear-gradient(110deg,#15344b,#172233);color:#cbdef1;overflow:hidden;animation:map-dissolve 1260ms cubic-bezier(.42,0,.64,1) both}
 .mapDissolve.mapPull{animation:none;will-change:transform,opacity;isolation:isolate;overflow:visible;background:transparent;border-color:transparent;box-shadow:none}
 .mapDissolve.mapPull::before,.mapArrive[data-birth-edge]::before{content:"";position:absolute;inset:0;border-radius:15px;background-image:var(--card-neural-lattice);background-size:100% 100%;background-repeat:no-repeat;mix-blend-mode:screen;pointer-events:none;z-index:4;filter:drop-shadow(0 0 3px #8bfbfa)}
 .mapDissolve.mapPull[data-anchor-edge=right]::before,.mapArrive[data-birth-edge=right]::before{transform:scaleX(-1)}
 .mapDissolve.mapPull::before{animation:neuro-drain-grid 1260ms ease both}
 .mapDissolve.mapPull::after{content:"";position:absolute;left:var(--port-x);top:var(--port-y);width:14px;height:14px;border-radius:50%;background:radial-gradient(circle,#fff 8%,#a0ffff 29%,#6cfad9a0 47%,transparent 73%);box-shadow:0 0 14px #8cf7ff;transform:translate(-50%,-50%);pointer-events:none;z-index:5;animation:neuro-port-collapse 1260ms ease both}
 .mapDissolve.mapPull span{position:relative;z-index:3;animation:neuro-text-dissolve 450ms ease both}
 .mapDissolve.mapPull i{z-index:5;animation:neuro-spark-drain 720ms var(--spark-delay,0ms) cubic-bezier(.3,.55,.65,1) both}
 .mapArrive[data-birth-edge]::before{animation:neuro-grid-assemble 1150ms cubic-bezier(.15,.66,.3,1) both}
 .mapArrive[data-birth-edge]::after{border:1px solid #a0fff4;box-shadow:inset 0 0 21px #7ce6ff55,0 0 18px #8df8fb7a;animation:neuro-edge-assemble 1150ms ease-out both}
 @keyframes neuro-drain-grid{0%{opacity:.55}12%{opacity:1}46%{opacity:.95}86%{opacity:.82}100%{opacity:0}}
 @keyframes neuro-port-collapse{0%{opacity:.4;transform:translate(-50%,-50%) scale(.7)}18%{opacity:1;transform:translate(-50%,-50%) scale(1.8)}72%{opacity:.95;transform:translate(-50%,-50%) scale(1.7)}100%{opacity:0;transform:translate(-50%,-50%) scale(.15)}}
 @keyframes neuro-text-dissolve{0%{opacity:.85}35%,100%{opacity:0;filter:blur(2px)}}
 @keyframes neuro-spark-drain{0%{opacity:.85;transform:translate(0,0) scale(.9)}32%{opacity:1}100%{opacity:0;transform:translate(var(--drain-x),var(--drain-y)) scale(.15)}}
 @keyframes neuro-grid-assemble{0%{opacity:.9}20%{opacity:1}69%{opacity:1}87%{opacity:.65}100%{opacity:0}}
 .mapArrive[data-birth-edge].mapNode>.ahpc-branch,.mapArrive[data-birth-edge].mapNode>.mapAgentDock,.mapArrive[data-birth-edge].mapPlan>*{animation:neuro-form-reveal 1150ms ease both}
 .mapArrive[data-birth-edge].mapPlan{animation:map-assemble 1150ms linear both,neuro-plan-shell 1150ms ease both}
 @keyframes neuro-form-reveal{0%,57%{opacity:0}90%,100%{opacity:1}}
 @keyframes neuro-plan-shell{0%,57%{background:transparent;border-color:transparent;box-shadow:none;color:transparent}90%,100%{background:linear-gradient(125deg,#16394c,#121c32);border-color:var(--strand,#78bddd);color:#f2f8ff}}
 @media(prefers-reduced-motion:reduce){.mapArrive[data-birth-edge] *{animation:none!important}}
 @keyframes neuro-edge-assemble{0%,72%{opacity:0}88%{opacity:.9}100%{opacity:0}}
 .mapDissolve span{font:500 13px/1.35 system-ui;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mapDissolve i{position:absolute;left:var(--x);top:var(--y);width:3px;height:3px;border-radius:50%;background:#d5f9ff;box-shadow:0 0 7px #67d9f8;animation:map-particle 1000ms ease-out both}
@keyframes map-assemble{0%{opacity:0;transform:translate(var(--birth-x,0px),var(--birth-y,0px)) scale(.035,.055)}10%{opacity:.88;transform:translate(calc(var(--birth-x,0px)*.90),calc(var(--birth-y,0px)*.90)) scale(.075,.14)}30%{opacity:.95;transform:translate(calc(var(--birth-x,0px)*.52),calc(var(--birth-y,0px)*.52)) scale(.20,.33)}55%{opacity:1;transform:translate(calc(var(--birth-x,0px)*.12),calc(var(--birth-y,0px)*.12)) scale(.43,.64)}72%{opacity:1;transform:translate(0,0) scale(.72,.84)}90%{opacity:1;transform:translate(0,0) scale(.98,.99)}100%{opacity:1;transform:translate(0,0) scale(1)}}
@keyframes map-handoff{from{opacity:.78}to{opacity:1}}
@keyframes map-glow{0%,18%{opacity:0}45%{opacity:.75}100%{opacity:0}}
@keyframes map-dissolve{0%{opacity:.88}40%{opacity:.65}100%{opacity:0;transform:translate(var(--return-x,0px),var(--return-y,0px)) scale(.055);filter:blur(3px)}}
@keyframes map-particle{0%,25%{opacity:.7;transform:translate(0,0)}100%{opacity:0;transform:translate(var(--dx),var(--dy))}}
@media(prefers-reduced-motion:reduce){.mapArrive,.mapHandoff,.mapArrive::before,.mapArrive::after,.mapHandoff::after,.mapDissolve,.mapDissolve i,.mapDissolve::before,.mapDissolve::after,.mapDissolve span{animation:none!important}.mapTransitionLayer{display:none}}
@media(max-width:1050px){
.mapped .mapScene,.mapped .mapScene.mono{display:flex!important;flex-direction:column;gap:18px;padding:12px 12px 12px 28px;justify-content:flex-start}
 .mapped .mapScene.empty{justify-content:center}
.mapped .mapScene .ahpc-core{order:-1;max-width:240px}
.mapped .mapSide,.mapped .mapGroup.direct{width:100%}
.mapped .mapGroup{display:flex;flex-direction:column;align-items:stretch}
.mapped .mapKids{margin-left:25px}
.mapped .direct .mapKids{margin-left:0}
}


/* product check: fixed viewport, measured capacity; only explicitly opened details/list scroll. */
.mapped .mapViewport{overflow:hidden;scrollbar-gutter:auto;position:relative}
.mapped .mapViewport>.mapScene{flex:1 1 0;min-height:0!important;min-width:0;overflow:hidden;align-content:center}
.mapped .mapScene:not(.empty){grid-template-columns:minmax(0,1fr) minmax(150px,28%) minmax(0,1fr)!important;gap:2.5%;padding:8px 14px;grid-template-rows:minmax(0,1fr)!important}
.mapped .mapScene.mono:not(.empty){grid-template-columns:minmax(0,1fr) minmax(150px,28%) minmax(0,1fr)!important}
.mapped .mapScene .mapSide{width:100%;align-content:center;min-height:0;max-height:100%;gap:10px}
.mapped .mapScene .mapGroup.direct,.mapped .mapScene .mapGroup.planOnly{width:94%}
.mapped .mapScene .mapGroup{column-gap:8%}
.mapped .mapScene .mapKids{gap:8px;margin:0}
.mapped .mapScene .mapNode,.mapped .mapScene .mapPlan{scale:1!important;min-width:0}
.mapped .mapScene .mapNode .ahpc-branch,.mapped .mapScene .mapPlan{min-width:0;overflow:hidden}
.mapped .mapScene .mapNode strong,.mapped .mapScene .mapPlan>span:not(.mapNote){display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;overflow-wrap:anywhere}
.mapped .mapScene .mapNote,.mapped .mapScene .mapPlanRef,.mapped .mapScene .ahpc-branch-id{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.mapped .mapScene .mapAgents{flex-wrap:nowrap;overflow:hidden;max-width:100%;padding-top:3px;min-width:0;gap:4px}
.mapped .mapScene .mapTaskRoles{flex-wrap:nowrap;min-width:0;overflow:hidden}
.mapped .mapScene .mapAgent,.mapped .mapScene .mapRoleOrb{min-width:0;overflow:hidden;flex-shrink:1}
.mapped .mapScene .mapSide .agentCaption{min-width:0;overflow:hidden}
.mapped .mapScene .mapSide .agentCaption>span,.mapped .mapScene .mapSide .agentCaption>strong{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mapAgentExtra{font-size:10px;color:#98c9e3;align-self:center;flex:none}
.mapped .mapScene[data-layout=compact] .mapSide,.mapped .mapScene[data-layout=narrow] .mapSide{gap:6px}
.mapped .mapScene[data-layout=compact] .mapKids,.mapped .mapScene[data-layout=narrow] .mapKids{gap:6px}
.mapped .mapScene[data-layout=compact] :is(.mapNode .ahpc-branch,.mapPlan),.mapped .mapScene[data-layout=narrow] :is(.mapNode .ahpc-branch,.mapPlan){padding:6px 8px;border-radius:8px;gap:2px;min-height:37px;max-height:42px}
.mapped .mapScene[data-layout=compact] :is(.mapNode strong,.mapPlan>span:not(.mapNote)),.mapped .mapScene[data-layout=narrow] :is(.mapNode strong,.mapPlan>span:not(.mapNote)){display:block;font-size:12px;line-height:1.15;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;max-width:100%;font-weight:600}
.mapped .mapScene[data-layout=compact] :is(.ahpc-branch-id,.mapPlan b),.mapped .mapScene[data-layout=narrow] :is(.ahpc-branch-id,.mapPlan b){font-size:11px;line-height:1.2;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
.mapped .mapScene:is([data-layout=compact],[data-layout=narrow]) :is(.mapNote,.mapPlanRef){display:none}
.mapped .mapScene:is([data-layout=compact],[data-layout=narrow]) .mapSide .mapAgents{max-height:21px;padding:0 0 0 5px;margin-top:1px}
.mapped .mapScene:is([data-layout=compact],[data-layout=narrow]) .mapSide :is(.mapRoleOrb,.mapAgent){padding:1px 4px;border-radius:7px;gap:4px;max-height:20px}
.mapped .mapScene:is([data-layout=compact],[data-layout=narrow]) .mapSide .agentPlasma{width:17px;height:17px;min-width:17px}
.mapped .mapScene:is([data-layout=compact],[data-layout=narrow]) .mapSide .agentCaption{display:flex;gap:3px;align-items:center;font-size:9px}
.mapped .mapScene:is([data-layout=compact],[data-layout=narrow]) .mapSide .agentCaption>*{font-size:9px;line-height:1.2}
.mapped .mapScene:is([data-layout=compact],[data-layout=narrow]) .mapSide .agentCaption>span:nth-child(n+3){display:none}
.mapped .mapScene:not(.empty) .ahpc-core{max-height:100%;width:min(100%,340px,calc(var(--scene-height,500px)*.66));min-height:0}
.mapped .mapScene[data-layout=narrow]:not(.empty){display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;grid-template-rows:minmax(0,1fr) auto!important;align-items:center;gap:9px;padding:6px 9px}
.mapped .mapScene[data-layout=narrow] .ahpc-core{grid-column:1/-1;grid-row:1;order:0;width:min(75%,var(--core-narrow,220px));max-width:220px;max-height:100%;justify-self:center;align-self:center;min-height:0}
.mapped .mapScene[data-layout=narrow] .mapSide{grid-row:2;align-self:start;align-content:start;gap:5px}
.mapped .mapScene[data-layout=narrow] .side0{grid-column:1}.mapped .mapScene[data-layout=narrow] .side1{grid-column:2}
.mapped .mapScene[data-layout=narrow] .mapGroup{display:flex;flex-direction:column;gap:4px;width:100%;align-items:stretch}
.mapped .mapScene[data-layout=narrow] .mapGroup.direct,.mapped .mapScene[data-layout=narrow] .mapGroup.planOnly{width:100%}
.mapped .mapScene[data-layout=narrow] .mapHub{order:-1}.mapped .mapScene[data-layout=narrow] .mapKids{margin:0;gap:5px}
.mapped .mapScene[data-layout=narrow] .coreDotSlot:is([data-live=yes],[data-unconfirmed=yes]){min-height:79px;margin-top:0;padding-bottom:2px}
.mapped .mapScene[data-layout=narrow] .coreDotDock .dotLivingSphere{--dot-size:55px}
.mapped .mapScene[data-layout=narrow] .dotUnconfirmedArt{width:55px;height:55px}
.mapped .mapScene[data-layout=narrow] .whaleLivingSphere,.mapped .mapScene[data-layout=narrow] .whale-with-dot .whaleLivingSphere{width:58px}
.mapped .mapScene[data-layout=narrow] .coreDotDock .agentCaption,.mapped .mapScene[data-layout=narrow] .coreWhaleDock .agentCaption{font-size:9px;max-height:34px;overflow:hidden}
.mapped .mapScene[data-layout=narrow] .coreDotDock .agentCaption *, .mapped .mapScene[data-layout=narrow] .coreWhaleDock .agentCaption *{font-size:9px;line-height:1.1}
.mapped .mapScene[data-layout=narrow] .mapCoreRoles{max-height:22px;overflow:hidden;margin-top:3px}
.mapped .mapScene[data-layout=narrow] .aihub-brand{font-size:16px}
.mapped .mapFloor{flex:none;min-height:0;flex-wrap:nowrap!important;gap:6px;margin:0 10px 4px;padding:4px 0;overflow:hidden}
.mapped .mapOwner.mapFloor{margin:4px 10px 0;padding:4px 0}
.mapped .mapFloor h3{min-width:0;flex:0 0 auto!important;font-size:11px;white-space:nowrap;line-height:1.2}
.mapped .mapFloor h3 small{font-size:9px;line-height:1.2;margin-left:10px}
.mapped .mapFloorList,.mapped .mapFloorList:has(.floorCard:nth-child(2)){flex:1 1 0!important;min-width:0;flex-wrap:nowrap;overflow:hidden}
.mapped .mapFloor .floorCard{min-width:0;flex:1 1 0;width:auto}
.mapped .mapFloor .floorTask{padding:4px 6px;font-size:10px;line-height:1.2;gap:1px}
.mapped .mapFloor .floorMore{font-size:10px;padding:5px 6px;white-space:nowrap}
.mapped .floorSnapshot{display:none}
.mapOverflow{flex:none;text-align:center;min-height:25px;padding:0 6px 3px}
.mapOverflow button,.mapped .mapDeferredButton{background:#14253a;border:1px solid #54799a88;color:#d1e4f4;border-radius:7px;padding:4px 9px;cursor:pointer;font:600 11px/1.25 system-ui;max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mapOverflow button span{font-weight:400;color:#a8bdd1}.mapped .mapDeferredButton{align-self:flex-start;margin:0 10px 5px;color:#a5b4c7;background:transparent;border-color:#8798ad44}
.mapOverflow button:is(:hover,:focus-visible),.mapDeferredButton:is(:hover,:focus-visible){border-color:#9bddff;background:#203953}
.mapDetailOverlay{position:absolute;z-index:25;width:min(350px,calc(100% - 18px));max-height:min(235px,calc(100% - 18px));overflow:auto;border:1px solid #85c9ecaa;border-radius:12px;background:#13253a;box-shadow:0 18px 40px #000a;padding:10px;display:grid;gap:8px;color:#edf6ff;font:12px/1.45 system-ui;overscroll-behavior:contain}
.mapDetailOverlay header,.mapListDialog header{display:flex;align-items:center;justify-content:space-between;gap:12px;color:#b6e8ff;font-size:13px}
.mapDetailOverlay header button,.mapListDialog header button{color:#eaf4ff;background:#1b354d;border:1px solid #557796;border-radius:6px;width:30px;height:28px;cursor:pointer;font-size:18px}
.mapDetailBody,.mapListRowDetail{display:grid;gap:3px;min-width:0;overflow-wrap:anywhere}.mapDetailBody>strong{font-size:13px}.detailStatus{color:#b1c9dd}
.mapDetailOpen{background:#244b65;border:1px solid #79bce0;color:#e9f7ff;border-radius:7px;padding:7px;cursor:pointer}
.mapListDialog{width:min(680px,calc(100vw - 24px));max-height:min(75vh,680px);margin:auto;border:1px solid #6d9ebc;border-radius:14px;background:#122235;color:#e5effa;padding:12px;box-shadow:0 18px 70px #000a;overflow:hidden}
.mapListDialog[open]{display:flex;flex-direction:column;gap:10px}.mapListDialog::backdrop{background:#071321b8}
.mapListBody{display:grid;gap:5px;overflow:auto;min-height:0;overscroll-behavior:contain;padding:2px 5px 2px 2px}
.mapListBody>button{display:grid;grid-template-columns:90px minmax(0,1fr) auto;gap:8px;align-items:start;text-align:left;color:#e8f4ff;background:#172e44;border:1px solid #466a88;border-radius:8px;padding:8px;cursor:pointer;font:11px/1.4 system-ui}
.mapListBody>button:disabled{opacity:.82;cursor:default}.mapListBody>button:is(:hover,:focus-visible):not(:disabled){border-color:#96ddff;background:#24425b}.mapListAction{color:#a8ddff}
.mapListDialog button:focus-visible,.mapDetailOverlay button:focus-visible{outline:2px solid #b8ecff;outline-offset:2px}
@media(max-width:360px){.app-shell:has(.ahpc.mapped) .app-header{padding:7px 10px;gap:5px}.app-shell:has(.ahpc.mapped) .app-header .brand{min-width:70px;flex:1 0 auto;gap:5px}.app-shell:has(.ahpc.mapped) .app-header .brand-mark{width:27px;height:27px;flex:0 0 27px}.app-shell:has(.ahpc.mapped) .app-header .brand-mark svg{width:20px;height:20px}.app-shell:has(.ahpc.mapped) .app-header .brand h1{font-size:14px;white-space:nowrap}.app-shell:has(.ahpc.mapped) .app-header .brand p{display:none}.app-shell:has(.ahpc.mapped) .app-header .header-actions{gap:4px;flex:0 1 auto}.app-shell:has(.ahpc.mapped) .app-header .display-enter{font-size:9px;max-width:105px;white-space:normal;padding:4px 6px}.app-shell:has(.ahpc.mapped) .app-header .connection{font-size:9px;white-space:nowrap}.app-shell:has(.ahpc.mapped) .app-header .icon-button{width:28px;height:28px;min-width:28px}}
@media(max-width:680px){.ahpc.mapped{padding:4px}.mapped .mapFloor{margin-inline:5px}.mapped .mapFloor h3 small{font-size:8px}.mapOverflow button span{font-size:10px}.mapListBody>button{grid-template-columns:75px minmax(0,1fr)}.mapListAction{display:none}.mapDetailOverlay{max-height:min(230px,calc(100% - 18px))}.mapped .mapScene.empty .ahpc-core{width:min(85%,280px)}}
@media(prefers-reduced-motion:reduce){.mapDetailOverlay,.mapListDialog,.mapOverflow button{animation:none!important;transition:none!important}}

/* product check stacked owner/wait strips: all real cards, fixed section height. */
.mapped .mapFloor{height:42px;min-height:42px;max-height:42px}
.mapped .mapFloor .floorStack{display:block;overflow-x:auto;overflow-y:hidden;min-width:0;flex:1 1 0!important;scrollbar-width:none;overscroll-behavior-x:contain;touch-action:pan-x;padding:1px 0;height:35px;flex-wrap:nowrap!important;position:relative}
.mapped .mapFloor .floorStack::-webkit-scrollbar{display:none}
.mapped .mapFloor .floorStackTrack{display:flex;align-items:center;width:max-content;min-width:100%;height:100%;padding:0 2px;gap:0}
.mapped .mapFloor .floorStack .floorCard{flex:0 0 var(--stack-card);width:var(--stack-card);max-width:var(--stack-card);min-width:0;height:33px;position:relative;margin-inline-end:calc(var(--stack-peek) - var(--stack-card));border-radius:7px;background:#18243a;box-shadow:-3px 0 7px #050e1caa;overflow:hidden}
.mapped .mapFloor .floorStack .floorCard:last-child{margin-inline-end:0}
.mapped .mapOwner .floorStack .floorCard{background:#28271f;box-shadow:-3px 0 7px #050c16aa}
.mapped .mapFloor .floorStack[data-stack-overlap=no] .floorCard{box-shadow:none}
.mapped .mapFloor .floorStack .floorCard:is(:hover,:focus-within){z-index:1000!important;border-color:#c1b3ec;background:#26304d}
.mapped .mapOwner .floorStack .floorCard:is(:hover,:focus-within){border-color:#f5bd59;background:#3d3428}
.mapped .mapFloor .floorStack .floorTask{display:grid;height:100%;min-width:0;padding:3px 6px;overflow:hidden;gap:1px}
.mapped .mapFloor .floorStack .floorTask:focus-visible{outline-offset:-2px}
.mapped .mapFloor .floorStack[data-stack-overlap=yes] .floorCard:not(:last-child) .floorTask span{font-size:10px}
.mapped .mapFloor .floorStack .floorCard .floorTask strong{font-size:10px}
@media(max-width:680px){.mapped .mapFloor{height:40px;min-height:40px;max-height:40px}.mapped .mapFloor .floorStack{height:32px}.mapped .mapFloor .floorStack .floorCard{height:30px}.mapped .mapFloor .floorStack .floorTask{padding:2px 5px}}

/* product check: same tile raises out of the existing slot, not a detail overlay. */
.mapped .mapScene{position:relative}
/* Remove the static scale containing block only while raised, for fixed positioning. */
.mapped .floorCard[data-tile-raised=yes],.mapped .mapScene :is(.mapNode,.mapHub)[data-tile-raised=yes]{height:var(--raise-parent-height)!important;min-height:var(--raise-parent-height)!important;scale:none!important;transform:none!important;overflow:visible!important;z-index:1200!important}
/* The floor slot preserves geometry only while its original button flies out.
   No parent fill, border, or shadow may masquerade as a second card. */
.mapped .mapFloor .floorStack .floorCard[data-tile-raised=yes]{background:transparent!important;border-color:transparent!important;box-shadow:none!important;outline:none!important}
.mapped .mapScene .mapSide:has([data-raised=yes]){z-index:15}
.mapped :is(.floorTask,.ahpc-branch,.mapPlan)[data-raised=yes]{position:fixed!important;left:var(--raise-left)!important;top:var(--raise-top)!important;bottom:auto!important;width:var(--raise-width)!important;max-width:calc(100vw - 16px)!important;height:auto!important;max-height:none!important;min-height:0!important;scale:none!important;transform:none;z-index:1500!important;display:grid!important;gap:4px!important;padding:8px 11px!important;overflow:visible!important;white-space:normal!important;border-radius:10px!important;box-shadow:0 13px 34px #020b15c9!important;background:#182e43!important;transition:box-shadow 130ms ease,border-color 130ms ease;cursor:pointer}
.mapped :is(.floorTask,.ahpc-branch,.mapPlan)[data-raised=yes][data-raise-anchor=bottom]{top:auto!important;bottom:var(--raise-bottom)!important}
.mapped .mapOwner .floorTask[data-raised=yes]{background:#392f22!important;border:1px solid #f5bd59!important}
.mapped .mapFloor:not(.mapOwner) .floorTask[data-raised=yes]{background:#302842!important;border:1px solid #a78bfa!important}
.mapped :is(.floorTask,.ahpc-branch,.mapPlan)[data-raised=yes] :is(strong,b,span){display:block!important;white-space:normal!important;overflow:visible!important;text-overflow:clip!important;overflow-wrap:anywhere!important;-webkit-line-clamp:unset!important;font-size:12px!important;line-height:1.3!important}
.mapped :is(.floorTask,.ahpc-branch,.mapPlan)[data-raised=yes] strong{font-size:13px!important}
.mapped :is(.floorTask,.ahpc-branch,.mapPlan)[data-raised=yes]:focus-visible{outline:2px solid #a4daf5;outline-offset:2px}
@media(prefers-reduced-motion:reduce){.mapped [data-raised=yes]{transition:none!important}}

/* Dense desktop map: actual vertical overlapping cards, safe visible peek. */
.mapped .mapScene[data-stacked=yes] .mapSide{gap:4px}
.mapped .mapScene[data-stacked=yes] .mapKids{gap:0}
.mapped .mapScene[data-stacked=yes] .mapKids>.mapNode+.mapNode{margin-top:-7px}
.mapped .mapScene[data-stacked=yes] .mapSide>.mapGroup+.mapGroup{margin-top:-6px}
.mapped .mapScene[data-stacked=yes] .mapNode{position:relative;isolation:auto}
.mapped .mapScene[data-stacked=yes] .mapNode+.mapNode{z-index:4}
.mapped .mapScene[data-stacked=yes] .mapNode:has(.mapAgents){margin-bottom:5px}
.mapped .mapScene[data-stacked=yes] .mapNode .ahpc-branch{border-radius:8px;box-shadow:0 -2px 7px #030d1d66}
.mapped .mapScene[data-stacked=yes] .mapGroup .mapHub{z-index:2}
.mapped .mapScene :is(.mapNode,.mapHub)[data-tile-raised=yes]{position:relative!important;transition:none!important;will-change:auto!important}
.mapped .mapScene .mapNode[data-tile-raised=yes]{padding-top:var(--raise-button-height);box-sizing:border-box}
.mapped .mapScene :is(.ahpc-branch,.mapPlan)[data-raised=yes][data-raise-scene=yes]{position:absolute!important;left:var(--raise-local-left)!important;top:var(--raise-local-top)!important;bottom:auto!important}
.mapped .mapScene :is(.ahpc-branch,.mapPlan)[data-raised=yes][data-raise-scene=yes][data-raise-anchor=bottom]{top:auto!important;bottom:var(--raise-local-bottom)!important}

/* Deferred access lives in an existing strip/overflow row, never another full row. */
.mapped .mapDeferredInline{flex:0 0 auto;max-width:44%;font:600 11px/1.25 system-ui;color:#a5b4c7;background:#152233;border:1px solid #8798ad55;border-radius:7px;padding:4px 7px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mapped .mapFloor .mapDeferredInline{order:4;margin-inline-start:auto;}
.mapped .mapDeferredInline:is(:hover,:focus-visible){border-color:#a9c6dd;background:#20344a;color:#e0ecf8}
.mapped .mapOverflow{display:flex;align-items:center;justify-content:center;gap:8px}
.mapped .mapOverflow .mapDeferredInline{max-width:44%}
.mapped .mapDeferredCorner{position:absolute;right:8px;bottom:4px;z-index:3;max-width:44%}
.mapped .mapDeferredCorner .mapDeferredInline{max-width:100%}
.mapped .mapScene[data-deferred-corner=yes]{padding-bottom:32px!important}
@media(max-width:680px){.mapped .mapDeferredInline{font-size:10px;padding:3px 5px}.mapped .mapDeferredCorner{bottom:4px;top:auto;right:5px}}
.mapListBody.deferredTree{gap:10px}
.deferredGroup{display:grid;gap:5px;min-width:0}
.deferredGroupHead{color:#a7bcd0;font:600 11px/1.3 system-ui;padding:2px 1px;letter-spacing:.01em}
.deferredChildren{display:grid;gap:5px;padding-left:12px;border-left:1px solid #6b829d88;margin-left:9px;min-width:0}
.deferredTree :is(.deferredGroup,.deferredChildren)>button{display:grid;grid-template-columns:90px minmax(0,1fr) auto;gap:8px;align-items:start;text-align:left;color:#e8f4ff;background:#172e44;border:1px solid #466a88;border-radius:8px;padding:8px;cursor:pointer;font:11px/1.4 system-ui}
.deferredTree .deferredChildren>button{background:#131f2e;border-color:#344b64}
.deferredTree :is(.deferredGroup,.deferredChildren)>button:is(:hover,:focus-visible):not(:disabled){border-color:#96ddff;background:#24425b}
.deferredTree :is(.deferredGroup,.deferredChildren)>button:disabled{opacity:.82;cursor:default}
@media(max-width:680px){.deferredTree :is(.deferredGroup,.deferredChildren)>button{grid-template-columns:75px minmax(0,1fr)}.deferredChildren{padding-left:7px;margin-left:4px}}

/* All visible dense mode: no overflow list; actual groups and exact links retained. */
.mapped .mapSide :is(.mapAgent,.mapRoleOrb){border:0!important;background:transparent!important;box-shadow:none!important;padding:1px 3px!important}
.mapped .mapSide :is(.mapAgent,.mapRoleOrb):is(:hover,:focus-visible){background:#ffffff08!important}
.mapped .mapScene[data-layout=micro] .mapSide{display:grid!important;grid-template-columns:repeat(var(--micro-cols),minmax(0,1fr));grid-auto-rows:var(--micro-height);gap:2px;align-content:center;justify-content:stretch;align-items:stretch;min-height:0;overflow:visible}
.mapped .mapScene[data-layout=micro] .mapSide :is(.mapGroup,.mapKids){display:contents!important}
.mapped .mapScene[data-layout=micro] .mapHub{display:block!important;min-width:0;min-height:0;position:relative;grid-row:auto!important;grid-column:auto!important}
.mapped .mapScene[data-layout=micro][data-micro-headers=yes] .mapHub{grid-column:1/-1!important;width:min(100%,160px);justify-self:start}
.mapped .mapScene[data-layout=micro][data-micro-headers=yes] .side0 .mapHub{justify-self:end}
.mapped .mapScene[data-layout=micro] .mapNode{margin:0!important;min-height:0;max-height:var(--micro-height);width:100%;position:relative;z-index:2;grid-row:auto!important;grid-column:auto!important}
.mapped .mapScene[data-layout=micro] :is(.mapNode .ahpc-branch,.mapPlan){height:var(--micro-height)!important;min-height:0!important;max-height:var(--micro-height)!important;width:100%;padding:2px 4px;border-radius:5px;gap:0;display:flex;align-items:center;overflow:hidden;font:600 10px/1.1 system-ui;white-space:nowrap;text-align:left;box-shadow:none!important}
.mapped .mapScene[data-layout=micro] .mapPlan{border-style:dashed;background:#172b3b}
.mapped .mapScene[data-layout=micro] .microCardLabel{display:flex;align-items:center;gap:1px;min-width:0;white-space:nowrap;font-size:10px;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.mapped .mapScene[data-layout=micro] .microId{flex:none;max-width:100%;white-space:nowrap}
.mapped .mapScene[data-layout=micro] .microStatus{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:400}
.mapped .mapScene[data-layout=micro] :is(.mapTitle,.mapNode .ahpc-branch>strong,.mapNote,.mapPlanRef,.mapAgents){display:none!important}
.mapped .mapScene[data-layout=micro] .mapNode[data-workflow=running] .ahpc-branch::after{display:none}
.mapped .mapScene[data-layout=micro] .mapNode[data-tile-raised=yes]{max-height:none;overflow:visible!important}
.mapped .mapScene[data-layout=micro] :is(.ahpc-branch,.mapPlan)[data-raised=yes]{height:auto!important;max-height:none!important;display:grid!important;min-height:0!important;gap:4px;padding:8px 11px!important}
.mapped .mapScene[data-layout=micro] :is(.ahpc-branch,.mapPlan)[data-raised=yes] :is(.mapTitle,strong,.mapNote,.mapPlanRef){display:block!important}
.mapped .mapScene[data-layout=micro] :is(.ahpc-branch,.mapPlan)[data-raised=yes] .microCardLabel{display:flex!important;white-space:normal!important;overflow:visible!important}
.mapped .mapScene[data-layout=micro] :is(.ahpc-branch,.mapPlan)[data-raised=yes] .microStatus{display:inline!important;white-space:normal!important}
.mapped .mapScene[data-layout=micro][data-narrow=yes]{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;grid-template-rows:minmax(0,1fr) auto!important;align-items:center;gap:4px;padding:3px 4px}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .mapSide{grid-row:2;gap:1px;align-self:start;grid-auto-rows:var(--micro-height)}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .side0{grid-column:1}.mapped .mapScene[data-layout=micro][data-narrow=yes] .side1{grid-column:2}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .ahpc-core{grid-column:1/-1;grid-row:1;order:0;width:clamp(62px,calc(var(--scene-height) - var(--micro-rows)*var(--micro-height) - var(--micro-rows)*1px - 65px),170px);max-width:170px;max-height:100%;justify-self:center;align-self:center;min-height:0}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .coreDotSlot:is([data-live=yes],[data-unconfirmed=yes]){min-height:43px;margin-top:0;padding-bottom:0}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .coreDotDock .dotLivingSphere{--dot-size:32px}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .dotUnconfirmedArt{width:32px;height:32px}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .whaleLivingSphere,.mapped .mapScene[data-layout=micro][data-narrow=yes] .whale-with-dot .whaleLivingSphere{width:35px}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .coreDotDock .agentCaption,.mapped .mapScene[data-layout=micro][data-narrow=yes] .coreWhaleDock .agentCaption{font-size:8px;max-height:23px;overflow:hidden}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .coreDotDock .agentCaption *, .mapped .mapScene[data-layout=micro][data-narrow=yes] .coreWhaleDock .agentCaption *{font-size:8px;line-height:1.1}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .mapCoreRoles{max-height:14px;overflow:hidden;margin-top:1px}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .aihub-brand{font-size:12px}
.mapped .mapScene[data-layout=micro][data-narrow=yes] :is(.mapNode .ahpc-branch,.mapPlan){font-size:8px;padding:1px 2px;border-radius:3px}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .microCardLabel{font-size:8px;gap:1px;max-width:100%}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .microStatus{font-size:0;display:block;width:4px;height:4px;border-radius:50%;background:currentColor;flex:none}
.mapped .mapScene[data-layout=micro][data-narrow=yes] :is(.mapNode .ahpc-branch,.mapPlan)[data-raised=yes] .microStatus{font-size:12px!important;width:auto;height:auto;background:none}
.mapped .mapScene[data-layout=micro][data-narrow=yes] :is(.mapNode .ahpc-branch,.mapPlan)[data-raised=yes]{padding:8px 11px!important}

.mapped .mapScene[data-layout=micro] .microCardLabel{font-size:9.5px;gap:1px}
.mapped .mapScene[data-layout=micro] .threads .beamEdge{opacity:.68}
.mapped .mapScene[data-layout=micro][data-narrow=yes] .microCardLabel{font-size:8px}
.mapped .mapScene[data-layout=micro][data-micro-pan=yes] .mapSide{max-height:100%;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin;align-content:start;touch-action:pan-y}
.mapped .mapScene[data-layout=micro][data-narrow=yes][data-micro-pan=yes]{grid-template-rows:minmax(72px,1fr) minmax(0,calc(100% - 78px))!important}
.mapped .mapScene[data-layout=micro][data-narrow=yes][data-micro-pan=yes] .mapSide{height:100%;max-height:100%}
`
const CSS = `
.ahpc{--ahpc-muted:#a9bbd7;--ahpc-blue:#8de0ff;--ahpc-line:#31466a;color:#edf5ff;background:#080e20;border:1px solid #2b3a5a;border-radius:16px;overflow:hidden;min-width:0;padding:clamp(12px,2vw,26px);font-size:14px;line-height:1.45}
.ahpc *{box-sizing:border-box}
.ahpc h2,.ahpc h3,.ahpc h4,.ahpc p{margin:0}
.ahpc-header{display:flex;justify-content:space-between;align-items:start;gap:12px;flex-wrap:wrap}
.ahpc-header h2{font-size:clamp(23px,3vw,34px);line-height:1.13;letter-spacing:-.025em}
.ahpc-header p{margin-top:5px;color:var(--ahpc-blue)}
.ahpc-sources{display:grid;gap:3px;color:var(--ahpc-muted);font-size:12px}
.ahpc-work{display:grid;grid-template-columns:minmax(0,1fr) minmax(290px,24%);gap:14px;margin-top:15px;align-items:stretch}
.ahpc-work[data-branches="0"]{grid-template-columns:minmax(0,1fr)}
.ahpc-scene{position:relative;isolation:isolate;min-width:0;display:grid;align-items:center;grid-template-columns:minmax(0,1fr) minmax(0,1.6fr) minmax(0,1fr);gap:clamp(10px,2.5vw,44px);padding:clamp(12px,2vw,26px);border:1px solid #263858;border-radius:14px;background:radial-gradient(ellipse at center,#24214b 0%,#111b39 35%,#0b1328 70%);overflow:hidden}
.ahpc-work[data-branches="0"] .ahpc-scene{grid-template-columns:minmax(0,1fr)}
.ahpc-core{position:relative;grid-column:2;grid-row:1;display:grid;justify-items:center;align-self:center;justify-self:center;width:min(100%,390px);min-width:0;z-index:1;pointer-events:none}
.ahpc-core-large{grid-column:1;width:min(100%,500px)}
.ahpc-core svg{display:block;width:100%;height:auto;filter:drop-shadow(0 0 20px #658cff73)}
.ahpc-orbit{fill:none;stroke:#7c86dc;stroke-opacity:.38;stroke-width:.65}
.ahpc-mesh{fill:none;stroke:#91adff;stroke-opacity:.39;stroke-width:.7}
.ahpc-bright{filter:drop-shadow(0 0 3px #a0e9ff)}
.ahpc-core-label{color:#e9f1ff;font-size:clamp(14px,1.5vw,20px);letter-spacing:.03em;margin-top:-8px;text-shadow:0 0 14px #a0a8ff}
.ahpc-wing{grid-row:1;grid-column:1;position:relative;min-width:0}
.ahpc-wing[data-side="1"]{grid-column:3}
.ahpc button{font:inherit;cursor:pointer;color:inherit}
.ahpc button:focus-visible{outline:2px solid #9decff;outline-offset:3px}
.ahpc-branch{position:relative;z-index:1;display:grid;gap:5px;text-align:left;width:100%;min-width:0;border:1px solid var(--ahpc-line);border-radius:11px;background:#141f38;padding:11px;overflow-wrap:anywhere}
.ahpc-branch:hover,.ahpc-branch[aria-pressed=true]{background:#202f53;border-color:#8cb7ff}
.ahpc-branch-id,.ahpc-run{font:12px/1.4 ui-monospace,Consolas,monospace;color:var(--ahpc-muted)}
.ahpc-branch-state{font-size:12px;color:var(--ahpc-muted)}
.ahpc-branch[data-status=active] .ahpc-branch-state{color:#a5eaff}
.ahpc-branch[data-status=returned] .ahpc-branch-state{color:#a3eac2}
.ahpc-branch:is([data-status=error],[data-status=launch_error],[data-status=blocked]) .ahpc-branch-state{color:#ffc4b6}
.ahpc-flow{position:absolute;top:50%;height:1px;left:100%;width:clamp(25px,9vw,145px);background:#5673a4;opacity:.52}
.ahpc-wing[data-side="1"] .ahpc-flow{left:auto;right:100%;transform:scaleX(-1)}
.ahpc-wing[data-status=active] .ahpc-flow{background:#70b8e0;opacity:.8}
.ahpc-wing[data-status=returned] .ahpc-flow{background:#64c698;opacity:.8}
.ahpc-wing[data-selected=true] .ahpc-flow{opacity:1}
.ahpc-wing[data-status=active] .ahpc-flow::after{content:"";position:absolute;inset:-1px 0;background:linear-gradient(90deg,transparent 5%,#9aedff 49%,transparent 85%);background-size:45% 100%;background-repeat:no-repeat;animation:ahpc-outgoing 2.8s linear infinite}
@keyframes ahpc-outgoing{from{background-position:160% 0}to{background-position:-75% 0}}
.ahpc-detail{min-width:0;padding:14px;border:1px solid var(--ahpc-line);border-radius:14px;background:#111b31;overflow-wrap:anywhere}
.ahpc-detail h3,.ahpc-extra h3{font-size:15px}
.ahpc-detail h4{font-size:13px}
.ahpc-detail dl{margin:12px 0;display:grid;grid-template-columns:minmax(96px,42%) minmax(0,1fr);gap:5px 9px;font-size:12px}
.ahpc-detail dt,.ahpc-timeline time{color:var(--ahpc-muted)}
.ahpc-detail dd{margin:0}
.ahpc-links{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px}
.ahpc-links button{border:1px solid #5d79a5;background:#1d2d4d;border-radius:6px;padding:4px 7px;font-size:12px}
.ahpc-links button:hover{background:#30486e}
.ahpc-timeline{margin:5px 0 0;padding-left:17px;font-size:12px}
.ahpc-extra{margin-top:14px}
.ahpc-extra-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:8px;margin-top:7px}
@media(max-width:1080px){.ahpc-work{grid-template-columns:minmax(0,1fr)}}
@media(max-width:680px){.ahpc-scene{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.ahpc-core{grid-column:1/-1;width:min(56%,260px)}.ahpc-core-large{width:min(100%,390px)}.ahpc-wing,.ahpc-wing[data-side="1"]{grid-row:2;grid-column:auto;align-self:stretch}.ahpc-wing button{height:100%}.ahpc-flow{display:none}.ahpc-branch{padding:8px}}

.ahpc-coverage{margin-top:10px!important;color:var(--ahpc-muted);font-size:12px}
.ahpc-scene{grid-template-columns:minmax(0,1fr) minmax(0,1.85fr) minmax(0,1fr);grid-template-rows:repeat(2,minmax(110px,auto));gap:12px 24px;min-height:360px}
.ahpc-work[data-branches="0"] .ahpc-scene{grid-template-rows:1fr;min-height:400px}
.ahpc-work[data-branches="1"] .ahpc-scene{grid-template-rows:1fr}
.ahpc-core{grid-row:1/-1;width:min(100%,390px)}
.ahpc-core-large{width:min(100%,500px)}
.ahpc-wing,.ahpc-wing[data-side="1"]{grid-column:1;grid-row:1}
.ahpc-wing[data-side="1"]{grid-row:2}
.ahpc-executor{grid-column:3;grid-row:1;position:relative;min-width:0}
.ahpc-executor[data-side="1"]{grid-row:2}
.ahpc-executor-card{position:relative;z-index:1;display:grid;gap:6px;text-align:left;width:100%;min-width:0;border:1px solid var(--ahpc-line);border-radius:11px;background:#141f38;padding:11px;overflow-wrap:anywhere}
.ahpc-executor-card:hover,.ahpc-executor-card[aria-pressed=true]{background:#202f53;border-color:#8cb7ff}
.ahpc-plan-title{font-size:12px;color:var(--ahpc-muted);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ahpc-result{color:#b4c4de;font-size:11px}
.ahpc-executor[data-status=returned] .ahpc-result{color:#a3eac2}
.ahpc-wing[data-side="1"] .ahpc-flow{left:100%;right:auto;transform:none}
.ahpc-executor .ahpc-flow{left:auto;right:100%;width:65px;background:#5673a4}
.ahpc-executor[data-status=active] .ahpc-flow{background:#70b8e0;opacity:1}
.ahpc-executor[data-status=active] .ahpc-flow::after{content:"";position:absolute;inset:-1px 0;background:linear-gradient(90deg,transparent 5%,#9aedff 49%,transparent 85%);background-size:45% 100%;background-repeat:no-repeat;animation:ahpc-outgoing 2.8s linear infinite reverse}
.ahpc-executor[data-status=returned] .ahpc-flow{background:#64c698;opacity:.8}
.ahpc-wing[data-status=active] .ahpc-flow::after{animation-direction:reverse}
.ahpc-wing[data-selected=false],.ahpc-executor[data-selected=false]{opacity:.8}
@media(max-width:680px){.ahpc-scene,.ahpc-work[data-branches="1"] .ahpc-scene{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-rows:auto auto auto;min-height:0;gap:8px}.ahpc-core{grid-column:1/-1;grid-row:1;width:min(76%,300px)}.ahpc-core-large{width:min(100%,390px)}.ahpc-wing,.ahpc-wing[data-side="1"]{grid-column:1;grid-row:2}.ahpc-executor,.ahpc-executor[data-side="1"]{grid-column:2;grid-row:2}.ahpc-wing[data-side="1"],.ahpc-executor[data-side="1"]{grid-row:3}.ahpc-executor-card{height:100%;padding:8px}.ahpc-flow{display:none}.ahpc-work[data-branches="0"] .ahpc-scene{min-height:280px}}
@media(prefers-reduced-motion:reduce){.ahpc .ahpc-flow::after{animation:none!important}}
`

// Plasma and branch connectors. No event producers or network calls.
if (typeof document !== "undefined" && document.getElementById("root")) {
;(()=>{
const mode=matchMedia('(prefers-reduced-motion: no-preference)')
let root,frame,canvas,broken=false
const css=document.createElement('style')
css.textContent=`
.ahpc-scene:has(canvas){background:radial-gradient(ellipse at 50% 45%,#123242 0%,#101b27 38%,#0b1019 76%)!important}
.ahpc-scene .ahpc-core:has(canvas){width:min(100%,485px)}
.ahpc-core:has(canvas) svg{display:none}
.ahpc-core>canvas{display:block;width:100%;aspect-ratio:21/16;filter:none}
.ahpc-core:has(canvas) .ahpc-core-label{margin-top:0;font-weight:550;letter-spacing:.06em}
`
document.head.append(css)
let dispose,resume,expiry
function stop(){
 clearTimeout(expiry)
 cancelAnimationFrame(frame)
 const old=canvas
 root=canvas=resume=null
 old?.remove()
 dispose?.()
 dispose=null
}
function sync(){
 const next=document.querySelector('.ahpc-core')
 if(!mode.matches||broken){stop();return}
 if(!next||document.hidden){
  if(root){
   cancelAnimationFrame(frame)
   root=null
   expiry=setTimeout(stop,10000)
  }
  return
 }
 if(next===root&&canvas?.parentNode===next)return
 clearTimeout(expiry)
 cancelAnimationFrame(frame)
 root=next
 if(canvas){root.prepend(canvas);resume();return}
 try{render()}catch(e){console.warn('WebGL',e);broken=true;stop()}
}
window.addEventListener('pagehide',stop)
window.addEventListener('pageshow',sync)
function render(){
 const c=canvas=document.createElement('canvas')
 c.width=420;c.height=320;c.setAttribute('aria-hidden','true')
 const g=c.getContext('webgl',{alpha:true,antialias:false,powerPreference:'low-power'})
 if(!g)throw Error('WebGL unavailable')
 c.addEventListener('webglcontextlost',()=>{if(canvas===c){broken=true;stop()}})
 const program=g.createProgram()
 const buffers=[],shaders=[]
 dispose=()=>{
  if(g.isContextLost())return
  g.useProgram(null)
  buffers.forEach(b=>g.deleteBuffer(b))
  shaders.forEach(s=>{if(g.getAttachedShaders(program)?.includes(s))g.detachShader(program,s);g.deleteShader(s)})
  g.deleteProgram(program)
  g.getExtension('WEBGL_lose_context')?.loseContext()
 }
 function shader(type,src){
  const s=g.createShader(type);shaders.push(s)
  g.shaderSource(s,src);g.compileShader(s)
  if(!g.getShaderParameter(s,g.COMPILE_STATUS))throw Error(g.getShaderInfoLog(s))
  g.attachShader(program,s)
 }
 shader(g.VERTEX_SHADER,`
 attribute vec3 pos,normal;
 uniform float layer,t,active,idle;
 varying vec3 p,info;
 mat2 rot(float a){return mat2(cos(a),sin(a),-sin(a),cos(a));}
 void main(){
  info=normal;
  if(layer==0.){p=pos*vec3(1.3125,1.,1.);gl_Position=vec4(pos,1.);gl_PointSize=1.;return;}
  p=pos;

   p.xy=rot(.07*t)*p.xy;
   p.xz=rot(.23*sin(.23*t))*p.xz;
   p+=.025*sin(6.*p.yzx+t*.46);
  float scale=(1.+.015*sin(t*1.3))/(1.-.21*p.z);
  vec2 drift=idle*vec2(.022*sin(t*.53),.028*sin(t*.71));
  gl_Position=vec4(p.xy*vec2(.7619,1.)*scale+drift,0.,1.);
  gl_PointSize=normal.x*scale*(layer==3.?4.5:1.);
 }`)
 shader(g.FRAGMENT_SHADER,`
 precision highp float;
 varying vec3 p,info;
 uniform float layer,t,active;
 float field(vec3 q){
  float f=0.;
  for(int i=0;i<5;i++){
   f+=abs(dot(sin(q),cos(q.zxy)))/exp2(float(i));
   q=vec3(.8*q.x-.6*q.y,.48*q.x+.64*q.y-.6*q.z,.36*q.x+.48*q.y+.8*q.z)*2.09+1.7;
  }
  return f;
 }
 void main(){
  float r=length(p.xy);
  float pulse=active*(.32+1.05*pow(.5+.5*cos(12.*r-4.*t),5.));
  if(layer==0.){
   vec3 col=vec3(.018,.043,.088)+vec3(.01,.085,.17)*exp(-3.*r*r);
   if(r<.96){
    float a=atan(p.y,p.x)-t*.07;
    float R=.525+smoothstep(.2,.52,r)*(.019*sin(5.*a+t*.41)+.013*cos(8.*a-.4*t));
    float d=r-R;
    float z=sqrt(max(.0,R*R-r*r));
    vec3 q=vec3(p.xy,z)*5.;
    q.xz=mat2(cos(t*.15),sin(t*.15),-sin(t*.15),cos(t*.15))*q.xz;
    q+=.64*sin(q.yzx*1.7+.34*t)+.19*cos(q.zxy*3.-.45*t);
    q+=.13*sin(q.zxy*6.+t*.4);
    float f=field(1.7*q+vec3(0.,0.,t*.15));
    float lace=pow(max(0.,1.-abs(f-1.04)),6.);
    float fire=exp(-abs(d+.025*(f-1.))*16.);
    float sun=(.045+.14*f+.73*lace)*(1.-smoothstep(-.05,.04,d));
    float power=sun+fire*(.42+lace)+1.12*exp(-22.*r*r)+.22*exp(-4.*r*r);
    power*=1.+.48*pulse;
    col+=vec3(.01,.42,.66)*power+vec3(.32,.53,.46)*power*power*power;
    col+=vec3(.85,.28,.045)*pow(max(0.,f-1.23),2.)*(fire+.34*sun);
    col+=vec3(.045,.31,.51)*exp(-abs(d)*8.)*(.3+lace);
    col=mix(1.-exp(-col*1.35),vec3(.018,.043,.088)+vec3(.01,.085,.17)*exp(-3.*r*r),smoothstep(.75,.955,r));
   }
   gl_FragColor=vec4(col,1.-smoothstep(.48,1.,length(p.xy*vec2(.762,1.))));return;
  }
  float depth=clamp(.65+p.z,.08,1.2);
  depth*=mix(.1,1.,smoothstep(.44,.56,r)+step(.48,p.z)*.35);
  float energy=depth*info.z*(1.+pulse);
  vec3 hue=vec3(.055,.69,1.);
  if(info.y>.5)hue=vec3(1.,.45,.11);
  if(layer==1.){gl_FragColor=vec4(hue,energy);return;}
  float dist=length(gl_PointCoord-.5)*2.;
  gl_FragColor=vec4(layer==2.?mix(hue,vec3(1.),.48):hue,energy*(layer==2.?1.-smoothstep(.12,1.,dist):.24*exp(-5.*dist*dist)));
 }`)
 g.linkProgram(program)
 if(!g.getProgramParameter(program,g.LINK_STATUS))throw Error(g.getProgramInfoLog(program))
 g.useProgram(program)
 const time=g.getUniformLocation(program,'t'),layer=g.getUniformLocation(program,'layer')
 const mesh=[-1,-1,0,0,0,0,3,-1,0,0,0,0,-1,3,0,0,0,0],lines=[],points=[]
 const {sin,cos,PI}=Math
 let seed=347
 const rnd=()=> (seed=seed*16807%2147483647)/2147483647
 for(let i=0;i<29;i++){
  const a=rnd()*6.28,b=.09+.44*rnd(),h=.09+.33*rnd(),z=rnd()-.5
  for(let j=0;j<23;j++){
   let last
   const w=rnd()-.5,hot=rnd()<.085?1:0
   for(let k=0;k<=44;k++){
    const t=k/44,l=sin(PI*t),v=a+b*cos(PI*t)+w*.175+.13*l*sin(5*t+a)
    const r=.46+(h+.16*w)*l+.022*sin(9*t+a+w)+.035*sin(v*7)
    const p=[r*cos(v),r*sin(v),z*.62+.11*sin(t*6+w)]
    if(last)lines.push(...last,0,hot,.1,...p,0,hot,.1)
    if(rnd()<.065)points.push(...p,1+3*rnd()**4,hot,.82)
    last=p
   }
  }
 }
 for(let i=0;i<1400;i++){
  const r=.5+.61*rnd()**3,a=rnd()*6.28
  points.push(r*cos(a),r*sin(a)*.86,rnd()-.5,1+4*rnd()**6,rnd()<.16?1:0,.27+rnd()*.6)
 }
 function batch(data,primitive){
  const buffer=g.createBuffer();buffers.push(buffer)
  g.bindBuffer(g.ARRAY_BUFFER,buffer);g.bufferData(g.ARRAY_BUFFER,new Float32Array(data),g.STATIC_DRAW)
  const count=data.length/6
  return l=>{
   g.uniform1f(layer,l);g.bindBuffer(g.ARRAY_BUFFER,buffer)
   for(const [name,offset] of [['pos',0],['normal',12]]){
    const id=attributes[offset?1:0];g.enableVertexAttribArray(id);g.vertexAttribPointer(id,3,g.FLOAT,false,24,offset)
   }
   g.drawArrays(primitive,0,count)
  }
 }
 const shell=batch(mesh,g.TRIANGLES),fiber=batch(lines,g.LINES),stars=batch(points,g.POINTS)
 g.enable(g.BLEND)
 const active=g.getUniformLocation(program,'active')
 const idle=g.getUniformLocation(program,'idle')
 const attributes=['pos','normal'].map(name=>g.getAttribLocation(program,name))
 const economy=navigator.hardwareConcurrency<4||navigator.connection?.saveData
 let last=0,elapsed=0,frameBudget=economy?1000/24:1000/30,slow=0,severe=0,quality=1
 let cssWidth=0
 const resize=new ResizeObserver(([entry])=>{cssWidth=entry.contentRect.width})
 resize.observe(c)
 const disposeGL=dispose
 dispose=()=>{resize.disconnect();disposeGL()}
 function draw(ms){
  frame=requestAnimationFrame(draw)
  const dt=last?ms-last:0
  if(dt&&dt<frameBudget-1)return
  slow=dt>frameBudget*1.8?slow+1:Math.max(0,slow-1)
  severe=dt>100?severe+1:0
  // Apply the existing low-resolution tier sooner when rendering actually stalls.
  if((slow>=12||severe>=3)&&quality===1){quality=.72;frameBudget=1000/24;severe=0}
  const dpr=Math.min(window.devicePixelRatio||1,economy?1:1.5)
  const width=Math.max(1,Math.round(Math.min(840,cssWidth*dpr)*quality))
  const height=Math.max(1,Math.round(width*16/21))
  if(cssWidth&&(width!==c.width||height!==c.height)){
   c.width=width;c.height=height;g.viewport(0,0,width,height)
  }
  const resting=root.classList.contains('ahpc-core-large')
  elapsed+=Math.min(100,dt)*(resting ? .62 : 1)
  g.uniform1f(active,root.classList.contains('ahpc-core-energized')?1:0)
  g.uniform1f(idle,resting?1:0)
  last=ms
  g.uniform1f(time,elapsed*.001)
  g.clear(g.COLOR_BUFFER_BIT|g.DEPTH_BUFFER_BIT)
  g.blendFunc(g.SRC_ALPHA,g.ONE_MINUS_SRC_ALPHA);shell(0)
  g.blendFuncSeparate(g.SRC_ALPHA,g.ONE,g.ONE,g.ONE_MINUS_SRC_ALPHA)
  fiber(1);stars(3);stars(2)
 }
 resume=()=>{last=slow=severe=0;draw(performance.now())}
 root.prepend(c);resume()
}
new MutationObserver(sync).observe(document.getElementById('root'),{childList:true,subtree:true})
mode.addEventListener('change',sync);document.addEventListener('visibilitychange',sync);sync()
})()







;(()=>{
 const style=document.createElement('style')
 style.textContent=` .ahpc .ahpc-scene{background:radial-gradient(ellipse at 50% 41%,#122f42,#0b1726 47%,#080f1c 88%)!important;border-color:#21415a}
.ahpc .ahpc-flow{display:none}
.ahpc .ahpc-wing,.ahpc .ahpc-executor{opacity:1!important;--strand:#65e7ff}
.ahpc [data-side="1"]{--strand:#abafff}
.ahpc :is(.ahpc-branch,.ahpc-executor-card,.ahpc-detail){
 --tone:var(--strand,#87bfe9);position:relative;min-width:0;overflow-wrap:anywhere;
 color:#edf7ff;background:radial-gradient(ellipse at 108% 50%,color-mix(in srgb,var(--tone) 11%,transparent),transparent 48%),linear-gradient(126deg,#162a41ed,#0c182bed 68%) padding-box;
 border:1px solid color-mix(in srgb,var(--tone) 37%,#152237);border-radius:18px 30px 30px 8px;
 padding:14px 18px;box-shadow:inset 0 1px 0 #defaff12,0 9px 25px #01091344;
 transition:border-color .2s,box-shadow .2s;line-height:1.4}
.ahpc .ahpc-executor-card{border-radius:30px 18px 8px 30px;padding-left:21px;background:radial-gradient(ellipse at -10% 50%,color-mix(in srgb,var(--tone) 13%,transparent),transparent 55%),linear-gradient(235deg,#182c42eb,#0b1729ee)}
.ahpc .ahpc-detail{border-radius:20px;background:linear-gradient(145deg,#11243a,#0b1526);padding:16px}
.ahpc .ahpc-links button{border-radius:14px;background:#15334b;border-color:#37647f;color:#e5f7ff}
.ahpc .ahpc-extra-grid .ahpc-branch{border-radius:16px 16px 16px 5px;border-color:#284763}
.ahpc .ahpc-branch-id,.ahpc .ahpc-executor-card>.ahpc-branch-state:first-child{font:600 12px/1.4 system-ui;letter-spacing:.04em;color:var(--tone)}
.ahpc .ahpc-branch-id:before,.ahpc .ahpc-executor-card>.ahpc-branch-state:first-child:before{content:"";display:inline-block;width:6px;height:6px;margin-right:8px;border:1px solid currentColor;transform:rotate(45deg);vertical-align:1px}
.ahpc button:is(.ahpc-branch,.ahpc-executor-card)>strong{color:#f5faff;line-height:1.35;white-space:normal;overflow-wrap:anywhere;display:block;overflow:visible;max-height:none}
.ahpc .ahpc-plan-title,.ahpc .ahpc-run{color:#afc9df}
.ahpc .ahpc-branch-state,.ahpc .ahpc-result{color:#c2d5eb}
.ahpc button:is(.ahpc-branch,.ahpc-executor-card):is(:hover,[aria-pressed=true]){border-color:var(--tone);box-shadow:inset 0 0 25px color-mix(in srgb,var(--tone) 10%,transparent),0 0 17px color-mix(in srgb,var(--tone) 13%,transparent)}
.ahpc button:focus-visible{outline:2px solid white;outline-offset:3px}
.ahpc button:is([data-status=unknown],[data-status=stale]) :is(.ahpc-result,.ahpc-branch-state:last-of-type),.ahpc button[data-status=stale] .ahpc-branch-state{color:#ffd598}
.ahpc button[data-status=active] :is(.ahpc-branch-state,.ahpc-result){color:#7affde;font-weight:600}
.ahpc button[data-status=active] :is(.ahpc-branch-id,.ahpc-branch-state:first-child):before{border-radius:50%;background:#78ffe4;color:#78ffe4;box-shadow:0 0 10px #64ffdc}
 .ahpc .threads{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:0;overflow:hidden}
.threads .beamGlow{opacity:.15;stroke-width:8;stroke-linecap:round}
.threads .beamMain{opacity:.74;stroke-width:2.1;stroke-linecap:round}
.threads .beamFine{opacity:.32;stroke-width:.7;stroke-linecap:round}
.threads .beamEdge[data-dim=yes] .beamGlow{opacity:.065;stroke-width:5}
.threads .beamEdge[data-dim=yes] .beamMain{opacity:.45;stroke-width:1.5}
.threads .beamEdge[data-dim=yes] .beamFine{opacity:.16}
.threads .signalTrail{stroke-dasharray:16 84;animation:travel 2.4s linear infinite;stroke-linecap:round;opacity:.50}
.threads .signal{stroke-dasharray:7 93;animation:travel 2.4s linear infinite;stroke-linecap:round;filter:brightness(1.85) drop-shadow(0 0 4px #b1f9ff)}
.threads .beamEdge[data-enter=yes] .beamLine{stroke-dasharray:100 100;animation:beam-grow 940ms cubic-bezier(.17,.71,.26,1) both}
.threads .beamEdge[data-enter=yes] :is(.signal,.signalTrail){opacity:0;animation:none}
 .threads .beamEdge[data-dot-staged=yes] :is(.signal,.signalTrail){opacity:0!important;animation:none!important}
 .threads .beamEdge[data-dot-staged=yes] .beamMain{opacity:.25}
 .mapNode[data-dot-stage=waiting] .ahpc-branch::after{animation:none!important;opacity:0!important}
 .mapNode[data-dot-stage=waiting] .mapNote{opacity:.68}
 @media(prefers-reduced-motion:reduce){.threads .beamEdge[data-dot-staged=yes] :is(.signal,.signalTrail){opacity:1!important}.mapNode[data-dot-stage=waiting] .mapNote{opacity:1}}
.threads .beamEdge[data-leave=yes]{animation:beam-return 900ms ease-in both}
 .threads .beamEdge[data-neural-return=yes]{animation:none}
 .threads .beamEdge[data-neural-return=yes] .beamLine{stroke-dasharray:100 100;animation:neural-tether-retract var(--neural-pull-ms,720ms) 250ms linear both}
 @keyframes neural-tether-retract{0%{stroke-dashoffset:0;opacity:.84}80%{opacity:.78}100%{stroke-dashoffset:100;opacity:0}}
 .threads .beamEdge[data-dim=no]:not([data-enter=yes]):not([data-leave=yes]) .beamFine{stroke-dasharray:1.3 5.7;stroke-width:1.25;opacity:.57}
 .threads .beamEdge[data-dim=no] .beamGlow{stroke-width:9.2;opacity:.20}
 .threads .beamEdge[data-dim=no] .beamMain{stroke-width:2.3;opacity:.88}
.threads .beamEdge[data-leave=yes] :is(.signal,.signalTrail){display:none}
 .threads .beamEdge:is([data-dot-edge=yes],[data-deepseek-edge=yes])[data-enter=yes] .beamLine{animation:beam-grow 620ms 700ms cubic-bezier(.17,.71,.26,1) both}
 .threads .beamEdge[data-dot-edge=yes][data-enter=yes][data-dot-cycle=alt] .beamLine{animation-name:dot-beam-grow-alt}
 @keyframes dot-beam-grow-alt{0%{stroke-dashoffset:100}100%{stroke-dashoffset:0}}
 .threads .beamEdge[data-dot-edge=yes][data-leave=yes]{animation:beam-return 340ms ease-in both}
 .threads .beamEdge[data-dot-edge=yes][data-leave=yes] .beamLine{stroke-dasharray:100 100;animation:dot-beam-return 340ms ease-in both}
 @keyframes dot-beam-return{from{stroke-dashoffset:0}to{stroke-dashoffset:-100;opacity:0}}
@keyframes beam-grow{0%{stroke-dashoffset:100}100%{stroke-dashoffset:0}}
@keyframes beam-return{from{opacity:1}to{opacity:0}}
@keyframes travel{from{stroke-dashoffset:10}to{stroke-dashoffset:-90}}
 .mapped .mapFloor{flex:0 0 auto;position:relative;display:flex;align-items:center;gap:8px 14px;flex-wrap:wrap;min-width:0;margin:0 12px 8px;padding:8px 0;border-top:1px solid #a78bfa48;border-bottom:1px solid #a78bfa20}
 .mapped .mapFloor h3{flex:0 0 auto;min-width:115px;font:600 13px/1.4 system-ui;color:#a78bfa;margin:0}
 .mapped .mapFloor h3::before{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:#a78bfa;margin:0 7px 2px 0}
 .mapped .mapFloor h3 small{display:block;color:#b6afcb;font:400 11px/1.4 system-ui;margin-left:13px}
 .mapped .mapFloorList{order:1;flex:0 1 280px;display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}
 .mapped .mapFloorList:has(.floorCard:nth-child(2)){flex-basis:568px}
 .mapped .mapFloor .floorCard{display:block;min-width:0;width:min(100%,280px);max-width:280px;flex:1 1 200px;border:1px solid #a78bfa48;border-left:2px solid #a78bfa;border-radius:9px;padding:0!important;scale:1;background:#ffffff04;box-shadow:none;transition:none}
 .mapped .mapFloor .floorTask{display:grid;gap:2px;min-width:0;width:100%;text-align:left;font:500 12px/1.3 system-ui;border:0;border-radius:7px;color:#e7edf7;background:transparent;cursor:pointer;padding:6px 8px;overflow:hidden}
 .mapped .mapFloor .floorTask span{color:#c4b5fd;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 .mapped .mapFloor .floorTask strong{font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 .mapped .mapFloor :is(.floorTask,.floorMore):hover{background:#a78bfa1a}
 .mapped .mapFloor :is(.floorTask,.floorMore):focus-visible{outline:2px solid #a78bfa;outline-offset:2px}
 .mapped .mapFloor .floorMore{order:2;flex:0 0 auto;color:#c4b5fd;background:transparent;border:1px solid #a78bfa66;border-radius:7px;font:500 12px/1.4 system-ui;padding:6px 9px;cursor:pointer}
 .mapped .mapFloor[data-expanded=yes] .mapFloorList{flex:1 1 100%;order:1}
 .mapped .mapFloor[data-expanded=yes] .floorMore{order:0;margin-left:0}
 .mapped .mapFloor .floorSnapshot{order:3;font:11px/1.4 system-ui;color:#b0bac8}
 .mapped .mapFloor [data-workflow=unknown]{opacity:.8}
 .mapped .mapFloor[data-snapshot-known=no] :is(h3,.floorTask span,.floorMore){color:#b0bac8!important}
 .mapped .mapFloor[data-snapshot-known=no] h3::before{background:#b0bac8!important}
 .mapped .mapFloor[data-snapshot-known=no] :is(.floorCard,.floorMore){border-color:#8798ad66!important}

 @media(max-width:680px){.mapped .mapFloor{gap:6px;margin:0 8px 6px;padding:6px 0}.mapped .mapFloor h3{min-width:0;flex:1 0 100%}.mapped .mapFloorList,.mapped .mapFloorList:has(.floorCard:nth-child(2)){flex:1 1 160px}.mapped .mapFloor .floorCard{width:auto;flex:1 1 160px}.mapped .mapFloor[data-expanded=yes] .floorCard{max-width:none}}
 @media(prefers-reduced-motion:reduce){.mapped .mapFloor .floorCard{transition:none!important}}
 .mapped .mapOwner.mapFloor{margin:8px 12px 0;border-top:1px solid transparent;border-bottom:1px solid #f5bd5948}
 .mapped .mapOwner h3,.mapped .mapOwner .floorTask span{color:#f5bd59}
 .mapped .mapOwner h3::before{background:#f5bd59}
 .mapped .mapOwner .floorCard{border-color:#f5bd5948;border-left-color:#f5bd59}
 .mapped .mapOwner .floorMore{color:#f5bd59;border-color:#f5bd5966}
 .mapped .mapOwner :is(.floorTask,.floorMore):hover{background:#f5bd591a}
 .mapped .mapOwner :is(.floorTask,.floorMore):focus-visible{outline-color:#f5bd59}
 @media(max-width:680px){.mapped .mapOwner.mapFloor{margin:6px 8px 0}}
 .mapped .mapDeferred{flex:0 0 auto;margin:0 14px 10px;border-top:1px solid #8798ad3b;color:#a5b4c7;padding:7px 10px;font:12px/1.4 system-ui}
 .mapped .mapDeferred summary{cursor:pointer;font-weight:600;color:#a5b4c7}
 .mapped .mapDeferredGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,200px),1fr));gap:7px;margin-top:7px}
 .mapped .mapDeferredGrid button{display:grid;gap:3px;min-width:0;text-align:left;padding:7px 9px;color:#e1e7ef;background:#151e2d;border:1px solid #8798ad77;border-radius:8px;cursor:pointer}
 .mapped .mapDeferredGrid button span{color:#a5b4c7;font-size:11px}
 .mapped .mapDeferredGrid button strong{font-size:12px;overflow-wrap:anywhere}
 .mapped .mapDeferredGrid button:is(:hover,:focus-visible){border-color:#8798ad;background:#1b293a}
 .mapped .mapPlanRef{font:11px/1.4 system-ui;color:#b9c7da}
 .mapped :is(.mapNode[data-workflow=running] .ahpc-branch,.mapPlan[data-workflow=running]){--tone:#51e59a;--strand:#51e59a;border-color:#51e59a88}
 .mapped :is(.mapNode[data-workflow=running] .ahpc-branch-id,.mapPlan[data-workflow=running] b){color:#51e59a}
 .mapped .mapOwner :is(h3,.ownerTask span){color:#f5bd59}
 .mapped .mapOwner .mapNode{border-left-color:#f5bd59}
 .mapped .mapOwner h3::before{background:#f5bd59}
 .map-motion-paused .agentPlasma,.map-motion-paused .agentPlasma i,.map-motion-paused .threads :is(.signal,.signalTrail){animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){.threads .signal,.threads .signalTrail,.threads .beamLine,.threads .beamEdge{animation:none!important}.ahpc button{transition:none!important}}
@media(max-width:680px){.ahpc .ahpc-work .ahpc-scene{column-gap:28px;row-gap:16px;padding:10px 8px}.ahpc .ahpc-scene :is(.ahpc-branch,.ahpc-executor-card){border-radius:14px;padding:10px 9px}.ahpc .ahpc-core-label{background:#0c1827;position:relative;z-index:4}.ahpc .ahpc-branch-id{font-size:11px}}`
 document.head.append(style)
 const ns='http://www.w3.org/2000/svg'
 const motion=matchMedia('(prefers-reduced-motion: reduce)')
 let scene,svg,defs,frame=0,followUntil=0,serial=0,initialized=false,wasReady=false,lastLayout=''
 const edges=new Map(),observed=new Set()
 const queue=()=>{if(!frame&&!document.hidden)frame=requestAnimationFrame(draw)}
 const watch=new ResizeObserver(queue)
 const el=(name,attrs,parent)=>{const e=document.createElementNS(ns,name);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);parent?.append(e);return e}
 const observe=e=>{if(!observed.has(e)){observed.add(e);watch.observe(e)}}
 const stopEdge=e=>{clearTimeout(e.timer);e.pulse.style.display='none';e.trail.style.display='none';e.group.remove();e.gradient.remove()}
 function reset(){
   watch.disconnect();observed.clear()
   for(const e of edges.values())stopEdge(e)
   edges.clear();svg?.remove();svg=defs=null;initialized=false;wasReady=false;lastLayout=''
 }
 function draw(ms){
   frame=0
   const current=document.querySelector('.mapScene')
   if(scene!==current){reset();scene=current}
   if(!scene||document.hidden)return
   const box=scene.getBoundingClientRect(),small=scene.dataset.layout==='narrow'||scene.dataset.narrow==='yes'
   if(!box.width||!box.height)return
   const core=scene.querySelector('.ahpc-core canvas')||scene.querySelector('.ahpc-core > svg')||scene.querySelector('.ahpc-core svg')
   if(!core)return
   const rect=e=>{observe(e);const b=e.getBoundingClientRect();return{x:b.x-box.x-1,y:b.y-box.y-1,w:b.width,h:b.height}}
   const c=rect(core);observe(scene)
   for(const node of observed)if(!scene.contains(node)&&node!==scene){watch.unobserve(node);observed.delete(node)}
   if(!svg){svg=el('svg',{class:'threads','aria-hidden':'true',focusable:'false'},scene);defs=el('defs',{},svg)}
   const links=new Map()
   const planEls=[...scene.querySelectorAll('.mapGroup .mapPlan[data-plan]')]
   const globalPlans=new Map(planEls.map(e=>[e.dataset.plan,rect(e)]))
   const dotPlans=new Set(planEls.filter(e=>e.dataset.dotPlan==='yes'&&e.dataset.state!=='event-wait').map(e=>e.dataset.plan))
   const rolePlans=new Set(planEls.filter(e=>e.dataset.rolePlan==='yes'&&e.dataset.state!=='event-wait').map(e=>e.dataset.plan))
   const dock=scene.querySelector('.coreDotDock')
   if(dock){
     const orb=dock.querySelector?.('.dotLivingSphere')
     const r=rect(orb||dock)
     const slot=dock.closest?.('.coreDotSlot')
      const streams=dock.dataset.dotStreams?.split(',').filter(Boolean)||[]
      const lanes=orchestratorLanes(streams,'dot:core')
      const streamEpochs=new Map((dock.dataset.dotStreamEpochs||'').split(',').filter(Boolean).map(x=>x.split(':')))
      if(r.w&&r.h)for(const [i,lane] of lanes.entries()){
        const spread=lanes.length>1?(i-(lanes.length-1)/2)*Math.min(13,105/lanes.length):0
        const epoch=lane.root?slot?.dataset.dotEpoch:streamEpochs.get(lane.taskId)
        // Modern flow without a projected current public-identity epoch is not evidence.
        if(!lane.root&&!epoch)continue
        links.set(lane.id,{a:[r.x+r.w/2+spread*.45,r.y+r.h*(orb?.nodeType===1?.83:1)],b:[c.x+c.w/2+spread,c.y+c.h*.34],side:1,kind:1,dim:false,small:false,lane:0,dot:true,source:false,born:!!slot?.classList.contains?.('dotBorn'),epoch,root:lane.root,routeKey:lane.taskId})
      }
   }
   const whales=scene.querySelector('.coreWhaleDock[data-direct-deepseek=yes]')
    const blueTasks=new Set(scene.dataset.motionReady==='yes'?(whales?.dataset.whaleTaskIds||'').split(',').filter(id=>TASK_ID.test(id)):[])
   if(whales){
     const wr=rect(whales.querySelector('.whaleLivingSphere')||whales)
     const lanes=orchestratorLanes([...blueTasks],'deepseek:core')
     if(wr.w&&wr.h)for(const [i,lane] of lanes.entries()){
       const spread=(i-(lanes.length-1)/2)*Math.min(12,100/lanes.length)
       links.set(lane.id,{a:[wr.x+wr.w/2+spread*.45,wr.y+wr.h*.72],b:[c.x+c.w/2+spread,c.y+c.h*.32],side:1,kind:1,dim:false,small:false,lane:0,whale:true,source:false,root:lane.root,routeKey:lane.taskId,born:whales.dataset.whaleBorn==='yes'})
     }
   }
   const quiet=scene.querySelector('.dotUnconfirmed[data-last-dot-tasks]')
   if(quiet){const r=rect(quiet.querySelector?.('.dotUnconfirmedArt')||quiet);if(r.w&&r.h)links.set('dot:last:core',{a:[r.x+r.w/2,r.y+r.h*.86],b:[c.x+c.w/2,c.y+c.h*.34],side:1,kind:0,dim:true,small:false,lane:0,quietDot:true,source:false})}
   const signal=e=>['active','running','checking'].includes(e.dataset.state)?1:['returned','completed','result_ready'].includes(e.dataset.state)?-1:0
    const observedDot=k=>k.dataset.dotTask==='yes'&&k.dataset.state!=='wait'
    const observedRole=k=>k.dataset.roleTask==='yes'&&k.dataset.state!=='wait'
    const actualOwn=k=>signal(k)===1&&(observedDot(k)||observedRole(k))&&k.dataset.providerActive!=='yes'?0:signal(k)
    const exactDotPlan=(k,id)=>observedDot(k)&&dotPlans.has(id)&&(k.dataset.dotPlans===undefined||k.dataset.dotPlans.split(',').includes(id))
    const exactRolePlan=(k,id)=>observedRole(k)&&rolePlans.has(id)&&(k.dataset.rolePlans||'').split(',').includes(id)
    const mapKids=[...scene.querySelectorAll('.mapGroup .mapNode[data-id]')],contributorsByPlan=new Map()
     const runningPlans=new Set(mapKids.filter(k=>k.dataset.cardRunning==='yes').flatMap(k=>(k.dataset.plans||'').split(',').filter(Boolean)))
    for(const k of mapKids){
      if(k.dataset.state==='wait')continue
      const own=actualOwn(k)!==0
      for(const id of new Set((k.dataset.plans||'').split(','))){
        if(!id||!(own||exactDotPlan(k,id)||exactRolePlan(k,id)))continue
        if(!contributorsByPlan.has(id))contributorsByPlan.set(id,[])
        contributorsByPlan.get(id).push(k)
      }
    }
   for(const group of scene.querySelectorAll('.mapGroup')){
     const side=group.closest('.side0')?-1:1
     // Originate within the plasma; gradient fades the innermost segment,
     // and the actual canvas/SVG is layered above the physical ray.
     const from=[c.x+c.w*(small?.5+side*.15:.5+side*.11),c.y+c.h*.49]
     const connect=(id,a,b,kind,dim,inside,source,dotRoute,targetId,parentId,cardFlow=false,deepSeek=false)=>{
       if(!b||!b.w||!b.h)return
       const end=[b.x+(small?(side>0?b.w:0):side<0?b.w:0),b.y+b.h/2]
       const lane=small?(side>0?Math.min(box.width-6,b.x+b.w+7):Math.max(6,b.x-7)):inside?Math.max(6,b.x-13):12+(side+1)*4
       links.set(id,{a,b:end,side,kind,dim,small,lane,source,dotRoute,targetId,parentId,cardFlow,deepSeek:deepSeek&&!dim&&kind===1})
     }
     for(const node of group.querySelectorAll('.mapPlan[data-plan]')){
       const id=node.dataset.plan
       const live=node.dataset.state==='active'||dotPlans.has(id)||rolePlans.has(id)
       const contributors=contributorsByPlan.get(id)||[]
        const soleDot=node.dataset.planOverflow!=='yes'&&dotPlans.has(id)&&!rolePlans.has(id)&&contributors.length>0&&contributors.every(k=>
          actualOwn(k)===0&&exactDotPlan(k,id)&&!exactRolePlan(k,id))
        const soleDeepSeek=node.dataset.planOverflow!=='yes'&&contributors.length>0&&contributors.every(k=>blueTasks.has(k.dataset.id)&&!observedDot(k)&&!observedRole(k))&&!dotPlans.has(id)&&!rolePlans.has(id)&&!mapKids.some(k=>k.dataset.cardRunning==='yes'&&(k.dataset.plans||'').split(',').includes(id)&&!blueTasks.has(k.dataset.id))
         connect('core:'+id,from,globalPlans.get(id),live?1:0,!live,false,true,soleDot?contributors.map(k=>k.dataset.id):null,id,undefined,runningPlans.has(id)&&node.dataset.state!=='event-wait',soleDeepSeek)
     }
     for(const kid of group.querySelectorAll('.mapNode[data-id]')){
       const branch=kid.querySelector('.ahpc-branch');if(!branch)continue
       const b=rect(branch),id=kid.dataset.id
       const related=(kid.dataset.plans||'').split(',').filter(id=>globalPlans.has(id))
       const own=actualOwn(kid),dot=observedDot(kid),role=observedRole(kid)
        const dotEligible=pid=>exactDotPlan(kid,pid)
        const roleEligible=pid=>exactRolePlan(kid,pid)
        const dotRoute=dot&&!role&&kid.dataset.providerActive!=='yes'?id:null
        const blue=blueTasks.has(id)&&!dot&&!role
         if(!related.length)connect('core:'+id,from,b,own||(dot||role?1:0),!(own||dot||role),false,true,dotRoute,id,undefined,kid.dataset.cardRunning==='yes',blue)
       for(const pid of related){
         const q=globalPlans.get(pid),linked=own||(dotEligible(pid)||roleEligible(pid)?1:0)
         connect(pid+':'+id,[q.x+(small?12:side<0?0:q.w),q.y+(small?q.h:q.h/2)],b,linked,!linked,true,false,dotEligible(pid)&&!roleEligible(pid)&&!own?id:null,id,pid,kid.dataset.cardRunning==='yes'&&!planEls.some(e=>e.dataset.plan===pid&&e.dataset.state==='event-wait'),blue)
       }
       // When an explicit event-wait plan is the only route, the observed
       // Dot task receives its own coordinator ray; the waiting plan stays dim.
       if((dot||role)&&related.length&&!related.some(pid=>dotEligible(pid)||roleEligible(pid))&&!own)connect('core:observed-role-task:'+id,from,b,1,false,false,true,dotRoute,id)
     }
   }
   const ready=scene.dataset.motionReady==='yes'
   const dotReady=scene.dataset.dotObservation===undefined?ready:scene.dataset.dotObservation==='active'
   const layout=[scene.dataset.layout,scene.dataset.narrow,scene.dataset.stacked,scene.dataset.capacity].join(':');const animate=initialized&&wasReady&&ready&&!motion.matches&&lastLayout===layout;lastLayout=layout
   const delta=connectorDelta(edges,links,animate)
   const entering=new Set(delta.added),leaving=new Set(delta.removed)
    const floorIds=new Set((scene.dataset.waitingIds||'').split(',').filter(Boolean))
    for(const [id,e] of edges)if(floorIds.has(e.targetId))leaving.delete(id)
    const dotEdge=id=>id==='dot:core'||id.startsWith('dot:core:')
    const dotProof=new Map((scene.dataset.dotProof||'').split(',').filter(Boolean).map(x=>x.split(':')))
    const ended=(id,e)=>id==='dot:core'?['terminal','expired'].includes(scene.dataset.dotObservation):
      ['terminal','expired'].includes(dotProof.get(e.dotEpoch))
    for(const [id,e] of edges)if(!links.has(id)&&dotEdge(id)&&ended(id,e)&&initialized&&!motion.matches)leaving.add(id)
    for(const [id,e] of edges)if(!links.has(id)&&(!e.leaving||(!animate&&!(dotEdge(id)&&ended(id,e)&&initialized&&!motion.matches))||dotEdge(id)&&!ended(id,e))){
      if(!leaving.has(id)||(dotEdge(id)&&!ended(id,e))){stopEdge(e);edges.delete(id);continue}
     clearTimeout(e.timer);e.leaving=true;e.pulse.style.display='none';e.trail.style.display='none';e.pulseKey='off';e.group.removeAttribute('data-enter');e.group.setAttribute('data-leave','yes')
      const endpoint=e.targetId,verified=endpoint&&[...document.querySelectorAll?.('.mapDissolve[data-return-id]')||[]].find(g=>g.dataset.returnId===endpoint&&g.dataset.returnToCore==='yes')
      if(verified){e.group.setAttribute('data-neural-return','yes');e.group.style.setProperty?.('--neural-pull-ms',(Number(verified.dataset.pullMs)||720)+'ms')}else e.group.removeAttribute('data-neural-return')
      e.timer=setTimeout(()=>{if(edges.get(id)===e&&e.leaving){stopEdge(e);edges.delete(id)}},id.startsWith('dot:core:')?350:id==='dot:core'?350:verified?1300:910)
   }
   let live=0
    const staged=new Set(),whaleStaged=new Set()
    const enter=(e,ms,dot)=>{e.group.setAttribute('data-enter','yes');if(dot){e.revealUntil=ms+1330;e.group.dataset.revealUntil=String(e.revealUntil)}clearTimeout(e.timer);e.timer=setTimeout(()=>{e.group.removeAttribute('data-enter');delete e.group.dataset.revealUntil;e.revealUntil=0;e.timer=null;queue()},dot?1330:950)}
    for(const [id,l] of links){
     let e=edges.get(id)
     const dotAnimate=(l.dot?dotReady:l.whale?!!whales:false)&&initialized&&!motion.matches
     const actualBirth=(l.dot?dotReady:l.whale?!!whales:false)&&l.born&&!motion.matches
     if(!e){
       const gid='mapRay'+(++serial),gradient=el('linearGradient',{id:gid,gradientUnits:'userSpaceOnUse'},defs)
       const stops=[el('stop',{offset:'0%'},gradient),el('stop',{offset:'32%'},gradient),el('stop',{offset:'100%'},gradient)]
       const group=el('g',{class:'beamEdge'},svg)
        if(l.dot)group.setAttribute('data-dot-edge','yes');if(l.whale)group.setAttribute('data-deepseek-edge','yes');if(l.root)group.setAttribute('data-orchestrator-root',l.dot?'dot':'deepseek');if(l.quietDot)group.setAttribute('data-last-dot-edge','yes');if(l.targetId)group.setAttribute('data-edge-target',l.targetId);if(l.parentId)group.setAttribute('data-edge-parent',l.parentId)
       const layers=['beamGlow','beamMain','beamFine'].map(cls=>el('path',{class:'beamLine '+cls,fill:'none',stroke:'url(#'+gid+')',pathLength:'100'},group))
       const trail=el('path',{fill:'none',class:'signalTrail',stroke:'url(#'+gid+')','stroke-width':'8',pathLength:'100'},group)
       const pulse=el('path',{fill:'none',class:'signal',stroke:'url(#'+gid+')','stroke-width':'3.8',pathLength:'100'},group)
       e={group,gradient,stops,layers,pulse,trail,dotEpoch:l.epoch};edges.set(id,e)
       if(entering.has(id)||actualBirth||dotAnimate&&(l.dot||l.whale)){
         enter(e,ms,l.dot||l.whale)
       }
     }
     if(e.leaving){clearTimeout(e.timer);e.leaving=false;e.group.removeAttribute('data-leave');e.group.removeAttribute('data-neural-return');if(l.dot&&(animate||dotAnimate)){enter(e,ms,true)}}
      if(l.dot&&(actualBirth||(animate||dotAnimate)&&id.startsWith('dot:core:'))&&e.dotEpoch!==l.epoch){clearTimeout(e.timer);e.dotCycle=!e.dotCycle;e.group.setAttribute('data-dot-cycle',e.dotCycle?'alt':'base');enter(e,ms,true)}
     if(l.dot)e.dotEpoch=l.epoch
      e.targetId=l.targetId
     if(!animate&&!actualBirth&&!dotAnimate){clearTimeout(e.timer);e.revealUntil=0;e.group.removeAttribute('data-enter');delete e.group.dataset.revealUntil}
      if(l.dot&&l.routeKey&&!motion.matches&&e.revealUntil>ms)staged.add(l.routeKey)
      if(l.whale&&l.routeKey&&!motion.matches&&e.revealUntil>ms)whaleStaged.add(l.routeKey)
      const whaleRoute=l.deepSeek&&(TASK_ID.test(l.targetId||'')?whaleStaged.has(l.targetId):((contributorsByPlan.get(l.targetId)||[]).some(k=>whaleStaged.has(k.dataset.id))))
      const isStaged=Boolean(whaleRoute||l.dotRoute&&(Array.isArray(l.dotRoute)?l.dotRoute.length>0&&l.dotRoute.every(key=>staged.has(key)):staged.has(l.dotRoute)))
     if(e.staged!==isStaged){e.staged=isStaged;if(isStaged)e.group.setAttribute('data-dot-staged','yes');else e.group.removeAttribute('data-dot-staged')}
           const cardFlow=ready&&l.cardFlow&&l.kind===0
      if(e.cardFlow!==cardFlow){
        e.cardFlow=cardFlow
        if(cardFlow)e.group.setAttribute('data-card-flow','yes')
        else e.group.removeAttribute('data-card-flow')
      }
      const hue=l.dot?'#93f0cd':l.whale||l.deepSeek?'#70ccff':l.dim?'#9889d6':WORKFLOW_PALETTE.running
       if(l.deepSeek)e.group.setAttribute('data-deepseek-task-edge','yes');else e.group.removeAttribute('data-deepseek-task-edge')
     if(e.dim!==l.dim){e.dim=l.dim;e.group.setAttribute('data-dim',l.dim?'yes':'no')}
     const d=l.dot||l.quietDot||l.whale?dotBeamPath(l.a,l.b):connectorPath(l.a,l.b,l.side,l.small,l.lane)
     const coords={x1:l.a[0],y1:l.a[1],x2:l.b[0],y2:l.b[1]}
     const key=JSON.stringify([d,hue,l.source,l.dot,coords])
     if(e.key!==key){
       e.key=key;for(const [k,v] of Object.entries(coords))e.gradient.setAttribute(k,v)
       e.stops.forEach((st,i)=>{st.setAttribute('stop-color',hue);st.setAttribute('stop-opacity',(i===0&&(l.source||l.dot)||i===2&&l.dot)?'0':i===1?'0.92':'1')})
       for(const path of [...e.layers,e.trail,e.pulse])path.setAttribute('d',d)
     }
     // Only an observed execution produces travelling light; no pulse on waits.
     const visible=l.kind!==0&&(l.dot?dotReady:l.whale?!!whales:ready)&&!l.dim&&live++<16
     const pulseKey=visible?String(l.kind):'off'
     if(e.pulseKey!==pulseKey){
       e.pulseKey=pulseKey;for(const packet of [e.trail,e.pulse]){packet.style.display=visible?'':'none';packet.style.animationDirection=l.kind<0?'reverse':'normal'}
     }
   }
   for(const n of mapKids){const waiting=(n.dataset.dotTask==='yes'&&staged.has(n.dataset.id)&&n.dataset.providerActive!=='yes'&&n.dataset.roleTask!=='yes')||blueTasks.has(n.dataset.id)&&whaleStaged.has(n.dataset.id)&&n.dataset.dotTask!=='yes'&&n.dataset.roleTask!=='yes';if(waiting&&n.dataset.dotStage!=='waiting')n.dataset.dotStage='waiting';else if(!waiting&&n.dataset.dotStage!==undefined)delete n.dataset.dotStage}
    initialized=true;wasReady=ready
   // Bounded geometry-follow window, not a permanent frame loop.
   if(ms<followUntil&&!motion.matches)queue()
 }
 new MutationObserver(records=>{if(!motion.matches&&records.some(r=>r.type==='attributes'&&['data-state','data-depth','data-dot-task','data-dot-plan','data-dot-plans','data-dot-streams','data-dot-independent','data-dot-stream-epochs','data-dot-proof','data-role-task','data-role-plan','data-role-plans','data-provider-active'].includes(r.attributeName)))followUntil=performance.now()+720;queue()}).observe(document.getElementById('root'),{childList:true,subtree:true,attributes:true,attributeFilter:['data-state','data-depth','data-dot-task','data-dot-plan','data-dot-plans','data-dot-streams','data-dot-independent','data-dot-stream-epochs','data-dot-proof','data-role-task','data-role-plan','data-role-plans','data-provider-active','data-plans','data-card-running','data-motion-ready','data-dot-observation','data-whale-task-ids']})
 window.addEventListener('resize',queue)
 const depthMotion=event=>{
    const card=event.target?.closest?.('.mapNode,.mapPlan')
    if(!card||!scene?.contains(card)||(event.relatedTarget?.nodeType===1&&card.contains(event.relatedTarget))||motion.matches||document.hidden)return
    followUntil=performance.now()+720;queue()
  }
  for(const type of ['pointerover','pointerout','focusin','focusout'])document.addEventListener(type,depthMotion)
  document.addEventListener('map-geometry-motion',()=>{if(!motion.matches&&!document.hidden){followUntil=performance.now()+1260;queue()}})
 const visibility=()=>{document.querySelector('.ahpc.mapped')?.classList.toggle('map-motion-paused',document.hidden);if(document.hidden){cancelAnimationFrame(frame);frame=0;followUntil=0;reset()}else{initialized=false;wasReady=false;queue()}}
 document.addEventListener('visibilitychange',visibility)
 motion.addEventListener('change',()=>{followUntil=0;reset();queue()})
 window.addEventListener('pagehide',()=>{cancelAnimationFrame(frame);frame=0;reset()})
 window.addEventListener('pageshow',queue)
 queue()
})()
}
