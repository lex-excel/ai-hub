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
const old=M.resolveDotObservation(w([stale]),now,[card(a)],true,true);
assert.equal(old.roles.dot,null);assert.equal(old.observation.state,'expired');assert.deepEqual(old.staleNotice,{count:1,at:stale.heartbeat});
assert.equal(M.resolveDotObservation(w([stale,live]),now,[card(a)],true,true).staleNotice,null);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a,'REVIEW')],true,true).staleNotice,null);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a,'RUNNING',{kind:'event',reason:'night'})],true,true).staleNotice,null);
assert.equal(M.resolveDotObservation(w([stale]),now,[card(a)],true,false).staleNotice,null);
assert.equal(M.resolveDotObservation(w([{...stale,phase:'done',freshness:'terminal'}]),now,[card(a)],true,true).staleNotice,null);
console.log('PASS actual fresh standalone Dot with incomplete cards, exact linked/owner/wait/invalid gating, stale quiet notice only open actual attempt, SSR no opaque identity or clickable stale links');
