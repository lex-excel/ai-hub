const assert=require('node:assert/strict'),React=require('react'),{renderToStaticMarkup:render}=require('react-dom/server'),M=require('./test-bundle.cjs');
const now=Date.now(),a='T-0100',b='T-0101',p='P-0100';
const r=(task,age=1000,freshness='fresh',phase='start',i=1)=>({role:'dot-work',source:'coordinator-report',task_id:task,plan_id:p,started:now-age,heartbeat:now-age,phase,freshness,execution_id:String(i).padStart(64,'0')});
const w=(rows,status='ok')=>[{role:'dot-work',source:'coordinator-report',dot_status:status,dot_attempts:rows,phase:'start'}];
const card=(id,status='RUNNING',wait)=>({taskId:id,task:{id,status,path:'tasks/'+id+'.md',wait},activePlanIds:[p]});
const live=r(a),other=r(b,2000,'fresh','start',2),stale=r(a,121000,'stale','start',3);
const linked=M.resolveDotObservation(w([live]),now,[card(a)],true,true);
assert.equal(linked.roles.dot.target.id,a);assert.equal(linked.observation.state,'active');assert.equal(linked.staleNotice,null);
for(const complete of [[false,false],[true,false]]){
 const x=M.resolveDotObservation(w([live,other]),now,[card(a)],...complete);
 assert.equal(x.observation.state,'active');assert.equal(x.roles.dot.linkageUnavailable,true);assert.equal(x.roles.dot.target,null);assert.equal(x.roles.dot.links.length,2);assert(x.roles.dot.links.every(l=>l.target===null&&l.activePlanIds.length===0));assert.deepEqual(x.roles.dot.activePlanIds,[]);
 const html=render(React.createElement(M.Core,{dotJson:JSON.stringify(x.roles.dot),dotState:x.observation.state,dotEpoch:x.observation.epoch}));
 assert.match(html,/Работает · без связи с карточками/);assert.equal((html.match(/data-role-node="dot-work"/g)||[]).length,1);assert(!html.includes('data-role-target'));assert(!html.includes(live.execution_id));
}
for(const data of [null,w([live],'partial'),w([live],'unavailable'),[{...w([live])[0],lost:true}],w([live,live])]){
 const x=M.resolveDotObservation(data,now,[],false,false);assert.equal(x.roles.dot,null);assert.equal(x.observation.state,'unknown');
}
assert.equal(M.resolveDotObservation(w([live]),now,[card(a,'REVIEW')],true,true).roles.dot,null);
assert.equal(M.resolveDotObservation(w([live]),now,[card(a,'RUNNING',{kind:'event',reason:'night'})],true,true).roles.dot,null);
const missing=M.resolveDotObservation(w([live]),now,[card(b)],true,true);
assert.equal(missing.observation.state,'active');
assert.equal(missing.roles.dot.linkageUnavailable,true);
assert.equal(missing.roles.dot.target,null);
const mixed=M.resolveDotObservation(w([live,other]),now,[card(a)],true,true);
assert.deepEqual(mixed.roles.dot.links.map(x=>x.target?.id||null),[a,null]);
assert.equal(M.resolveDotObservation(w([live]),now,[],true,true,[card(a,'COMPLETED').task]).roles.dot,null);
const old=M.resolveDotObservation(w([stale]),now,[card(a)],true,true);
assert.equal(old.roles.dot.savedStatus,true);assert.deepEqual(old.roles.dot.streams,[a]);assert.ok(old.roles.dot.links.every(x=>x.saved));assert.equal(old.observation.state,'active');assert.equal(old.staleNotice,null);assert.equal(M.dotObservationState(w([stale]),now,true).state,'expired');assert.match(render(React.createElement(M.Core,{dotJson:JSON.stringify(old.roles.dot)})),/статус сохранён/i);
assert.equal(M.resolveDotObservation(w([stale,live]),now,[card(a)],true,true).staleNotice,null);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a,'REVIEW')],true,true).staleNotice,null);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a,'RUNNING',{kind:'event',reason:'night'})],true,true).staleNotice,null);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a)],true,false).staleNotice,null);
assert.equal(M.resolveDotObservation(w([{...stale,phase:'done',freshness:'terminal'}]),now,[card(a)],true,true).staleNotice,null);
console.log('PASS actual fresh standalone Dot with incomplete cards, exact linked/owner/wait/invalid gating, saved exact RUNNING survives expired freshness; missing or terminal remains non-live, SSR no opaque identity or clickable stale links');

// Confirmed exact role activity uses the same active visual state as a provider run.
const graph={tasksFresh:true,sourceFresh:false};
const branch={...card(a),agentRuns:[],runs:[]};
assert.equal(M.mapTaskState(branch,graph,false),'active');
assert.equal(M.mapTaskState(branch,graph,true),'active');
assert.equal(M.mapTaskState(branch,{...graph,tasksFresh:false},true),'snapshot');
assert.equal(M.mapTaskState({...branch,task:card(a,'RUNNING',{kind:'event',reason:'night'}).task},graph,true),'wait');
for(const [status,visual] of [['QUEUED','queued'],['PLANNING','planning'],['BLOCKED','blocked']])
  assert.equal(M.mapTaskState({...branch,task:card(a,status).task},graph,true),visual);

// Fresh exact membership counts actual attempts, but only matched work receives named moving lanes.
assert.deepEqual(mixed.roles.dot.streams,[a]);
assert.deepEqual(missing.roles.dot.streams,[]);
const wrongPlan={...live,plan_id:'P-9999'};
const wrong=M.resolveDotObservation(w([wrongPlan]),now,[card(a)],true,true);
assert.equal(wrong.roles.dot.target,null);
assert.deepEqual(wrong.roles.dot.streams,[]);
const expiredMixed=M.resolveDotObservation(w([live,{...other,phase:'done',freshness:'terminal',heartbeat:now}]),now,[card(a)],true,true);
assert.deepEqual(expiredMixed.roles.dot.streams,[a]);
for(const [status,state] of [['COMPLETED','stale'],['QUEUED','wait'],['PLANNING','wait'],['BLOCKED','wait']]){
 const markup=render(React.createElement(M.RoleView,{data:w([live]),tick:now,fresh:true,knownTasks:[card(a,status).task]}));
 assert.match(markup,new RegExp('data-agent-state="'+state+'"'));
 assert.doesNotMatch(markup,/data-agent-state="active"/);
}
const unknownRole=render(React.createElement(M.RoleView,{data:w([live]),tick:now,fresh:true,knownTasks:[]}));
assert.match(unknownRole,/data-agent-state="stale"/);assert.doesNotMatch(unknownRole,/data-agent-state="active"/);

// Unlinked personal work and exact task work are different visual states.
const own={...live,task_id:null,plan_id:null};
const actual=M.resolveDotObservation(w([own]),now,[],true,true);
assert.equal(actual.observation.state,'active');
assert.equal(actual.roles.dot.links.length,1);
const living=render(React.createElement(M.Core,{dotJson:JSON.stringify(actual.roles.dot)}));
assert.match(living,/data-dot-independent="yes"/);
assert.match(living,/dotLivingSphere/);
assert.match(living,/dotFlowerArt/);
assert.match(living,/dotFlowerEyes/);assert.match(living,/dotFlowerSparkles/);
assert.match(living,/Подключён к AI-Hub/);assert.match(living,/data-dot-streams=""/);
assert.match(living,/ahpc-core-energized/);
const attached=render(React.createElement(M.Core,{dotJson:JSON.stringify(linked.roles.dot)}));
assert.match(attached,/ahpc-core-energized/);
assert.doesNotMatch(attached,/data-dot-independent/);
console.log('PASS standalone flower has session-only connection; exact linked work remains separately identifiable');

assert.equal(old.unconfirmedAt,null);assert.equal(old.roles.dot.savedStatus,true);
assert.equal(M.resolveDotObservation(w([{...stale,phase:"done",freshness:"terminal"}]),now,[card(a)],true,true).unconfirmedAt,null);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a,"REVIEW")],true,true).unconfirmedAt,null);

assert.equal(old.lastDotTasks.get(a),stale.heartbeat);
assert.equal(M.resolveDotObservation(w([{...stale,phase:"done",freshness:"terminal"}]),now,[card(a)],true,true).lastDotTasks.size,0);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a,"REVIEW")],true,true).lastDotTasks.size,0);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a)],true,false).lastDotTasks.size,0);

const ancientStale={...stale,phase:"heartbeat",started:now-90000000,heartbeat:now-89000000};
const ancientTerminal={...ancientStale,execution_id:"f".repeat(64),phase:"done",freshness:"terminal",heartbeat:now-87000000};
assert.equal(M.dotAttemptRows(w([ancientStale,ancientTerminal]),now).length,1);
assert.equal(M.resolveDotObservation(w([ancientStale,ancientTerminal]),now,[card(a)],true,true).lastDotTasks.size,0);
assert.equal(M.resolveDotObservation(w([ancientStale]),now,[card(a)],true,true).unconfirmedAt,null);
