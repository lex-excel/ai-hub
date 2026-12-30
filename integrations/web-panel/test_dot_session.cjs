// Provider-neutral UI workflow contract. Runs against actual production source; no I/O except local build.
const assert=require('node:assert/strict'), path=require('node:path'), Module=require('node:module');
const runtime=process.env.AI_HUB_PANEL_DEPS || (process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA,'AI-Hub','web-panel','node_modules') : '');
let esbuild;try{esbuild=require('esbuild')}catch(error){if(!runtime)throw error;esbuild=require(path.join(runtime,'esbuild'))}
const result=esbuild.buildSync({absWorkingDir:__dirname,entryPoints:['coordination.js'],nodePaths:runtime?[runtime]:[],bundle:true,platform:'node',format:'cjs',target:'node20',write:false,logLevel:'error'});
const m=new Module(path.join(__dirname,'workflow-test.cjs'),module);m.filename=path.join(__dirname,'workflow-test.cjs');m.paths=module.paths;m._compile(result.outputFiles[0].text,m.filename);const c=m.exports;


const now=Date.now(), t1={id:'T-900001',title:'First',status:'RUNNING',path:'demo/first.md'},t2={id:'T-900002',title:'Second',status:'RUNNING',path:'demo/second.md'};
const id=(n)=>String(n).repeat(64);
const row=(n,task,workflow='running',phase='start',age=1000)=>({role:'dot-work',source:'coordinator-report',execution_id:id(n),started:now-age,heartbeat:phase==='start'?now-age:now-age+1,task_id:task,plan_id:null,phase,freshness:phase==='done'?'terminal':age>120000?'stale':'fresh',reported_active:phase!=='done',...(phase==='done'?{}:{workflow})});
const session=row(1,null,'standalone','start',10000),a=row(2,t1.id),b=row(3,t2.id);
const branch=t=>({taskId:t.id,task:t,activePlanIds:[]});
const project=(rs,ts=[],status='ok',fresh=true)=>c.resolveDotObservation([{role:'dot-work',source:'coordinator-report',dot_status:status,dot_attempts:rs,dot_workflow_v1:true}],now,ts.map(branch),fresh,fresh,ts);
const ui=dot=>c.DotCoordinatorNode(dot).props;
let p0=project([session]);assert(p0.roles.dot);assert.equal(p0.roles.dot.members.length,1);assert.deepEqual(p0.roles.dot.streams,[]);assert.equal(ui(p0.roles.dot)['data-dot-independent'],'yes');
let p1=project([session,a],[t1]);assert(p1.roles.dot);assert(p1.roles.dot.members.includes(id(1)));assert.equal(p1.roles.dot.members.length,2);assert.equal(p1.roles.dot.target.id,t1.id);assert.deepEqual(p1.roles.dot.streams,[t1.id]);assert.equal(ui(p1.roles.dot)['data-dot-stream-count'],1);assert.equal(ui(p1.roles.dot)['data-dot-independent'],undefined);
let p2=project([session,a,b],[t1,t2]);assert.equal(ui(p2.roles.dot)['data-dot-stream-count'],2);assert.deepEqual(p2.roles.dot.streams,[t1.id,t2.id]);assert.equal(p2.roles.dot.members.length,3);
let after=project([session,row(2,t1.id,'inactive','done')]);assert(after.roles.dot);assert.deepEqual(after.roles.dot.members,[id(1)]);assert.equal(ui(after.roles.dot)['data-dot-independent'],'yes');assert.equal(c.dotMembersEnded([id(1)],after.observation.proof),false);
let ended=project([row(1,null,'standalone','done'),row(2,t1.id,'inactive','done')]);assert.equal(ended.roles.dot,null);assert(c.dotMembersEnded([id(1)],ended.observation.proof));
let stale=project([row(1,null,'standalone','start',180000),a],[t1]);assert(stale.roles.dot);assert.equal(stale.roles.dot.savedStatus,false);assert.equal(stale.roles.dot.mixedStatus,false);assert.equal(ui(stale.roles.dot)['data-dot-stream-count'],1);
let aloneStale=project([row(1,null,'standalone','start',180000)]);assert(aloneStale.roles.dot);assert(aloneStale.roles.dot.savedStatus);assert.equal(project([session,a],[t1],'partial').roles.dot,null);assert.equal(project([session,a],[t1],'unavailable').roles.dot,null);
let wait=project([session,{...a,workflow:'inactive'}],[{...t1,wait:{kind:'event',reason:'night'}}]);assert(wait.roles.dot);assert.deepEqual(wait.roles.dot.streams,[]);assert.deepEqual(wait.roles.dot.members,[id(1)]);
const plan='P-900001',ap={...a,plan_id:plan};const planRow=c.resolveDotObservation([{role:'dot-work',source:'coordinator-report',dot_status:'ok',dot_attempts:[session,ap],dot_workflow_v1:true}],now,[{...branch(t1),activePlanIds:[plan]}],true,true,[t1]);assert.equal(planRow.roles.dot.target.id,t1.id);assert.deepEqual(planRow.roles.dot.activePlanIds,[plan]);assert.equal(ui(planRow.roles.dot)['data-dot-stream-count'],1);assert.deepEqual(c.eligibleRolePlanIds({...branch(t1),activePlanIds:[plan]},planRow.roles.dot.links.filter(x=>x.target?.id===t1.id),[{id:plan}]),[plan]);assert.deepEqual(after.roles.dot.activePlanIds,[]);
console.log('PASS Dot session before tasks, 1/2 streams without double count, card terminal before session, stale saved, partial/unavailable, event wait');
