const assert=require('node:assert/strict'),React=require('react'),{renderToStaticMarkup:render}=require('react-dom/server'),M=require('./test-bundle.cjs');
const now=Date.now(),a='T-0100',b='T-0101',c='T-0102',p='P-0100',q='P-0101';
const row=(task,plan,index,phase='start',freshness='fresh',age=1000)=>({role:'dot-work',source:'coordinator-report',task_id:task,plan_id:plan,started:now-age,heartbeat:now-age,phase,freshness,execution_id:String(index).padStart(64,'0')});
const one=row(a,p,1),two=row(b,q,2),three=row(c,p,3);
const wrapped=(rows,status='ok')=>[{role:'dot-work',name:'Dot',source:'coordinator-report',phase:'start',dot_status:status,dot_attempts:rows}];
const card=(id,status='RUNNING',wait)=>({taskId:id,task:{id,status,title:'Synthetic '+id,path:'tasks/'+id+'.md',wait},activePlanIds:[p,q]});
let work=[card(a),card(b),card(c,'RUNNING',{kind:'event',reason:'night'})];
const active=M.selectMapRoles(wrapped([one,two,three]),now,work,true);
assert.equal(active.dot.links.length,2);assert.deepEqual(active.dot.streams,[a,b]);assert.deepEqual(active.dot.activePlanIds,[p,q]);assert.equal(active.dot.target,null);assert.equal(active.byTask.size,0);assert.equal(active.core.length,0);assert.deepEqual(active.dot.links.map(x=>[x.taskId,x.activePlanIds]),[[a,[p]],[b,[q]]]);
assert.equal(M.dotObservationState(wrapped([one,two]),now,true).state,'active');
let html=render(React.createElement(M.Core,{dotJson:JSON.stringify(active.dot),dotState:'active',dotEpoch:one.started}));
assert.equal((html.match(/data-role-node="dot-work"/g)||[]).length,1);assert.match(html,/data-dot-streams="T-0100,T-0101"/);assert.match(html,/data-dot-stream-count="2"/);assert.match(html,/AI-Hub — Координатор/);assert.match(html,/>AI-Hub<\/strong>/);assert.ok(!html.includes(one.execution_id));assert.ok(!html.includes(two.execution_id));
for(const rows of [wrapped([one,two],'partial'),wrapped([one,two],'unavailable'),[{...wrapped([one,two])[0],lost:true}],wrapped([one,one]),wrapped([one,{...two,task_id:a}]),wrapped([one,{...two,heartbeat:now+1}]),wrapped([{...one,freshness:'stale'}])]){assert.equal(M.selectMapRoles(rows,now,work,true).dot,null);assert.notEqual(M.dotObservationState(rows,now,true).state,'active')}
const ending={...one,phase:'done',freshness:'terminal'};let result=M.selectMapRoles(wrapped([ending,two]),now,work,true);assert.deepEqual(result.dot.streams,[b]);assert.equal(result.dot.target.id,b);
assert.equal(M.selectMapRoles(wrapped([one,two]),now,work,false).dot,null);assert.equal(M.selectMapRoles(wrapped([three]),now,work,true).dot,null);
const stale={...one,started:now-130000,heartbeat:now-121000,phase:'heartbeat',freshness:'stale'}; assert.equal(M.dotObservationState(wrapped([stale]),now,true).state,'expired');const saved=M.selectMapRoles(wrapped([stale]),now,work,true).dot; assert.equal(saved.savedStatus,true);assert.deepEqual(saved.streams,[a]);assert.ok(saved.links.every(x=>x.saved));
const mixed=M.selectMapRoles(wrapped([stale,two]),now,work,true).dot;assert.deepEqual(new Set(mixed.streams),new Set([a,b]));assert.equal(mixed.links.find(x=>x.taskId===a).saved,true);assert.equal(mixed.links.find(x=>x.taskId===b).saved,false);
assert.equal(M.dotObservationState(wrapped([ending]),now,true).state,'terminal');
console.log('PASS one Dot, independent fresh task links, exact plan per task, waiting/partial/terminal no false flow, exact stale RUNNING retained as saved, no private/public opaque ID exposed, brand AI-Hub, single-target card action preserved');

// Proof follows the exact previous public execution. Tokens never migrate on a same-task restart.
const reg={ids:new Map(),next:0},proof=M.dotObservationState(wrapped([one,two]),now,true).proof;
const firstProjection=M.projectDotEpochs(reg,active.dot,proof);assert.equal(firstProjection.streams,'T-0100:1,T-0101:2');assert.equal(firstProjection.proof,'1:active,2:active');
assert.deepEqual(M.projectDotEpochs(reg,active.dot,proof),firstProjection);
const restarted={...one,execution_id:'9'.repeat(64),started:now-100,heartbeat:now-100};
const replacement=M.selectMapRoles(wrapped([ending,two,restarted]),now,work,true),replacementProof=M.dotObservationState(wrapped([ending,two,restarted]),now,true).proof;
const nextProjection=M.projectDotEpochs(reg,replacement.dot,replacementProof);
assert.equal(nextProjection.streams,'T-0100:3,T-0101:2');assert.equal(nextProjection.proof,'1:terminal,2:active,3:active');
assert.equal(M.dotMembersEnded([one.execution_id,two.execution_id],[{id:one.execution_id,state:'terminal'},{id:restarted.execution_id,state:'terminal'}]),false);
assert.equal(M.dotMembersEnded([one.execution_id,two.execution_id],[{id:one.execution_id,state:'terminal'},{id:two.execution_id,state:'expired'}]),true);
assert.equal(M.dotMembersEnded([one.execution_id],[{id:restarted.execution_id,state:'terminal'}]),false);
html=render(React.createElement(M.Core,{dotJson:JSON.stringify({...replacement.dot,streamEpochs:nextProjection.streams}),dotState:'active',dotEpoch:now-100,dotProofJson:JSON.stringify(replacementProof)}));
assert.match(html,/data-dot-stream-epochs="T-0100:3,T-0101:2"/);for(const x of [one,two,restarted])assert.ok(!html.includes(x.execution_id));
console.log('PASS exact public-attempt evidence, unknown versus terminal, stable monotonic epochs, same task restart changes only its epoch, no opaque hash in DOM');
