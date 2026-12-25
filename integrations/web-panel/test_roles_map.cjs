
const assert=require('node:assert/strict'),React=require('react'),{renderToStaticMarkup}=require('react-dom/server')
const {selectMapRoles,DotCoordinatorNode,Core,MapRoleNode,CoreRoleNodes,TaskRoleNodes,Coordination,RoleView,buildCoordination,buildMapModel}=require('./test-bundle.cjs')
const now=Date.now(),stamp=new Date(now).toISOString()
const signal=(role,source,extra={})=>({role,name:role==='dot-work'?'Dot':role,source,phase:'start',started:now-1000,heartbeat:now-1000,task_id:null,plan_id:null,...extra})
const task={id:'T-0101',status:'RUNNING',path:'tasks/test.md',title:'Test'}
const row={taskId:task.id,task,activePlanIds:['P-0101']}
const dot=signal('dot-work','coordinator-report',{task_id:task.id,plan_id:'P-0101'})
const analyst=signal('analyst','role-v1',{task_id:task.id})
const backup=signal('backup','local-copy'),watch=signal('model-watch','role-v1')
const result=selectMapRoles([dot,analyst,backup,watch],now,[row],true)
assert.deepEqual(result.byTask.get(task.id).map(r=>r.role),['analyst'])
assert.deepEqual(result.core.map(r=>r.role),['backup','model-watch']);assert.equal(result.dot.placement,'above-coordinator');assert.equal(result.dot.target,task);assert.deepEqual(result.dot.activePlanIds,['P-0101'])
for(const [rows,fresh] of [[[],true],[[row],false],[[{...row,activePlanIds:[]}],true],[[{...row,task:{...task,status:'REVIEW'}}],true],[[{...row,task:{...task,wait:{kind:'event',reason:'night'}}}],true]]){
 const d=selectMapRoles([dot],now,rows,fresh);assert.equal(d.byTask.size,0);assert.equal(d.core.length,0);assert.equal(d.dot.target,null);assert.deepEqual(d.dot.activePlanIds,[])
}
for(const invalid of [
 {...dot,source:'role-v1'},{...dot,phase:'done'},{...dot,phase:'error'},{...dot,phase:'heartbeat',heartbeat:dot.started},
 {...dot,heartbeat:now+20},{...dot,lost:true},{...dot,phase:'unknown'}, {...dot,phase:'heartbeat',started:now-130000,heartbeat:now-121000},
 {...dot,role:'unknown',source:'coordinator-report'}
]){
 const d=selectMapRoles([invalid],now,[row],true);assert.equal(d.byTask.size,0);assert.equal(d.core.length,0);assert.equal(d.dot,null)
}
assert.equal(selectMapRoles([dot,dot],now,[row],true).dot.target,task)
assert.equal(selectMapRoles([dot,{...dot,phase:'done',heartbeat:now}],now,[row],true).dot,null)
assert.equal(selectMapRoles([{...dot,phase:'done',heartbeat:now},dot],now,[row],true).dot,null)
assert.equal(selectMapRoles([dot,{role:dot.role,source:dot.source,phase:'unknown'}],now,[row],true).dot,null)
let opened=null
const node=MapRoleNode({...result.byTask.get(task.id)[0],openCard:x=>opened=x})
node.props.children.props.onClick();assert.equal(opened,task)
const dotNode=DotCoordinatorNode({...result.dot,openCard:x=>opened=x});dotNode.props.children.props.onClick();assert.equal(opened,task)
const plasma=renderToStaticMarkup(React.createElement(Core,{roleNodesJson:JSON.stringify(result.core),dotJson:JSON.stringify(result.dot),openCard:()=>{}}))
assert.equal((plasma.match(/data-role-node="dot-work"/g)||[]).length,1);assert.match(plasma,/above-coordinator/);assert.ok(plasma.indexOf('coreDotDock')<plasma.indexOf('<svg'));assert.match(plasma,/Открыть карточку задачи/)
const noDot=renderToStaticMarkup(React.createElement(Core,{roleNodesJson:JSON.stringify(result.core),dotJson:'null'}));assert.ok(!noDot.includes('coreDotDock'))
const group=renderToStaticMarkup(React.createElement(TaskRoleNodes,{rows:result.byTask.get(task.id),openCard:()=>{}}))
assert.equal((group.match(/data-role-target="T-0101"/g)||[]).length,1);assert.match(group,/mapTaskRoles/)
const core=renderToStaticMarkup(React.createElement(CoreRoleNodes,{rows:result.core}))
assert.match(core,/mapCoreRoles/);assert.ok(!core.includes('data-role-target'));assert.ok(!core.includes('<button'))
const snapshot={generated_at:stamp,open_tasks:{items:[task],total:1},plans:{items:[{id:'P-0101',title:'Plan',tasks:[task.id],status:'ACTIVE',path:'plans/test.md'}]},tasks:{items:[task]}}
const o={status:'ok',generated_at:stamp,runs:[{latest:{source:'direct',kind:'running',task_id:task.id,run_id:'provider1',worker:'Codex',observed_at:stamp}}]}
const model=buildMapModel(snapshot,buildCoordination(snapshot,o,now))
assert.equal(model.agents,1)
assert.equal(selectMapRoles([dot,analyst],now,model.working,true).byTask.get(task.id).length,1)
const html=renderToStaticMarkup(React.createElement(Coordination,{tasks:snapshot,openCard:()=>{},readObservation:async()=>o}))
assert.ok(!html.includes('class="roleStrip"'));assert.ok(!html.includes('Последние завершения'));assert.ok(!html.includes('Без сигнала'))
assert.match(html,/mapTransitionLayer/);assert.match(html,/mapTaskRoles::before,.mapCoreRoles::before/);assert.match(html,/height:13px/)
assert.match(html,/\[data-agent-state=stale\] .agentPlasma i\{animation:none!important/);assert.ok(!html.includes('data-role-target="T-0101"'))
const pult=renderToStaticMarkup(React.createElement(RoleView,{data:[backup],tick:now}))
assert.match(pult,/class="roleStrip"/);assert.match(pult,/aria-label="Агенты"/)
console.log('PASS active Dot ABOVE core + exact click, not task node; all other fresh roles task/core, role dedup incl newer done, stale/lost/unknown hidden, task/path mismatch/wait/owner fallback, native click, no upper role history, unchanged Pult, no extra provider count, CSS anchored thread, no initial fake role')
