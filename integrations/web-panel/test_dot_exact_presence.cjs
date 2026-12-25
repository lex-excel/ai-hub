const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const source=fs.readFileSync("coordination.js","utf8");
const role=fs.readFileSync("role-state.ts","utf8").split("export function roleState")[1].replace("(r:Signal,now=Date.now())","(r,now=Date.now())");
const hook=source.slice(source.indexOf("export function dotObservationState"),source.indexOf("export function DotCoordinatorNode")).replaceAll("export function","function");
let hooks=[],index=0,layout=[],effects=[],tid=0,cleanup,depMap=new Map(),reduced=false;const timers=new Map(),events=new Map(),mediaEvents=new Map();
class El{constructor(){this.children=[];this.attrs={};this.style={setProperty(){}};this.classes=new Set();this.classList={add:x=>this.classes.add(x),remove:(...xs)=>xs.forEach(x=>this.classes.delete(x))};}
 append(x){x.parent=this;this.children.push(x)} remove(){this.parent.children=this.parent.children.filter(x=>x!==this)}
 setAttribute(k,v){this.attrs[k]=v}dispatchEvent(){}}
const slot=new El(),ref={current:slot};
const media={get matches(){return reduced},addEventListener(k,f){mediaEvents.set(k,f)},removeEventListener(k){mediaEvents.delete(k)}};
const doc={hidden:false,createElement:()=>new El(),addEventListener(k,f){events.set(k,f)},removeEventListener(k){events.delete(k)}};
const env={React:{useRef(v){let i=index++;return hooks[i]??(hooks[i]={current:v})},useLayoutEffect(fn,deps){let i=index++;const old=depMap.get(i);if(!old||deps.some((x,j)=>x!==old[j])){depMap.set(i,deps);layout.push(fn)}},useEffect(fn){let i=index++;if(!depMap.has(i)){depMap.set(i,[]);effects.push(fn)}}},document:doc,window:{matchMedia:()=>media,addEventListener(k,f){events.set(k,f)},removeEventListener(k){events.delete(k)}},CustomEvent:class{},setTimeout(fn){let id=++tid;timers.set(id,fn);return id},clearTimeout(id){timers.delete(id)}};
const m=vm.runInNewContext("function roleState"+role+"\n"+hook+"\n;({dotObservationState,useDotPresence})",env);
const now=Date.now(),start=now-1000,row={role:"dot-work",source:"coordinator-report",phase:"start",started:start,heartbeat:start,task_id:null,plan_id:null};
const state=(rows,complete=true,time=now)=>m.dotObservationState(rows,time,complete).state;
assert.equal(state([row]),"active");assert.equal(state([{...row,phase:"heartbeat",heartbeat:now}]),"active");assert.equal(state([{...row,phase:"done",heartbeat:now}]),"terminal");assert.equal(state([{...row,phase:"error",heartbeat:now}]),"terminal");assert.equal(state([row],true,start+120000),"expired");
for(const rows of [null,[],[{role:"dot-work",phase:"unknown"}],[{role:"dot-work",phase:"unavailable"}],[{...row,lost:true}],[row,row],[{...row,source:"role-v1"}],[{...row,heartbeat:now+1}]])assert.equal(state(rows),"unknown");
assert.equal(state([row],false),"unknown");
function render(active,state,epoch=start,members=null,proof=null){index=0;layout=[];effects=[];m.useDotPresence(ref,active,state,epoch,members,proof);layout.forEach(f=>f());effects.forEach(f=>cleanup=f());}
function flush(){for(const [k,f] of [...timers]){timers.delete(k);f()}}

const a='a'.repeat(64),b='b'.repeat(64),c='c'.repeat(64),other='d'.repeat(64);const proof=(...xs)=>xs.map(([id,state])=>({id,state}));
render(false,'unknown',null,null,[]);render(true,'active',start,[a],proof([a,'active']));assert.equal(slot.children[0].className,'dotBirthParticles');flush();
// Old historical terminal is not a termination of the prior active attempt.
render(false,'terminal',start+77,null,proof([other,'terminal']));assert.equal(slot.children.length,0);assert.equal(timers.size,0);
render(true,'active',start+1,[a,b],proof([a,'active'],[b,'active']));flush();
render(false,'expired',start+3,null,proof([a,'terminal'],[other,'expired']));assert.equal(slot.children.length,0);assert.equal(timers.size,0);
render(true,'active',start+4,[a,b],proof([a,'active'],[b,'active']));flush();
render(true,'active',start+5,[b],proof([a,'terminal'],[b,'active']));assert.equal(slot.children.length,0);assert.equal(timers.size,0);
render(false,'terminal',start+8,null,proof([b,'expired'],[other,'terminal']));assert.equal(slot.children[0].className,'dotReturnGhost');
// Proof disappears mid-dissolve, while unrelated historical terminal remains.
render(false,'terminal',start+8,null,proof([other,'terminal']));assert.equal(slot.children.length,0);assert.equal(timers.size,0);
render(true,'active',start+10,[a,b],proof([a,'active'],[b,'active']));flush();
render(false,'expired',start+11,null,proof([a,'terminal'],[b,'expired']));assert.equal(slot.children[0].className,'dotReturnGhost');flush();
// Same task/new attempt uses a distinct public member. Overlapping others do not restart whole orb.
render(true,'active',start+12,[a],proof([a,'active']));flush();render(true,'active',start+13,[c],proof([a,'terminal'],[c,'active']));assert.equal(slot.children[0].className,'dotBirthParticles');const cycle=tid;render(true,'active',start+13,[c],proof([a,'terminal'],[c,'active']));assert.equal(tid,cycle);flush();
render(false,'unknown',null,null,[]);assert.equal(slot.children.length,0);cleanup();console.log('PASS exact prior-member terminal/expiry; unrelated history no ghost; mixed complete vs missing; evidence loss cancels dissolve; overlapping active members stable; restarted attempt fresh birth once');
