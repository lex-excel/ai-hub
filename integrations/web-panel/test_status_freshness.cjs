// Provider-neutral UI workflow contract. Runs against actual production source; no I/O except local build.
const assert=require('node:assert/strict'), path=require('node:path'), Module=require('node:module');
const runtime=process.env.AI_HUB_PANEL_DEPS || (process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA,'AI-Hub','web-panel','node_modules') : '');
let esbuild;try{esbuild=require('esbuild')}catch(error){if(!runtime)throw error;esbuild=require(path.join(runtime,'esbuild'))}
const result=esbuild.buildSync({absWorkingDir:__dirname,entryPoints:['coordination.js'],nodePaths:runtime?[runtime]:[],bundle:true,platform:'node',format:'cjs',target:'node20',write:false,logLevel:'error'});
const m=new Module(path.join(__dirname,'workflow-test.cjs'),module);m.filename=path.join(__dirname,'workflow-test.cjs');m.paths=module.paths;m._compile(result.outputFiles[0].text,m.filename);const c=m.exports;

const now=Date.now(),stamp=new Date(now).toISOString(),task={id:'T-900001',status:'RUNNING',path:'demo/task.md'};
const snapshot={generated_at:stamp,tasks:{items:[task]},open_tasks:{items:[task],total:1},plans:{items:[],total:0,owner_total:0}};
assert(c.validTaskSnapshot(snapshot));assert(!c.validTaskSnapshot(null));assert(!c.validTaskSnapshot({...snapshot,generated_at:'invalid'}));assert(!c.validTaskSnapshot({...snapshot,open_tasks:{}}));
assert(c.taskSnapshotFresh(snapshot,now));assert(c.taskSnapshotFresh(snapshot,now+90000));assert(!c.taskSnapshotFresh(snapshot,now+90001));assert(!c.taskSnapshotFresh(snapshot,now-5001));
const old=c.lastKnownTaskSnapshot(snapshot,'unavailable');assert.equal(old.tasks,snapshot.tasks);assert(!c.taskSnapshotFresh(old,now));assert.equal(snapshot.task_read_failed,undefined);assert(c.taskSnapshotFresh(c.lastKnownTaskSnapshot(snapshot,'ok'),now));
const graph=c.buildCoordination(old,{status:'ok',generated_at:stamp,runs:[]},now);assert.equal(graph.tasksFresh,false);assert.equal(c.buildMapModel(old,graph).working[0].task.id,task.id);assert.equal(c.mapTaskState(c.buildMapModel(old,graph).working[0],graph),'snapshot');
console.log('PASS common TTL boundaries, validation, future timestamp, last-known immutability and unknown Core state');
