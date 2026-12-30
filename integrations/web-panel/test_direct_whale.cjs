// Direct DeepSeek whale contract: an open direct receipt stays visible while its card is RUNNING,
// even after the 90 s freshness window; terminal receipts and card state changes hide it.
const assert=require('node:assert/strict'), path=require('node:path'), Module=require('node:module');
const runtime=process.env.AI_HUB_PANEL_DEPS || (process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA,'AI-Hub','web-panel','node_modules') : '');
let esbuild;try{esbuild=require('esbuild')}catch(error){if(!runtime)throw error;esbuild=require(path.join(runtime,'esbuild'))}
const result=esbuild.buildSync({absWorkingDir:__dirname,entryPoints:['coordination.js'],nodePaths:runtime?[runtime]:[],bundle:true,platform:'node',format:'cjs',target:'node20',write:false,logLevel:'error'});
const m=new Module(path.join(__dirname,'direct-whale-test.cjs'),module);m.filename=path.join(__dirname,'direct-whale-test.cjs');m.paths=module.paths;m._compile(result.outputFiles[0].text,m.filename);
const {buildCoordination,buildMapModel,directDeepSeekRows}=m.exports;
const NOW=Date.parse('2026-12-30T10:00:00.000Z'),TASK='T-0437';
const iso=ms=>new Date(ms).toISOString();
function snapshot({status='RUNNING',wait=null,generatedAt=NOW}={}){
  return {generated_at:iso(generatedAt),tasks:{items:[{id:TASK,title:'Test task',status,wait:wait?{kind:'event',reason:wait}:null,path:'tasks/T-0437.md'}]},open_tasks:{items:[]},plans:{items:[],total:0,owner_total:0}}
}
function observation({kind='running',evidence='read',observedAt=NOW,runId='direct_1',source='direct',worker='deepseek',status='ok',generatedAt=NOW,extra=[]}={}){
  const run={run_id:runId,latest:{source,task_id:TASK,worker,kind,evidence,observed_at:iso(observedAt),run_id:runId},events:[]}
  return {status,generated_at:iso(generatedAt),truncated:false,runs:[run,...extra]}
}
const SID='session_'+'a'.repeat(64)
function emptySnapshot({generatedAt=NOW}={}){
  return {generated_at:iso(generatedAt),tasks:{items:[]},open_tasks:{items:[]},plans:{items:[],total:0,owner_total:0}}
}
function sessionObservation({kind='running',evidence='read',observedAt=NOW,runId=SID,worker='deepseek',status='ok',generatedAt=NOW,truncated=false,extra=[]}={}){
  const run={run_id:runId,latest:{source:'direct-session',run_id:runId,worker,kind,evidence,observed_at:iso(observedAt)},events:[]}
  return {status,generated_at:iso(generatedAt),truncated,runs:[run,...extra]}
}
function sessionRows({snap=emptySnapshot(),obs=sessionObservation(),complete=true,now=NOW}={}){
  const graph=buildCoordination(snap,obs,now),map=buildMapModel(snap,graph)
  return {graph,map,rows:directDeepSeekRows(map.working,graph,complete,obs)}
}
function rows(options={}){
  const snap=snapshot(options),obs=observation(options),graph=buildCoordination(snap,obs,NOW),map=buildMapModel(snap,graph)
  return directDeepSeekRows(map.working,graph,true,obs)
}
// fresh open receipt -> whale
let r=rows();assert.equal(r.length,1);assert.equal(r[0].task.id,TASK);assert.notEqual(r[0].stale,true);
// the same open receipt after the 90 s freshness window must still hold the whale (the fix)
r=rows({observedAt:NOW-100000});assert.equal(r.length,1,'stale open receipt keeps the whale');assert.equal(r[0].stale,true);
r=rows({kind:'checking',observedAt:NOW-100000});assert.equal(r.length,1,'stale checking keeps the whale');assert.equal(r[0].stale,true);
// terminal receipt closes it
assert.equal(rows({kind:'completed'}).length,0);assert.equal(rows({kind:'failed'}).length,0);
// card workflow authority
assert.equal(rows({status:'REVIEW'}).length,0);assert.equal(rows({status:'COMPLETED'}).length,0);
assert.equal(rows({status:'RUNNING',wait:'night'}).length,0,'event wait hides the direct whale');
// source unavailable or truncated -> no confirmed whale
assert.equal(rows({status:'unavailable'}).length,0);assert.equal(rows({generatedAt:NOW-100000}).length,0);
// a newer run for the same card supersedes the old direct receipt
const newer={run_id:'delegate_2',latest:{source:'delegate',task_id:TASK,worker:'codex',kind:'start',observed_at:iso(NOW-1000),run_id:'delegate_2'},events:[]}
assert.equal(rows({observedAt:NOW-100000,extra:[newer]}).length,0,'newer run for the card wins');
// delegated deepseek is not a direct top whale
assert.equal(rows({source:'delegate',worker:'deepseek'}).length,0);

// Cardless direct work: the session receipt alone shows the whale before any task exists.
let s=sessionRows();
assert.equal(s.rows.length,1,'session receipt without a card shows the whale');
assert.equal(s.rows[0].session,true);
assert.equal(s.rows[0].task.title,'Работа в чате');
assert.notEqual(s.rows[0].stale,true);
assert.equal(s.map.working.length,0,'no task node is invented for cardless work');
// A card (and a plan) appear and close by their own lifecycle without removing the whale.
const taskRun={id:TASK,title:'Test task',status:'RUNNING',wait:null,path:'tasks/T-0437.md'}
const withCard={...emptySnapshot(),tasks:{items:[taskRun]}}
s=sessionRows({snap:withCard});
assert.equal(s.rows.length,1,'creating a RUNNING card keeps the whale');
assert.equal(s.rows[0].task.id,'direct-chat','the session whale is not tied to the card');
s=sessionRows({snap:{...withCard,tasks:{items:[{...taskRun,status:'COMPLETED'}]}}})
assert.equal(s.rows.length,1,'closing the card earlier keeps the whale until the session finishes');
const activePlan={id:'P-9000',title:'Test plan',status:'ACTIVE',tasks:[TASK]}
s=sessionRows({snap:{...emptySnapshot(),plans:{items:[activePlan],total:1,owner_total:0},tasks:{items:[taskRun]}}})
assert.equal(s.rows.length,1,'creating an active plan keeps the whale');
s=sessionRows({snap:{...emptySnapshot(),plans:{items:[{...activePlan,status:'DONE'}],total:1,owner_total:0},tasks:{items:[{...taskRun,status:'COMPLETED'}]}}})
assert.equal(s.rows.length,1,'closing plan and task earlier keeps the whale');
// Terminal, unknown and unavailable session sources do not produce a whale.
assert.equal(sessionRows({obs:sessionObservation({kind:'completed'})}).rows.length,0);
assert.equal(sessionRows({obs:sessionObservation({kind:'failed'})}).rows.length,0);
assert.equal(sessionRows({obs:sessionObservation({kind:'unknown_status'})}).rows.length,0);
assert.equal(sessionRows({obs:sessionObservation({status:'unavailable'})}).rows.length,0);
assert.equal(sessionRows({obs:sessionObservation({generatedAt:NOW-100000})}).rows.length,0,'stale observation source hides the whale');
assert.equal(sessionRows({obs:sessionObservation({truncated:true})}).rows.length,0);
// An open receipt older than the freshness window is shown as saved status, not fresh live work.
s=sessionRows({obs:sessionObservation({observedAt:NOW-100000})})
assert.equal(s.rows.length,1);assert.equal(s.rows[0].stale,true);
// A newer terminal session supersedes an older open one.
const newerSession={run_id:'session_'+'b'.repeat(64),latest:{source:'direct-session',run_id:'session_'+'b'.repeat(64),worker:'deepseek',kind:'completed',evidence:'callback',observed_at:iso(NOW-1000)},events:[]}
assert.equal(sessionRows({obs:sessionObservation({observedAt:NOW-2000,extra:[newerSession]})}).rows.length,0);
// Session evidence does not depend on the task snapshot being complete/fresh.
s=sessionRows({snap:emptySnapshot({generatedAt:NOW-100000}),complete:false,now:NOW})
assert.equal(s.rows.length,1,'session whale does not depend on the task snapshot');
// A delegated or non-deepseek session is not the direct top whale.
assert.equal(sessionRows({obs:sessionObservation({worker:'codex'})}).rows.length,0);
console.log('PASS direct whale: fresh and stale open receipts hold while RUNNING; terminal, status change, event wait, unavailable source, newer run and delegated worker do not.');
console.log('PASS direct session whale: cardless start, card/plan lifecycle independence, terminal/unknown/unavailable suppression, stale saved status and newer terminal supersession.');

// A genuine card receipt can coexist with a direct session. The latter must not hide it.
const paired=sessionRows({snap:withCard,obs:sessionObservation({extra:[observation().runs[0]]})});
assert.equal(paired.rows.length,2);assert(paired.rows.some(x=>x.session));assert(paired.rows.some(x=>x.task.id===TASK&&!x.session));
const completedPaired=sessionRows({snap:{...withCard,tasks:{items:[{...taskRun,status:'COMPLETED'}]}},obs:sessionObservation({extra:[observation().runs[0]]})});
assert.equal(completedPaired.rows.length,1);assert.equal(completedPaired.rows[0].session,true);
const {orchestratorLanes,orchestratorArrivalDelay}=m.exports;
for(const root of ['dot:core','deepseek:core']){
 const idle=orchestratorLanes([],root),one=orchestratorLanes([TASK],root),two=orchestratorLanes([TASK,'T-9000',TASK,'direct-chat'],root);
 assert.equal(idle.length,1);assert.equal(idle[0].taskId,null);assert.equal(one.length,1);assert.equal(one[0].id,idle[0].id);assert.equal(two.length,2);assert.equal(two[0].id,idle[0].id);assert.equal(two[1].id,root+':T-9000');assert.equal(orchestratorLanes(['T-9000'],root)[0].id,root);
}
const clock=1000;const setup=({dot=false,whale=false,remaining=0}={})=>({querySelector(sel){
 if(sel.includes('coreDotSlot.dotBorn'))return dot?{}:null;
 if(sel.includes('coreWhaleDock'))return whale?{dataset:{whaleTaskIds:TASK,whaleBorn:'yes'}}:null;
 if(sel.includes('data-orchestrator-root=dot'))return remaining?{dataset:{revealUntil:String(clock+remaining)}}:null;
 return null},querySelectorAll(){return [{dataset:{id:TASK,plans:'P-9000'}}]}});
assert.equal(orchestratorArrivalDelay(setup({dot:true}),{dataset:{dotTask:'yes'}},TASK,clock),1330);
assert.equal(orchestratorArrivalDelay(setup({dot:true}),{dataset:{}},TASK,clock),0,'unconfirmed task must not wait');
assert.equal(orchestratorArrivalDelay(setup({remaining:250}),{dataset:{dotTask:'yes'}},TASK,clock),250);
assert.equal(orchestratorArrivalDelay(setup(),{dataset:{dotTask:'yes'}},TASK,clock),0,'existing root ready');
assert.equal(orchestratorArrivalDelay(setup({whale:true}),{dataset:{}},TASK,clock),1330);
assert.equal(orchestratorArrivalDelay(setup({whale:true}),{dataset:{}},'T-9999',clock),0,'other task unaffected');
assert.equal(orchestratorArrivalDelay(setup({whale:true}),{dataset:{}},'P-9000',clock),1330);
console.log('PASS stable root before any task, no duplicate primary, two real parallel lanes, separate direct session+card, exact bounded arrival delay');
