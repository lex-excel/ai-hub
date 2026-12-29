// Provider-neutral UI workflow contract. Runs against actual production source; no I/O except local build.
const assert=require('node:assert/strict'), path=require('node:path'), Module=require('node:module');
const runtime=process.env.AI_HUB_PANEL_DEPS || (process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA,'AI-Hub','web-panel','node_modules') : '');
let esbuild;try{esbuild=require('esbuild')}catch(error){if(!runtime)throw error;esbuild=require(path.join(runtime,'esbuild'))}
const result=esbuild.buildSync({absWorkingDir:__dirname,entryPoints:['coordination.js'],nodePaths:runtime?[runtime]:[],bundle:true,platform:'node',format:'cjs',target:'node20',write:false,logLevel:'error'});
const m=new Module(path.join(__dirname,'workflow-test.cjs'),module);m.filename=path.join(__dirname,'workflow-test.cjs');m.paths=module.paths;m._compile(result.outputFiles[0].text,m.filename);const c=m.exports;
const {taskWorkflowState:tf,planWorkflowState:pf,workflowBucket:b,workflowColor:color,workflowLabel:label}=c;
for(const state of ['REVIEW','WAITING_APPROVAL']){assert.equal(color(tf({status:state})),'#f5bd59');assert.equal(label(tf({status:state})),'Ждут меня')}
assert.equal(color(tf({status:'RUNNING'})),'#51e59a');assert.equal(label(tf({status:'RUNNING'})),'В работе');
for(const task of [{status:'QUEUED'},{status:'PLANNING'},{status:'BLOCKED'},{status:'RUNNING',wait:{kind:'event',reason:'Night'}}]){assert.equal(b(tf(task)),'waiting');assert.equal(color(tf(task)),'#a78bfa');assert.equal(label(tf(task)),'В ожидании')}
assert.equal(color(tf({status:'DEFERRED'})),'#8798ad');assert.equal(label(tf({status:'DEFERRED'})),'Отложенные');assert.equal(tf({status:'RUNNING',wait:{kind:'event',reason:' '}}),'running');
assert.equal(tf({status:'COMPLETED'}),'terminal');assert.equal(tf({status:'???'}),'unknown');
const cards=new Map([['T-0001',{status:'RUNNING'}],['T-0002',{status:'QUEUED'}]]);
for(const [plan,expected] of [[{status:'DRAFT'},'owner'],[{status:'ACTIVE',tasks:['T-0001']},'running'],[{status:'ACTIVE',tasks:['T-0002']},'event'],[{status:'ACTIVE',tasks:['T-0001'],wait:{kind:'event',reason:'Night'}},'event'],[{status:'PAUSED'},'deferred'],[{status:'DONE'},'terminal']])assert.equal(pf(plan,cards),expected);
assert.deepEqual(c.transitionDelta(new Map([['T-0001',{zone:'floor',state:'QUEUED'}]]),new Map([['T-0001',{zone:'map',state:'RUNNING'}]]),new Map()).handoffs,['T-0001']);
assert.deepEqual(c.transitionDelta(new Map([['T-0001',{zone:'floor',state:'QUEUED'}]]),new Map([['T-0001',{zone:'map',state:'RUNNING'}]]),new Map(),false).handoffs,[]);
console.log('PASS shared palette and labels across persisted task and plan states; floor-to-map transition; disabled stale/partial transition.');
