const assert=require('node:assert/strict')
// Minimal controlled DOM for production SVG renderer; no browser or WebGL.
const callbacks=new Map(),listeners=new Map(),frames=new Map();let frameId=0,now=0
class Element{
 constructor(tag,cls='',rect={x:0,y:0,width:10,height:10}){this.tag=tag;this.attrs={class:cls};this.dataset={};this.children=[];this.parentNode=null;this.style={};this.rect=rect;this.clientWidth=rect.width;this.classList={toggle(){}}}
 append(x){this.children.push(x);x.parentNode=this}
 prepend(x){this.children.unshift(x);x.parentNode=this}
 remove(){if(this.parentNode){this.parentNode.children=this.parentNode.children.filter(x=>x!==this);this.parentNode=null}}
 setAttribute(k,v){this.attrs[k]=String(v)}
 removeAttribute(k){delete this.attrs[k]}
 getBoundingClientRect(){return this.rect}
 contains(x){return this===x||this.children.some(c=>c.contains(x))}
 get cls(){return this.attrs.class||''}
 all(){return this.children.flatMap(x=>[x,...x.all()])}
 querySelectorAll(q){const cs=this.all();if(q==='.mapGroup .mapPlan[data-plan]'||q==='.mapPlan[data-plan]')return cs.filter(x=>x.cls.includes('mapPlan')&&x.dataset.plan);if(q==='.mapGroup')return cs.filter(x=>x.cls.includes('mapGroup'));if(q==='.mapGroup .mapNode[data-id]'||q==='.mapNode[data-id]')return cs.filter(x=>x.cls.includes('mapNode')&&x.dataset.id);return []}
 querySelector(q){if(q==='.ahpc-core canvas')return this.all().find(x=>x.tag==='canvas');if(q==='.ahpc-core svg')return this.all().find(x=>x.attrs.core==='yes');if(q==='.threads')return this.all().find(x=>x.cls==='threads');if(q==='.coreDotDock')return this.all().find(x=>x.cls==='coreDotDock');if(q==='.ahpc-branch')return this.all().find(x=>x.cls==='ahpc-branch');return null}
 closest(q){if(q==='.coreDotSlot')return this.cls.includes('coreDotSlot')?this:this.parentNode?.closest(q);if(q==='.mapNode,.mapPlan')return this.cls.includes('mapNode')||this.cls.includes('mapPlan')?this:this.parentNode?.closest(q);return q==='.side0'&&this.side===-1?this:null}
}
const root=new Element('div'),head=new Element('head'),scene=new Element('div','mapScene',{x:0,y:0,width:1280,height:600});scene.dataset.motionReady='yes'
const core=new Element('svg','',{x:490,y:160,width:300,height:260});core.attrs.core='yes';scene.append(core);root.append(scene)
const mk=(id,state,x,y,plan='')=>{const group=new Element('div','mapGroup');group.side=x<490?-1:1;const node=new Element('div','mapNode');node.dataset={id,state,plans:plan};const branch=new Element('button','ahpc-branch',{x,y,width:200,height:64});node.append(branch);group.append(node);scene.append(group);return{group,node,branch}}
const a=mk('T-0001','active',70,190),b=mk('T-0002','wait',1000,190)
let reduced=false
const media={get matches(){return reduced},addEventListener(k,fn){listeners.set('media:'+k,fn)}}
global.window=global;global.matchMedia=q=>q.includes('min-width')?{matches:false,addEventListener(){}}:media
global.addEventListener=(k,fn)=>listeners.set('win:'+k,fn)
global.document={hidden:false,head,getElementById:()=>root,createElement:t=>new Element(t),createElementNS:(ns,t)=>new Element(t),querySelector:q=>q==='.mapScene'?scene:q==='.ahpc-core'?null:q==='.ahpc.mapped'?root:null,addEventListener:(k,fn)=>listeners.set(k,fn)}
global.MutationObserver=class{constructor(fn){callbacks.set('mutation'+callbacks.size,fn)}observe(){}}
global.ResizeObserver=class{constructor(fn){callbacks.set('resize',fn)}observe(){}unobserve(){}disconnect(){}}
global.requestAnimationFrame=fn=>{frames.set(++frameId,fn);return frameId};global.cancelAnimationFrame=id=>frames.delete(id);global.getComputedStyle=()=>({display:'grid'})
Object.defineProperty(global,'performance',{value:{now:()=>now},configurable:true});const M=require('./test-bundle.cjs')
const tick=()=>{const todo=[...frames.entries()];frames.clear();now+=16;for(const [,fn] of todo)fn(now)}
const mutation=()=>{[...callbacks.entries()].filter(([k])=>k.startsWith('mutation')).at(-1)[1]([{type:'childList'}]);tick()}
const rays=()=>scene.querySelector('.threads').all().filter(x=>x.cls==='beamEdge')
const pulse=e=>e.all().find(x=>x.cls==='signal')
// two independently confirmed task-linked Dot streams, one orb
const dock=new Element('div','coreDotDock',{x:585,y:70,width:110,height:40}); dock.dataset.dotStreams='T-0001,T-0003';dock.dataset.dotStreamEpochs='T-0001:10,T-0003:20';const slot=new Element('div','coreDotSlot');slot.dataset.dotEpoch='10';slot.append(dock);scene.append(slot);scene.dataset.dotObservation='active';scene.dataset.dotProof='10:active,20:active';
a.node.dataset.state='active';a.node.dataset.dotTask='yes';a.node.dataset.dotPlans='P-0001';a.node.dataset.plans='P-0001,P-0002';
const c=mk('T-0003','active',1000,350,'P-0001,P-0002');c.node.dataset.dotTask='yes';c.node.dataset.dotPlans='P-0002';
const addPlan=(group,id,x,y)=>{const p=new Element('button','mapPlan',{x,y,width:120,height:55});p.dataset.plan=id;p.dataset.state='event-wait';p.dataset.dotPlan='yes';group.prepend(p);return p}
addPlan(a.group,'P-0001',330,190);addPlan(c.group,'P-0002',820,350);tick();
let dr=()=>rays().filter(e=>e.attrs['data-dot-edge']==='yes');let lit=()=>rays().filter(e=>pulse(e).style.display==='');
assert.equal(dr().length,2);assert.equal(lit().length,4); // two exact incoming, two working task rays
assert(!lit().some(e=>e.attrs['data-edge-target']==='T-0002'||e.attrs['data-edge-target']==='P-0001'||e.attrs['data-edge-target']==='P-0002'||e.attrs['data-edge-parent']==='P-0001'||e.attrs['data-edge-parent']==='P-0002'));
;assert.notEqual(dr()[0].all().find(x=>x.cls.includes('beamMain')).attrs.d,dr()[1].all().find(x=>x.cls.includes('beamMain')).attrs.d);
const first=dr()[0],second=dr()[1];mutation();assert.deepEqual(dr(),[first,second]);
// Root lane is stable while the second exact task restarts.
assert.equal(first.attrs['data-orchestrator-root'],'dot');assert.equal(second.attrs['data-orchestrator-root'],undefined);
dock.dataset.dotStreamEpochs='T-0001:10,T-0003:21';scene.dataset.dotProof='10:active,20:terminal,21:active';mutation();
assert.deepEqual(dr(),[first,second]);assert.equal(second.attrs['data-enter'],'yes');assert.equal(second.attrs['data-dot-cycle'],'alt');assert.equal(first.attrs['data-enter'],undefined);
assert.equal(c.node.dataset.dotStage,'waiting');assert.equal(a.node.dataset.dotStage,undefined);assert.equal(b.node.dataset.dotStage,undefined);
now+=1500;mutation();assert.equal(c.node.dataset.dotStage,undefined);
// Removing the precise second attempt retracts its lane, not the primary session.
dock.dataset.dotStreams='T-0001';dock.dataset.dotStreamEpochs='T-0001:10';scene.dataset.dotProof='10:active,21:terminal';
delete c.node.dataset.dotTask;delete c.node.dataset.dotPlans;mutation();
assert.deepEqual(dr(),[first,second]);assert.equal(second.attrs['data-leave'],'yes');assert.equal(pulse(second).style.display,'none');assert.equal(pulse(first).style.display,'');
scene.dataset.dotProof='10:active,99:terminal';mutation();assert.deepEqual(dr(),[first]);
// A missing source must immediately discard every incoming lane.
scene.dataset.dotObservation='unknown';scene.dataset.dotProof='99:terminal';dock.remove();delete a.node.dataset.dotTask;delete a.node.dataset.dotPlans;mutation();assert.equal(dr().length,0);
// Actual new standalone session and exact expiry retract the primary lane.
scene.dataset.dotObservation='active';scene.dataset.dotProof='31:active';slot.dataset.dotEpoch='31';dock.dataset.dotStreams='';dock.dataset.dotStreamEpochs='';slot.append(dock);mutation();
const restartRay=dr()[0];assert.equal(dr().length,1);assert.equal(restartRay.attrs['data-orchestrator-root'],'dot');
scene.dataset.dotObservation='expired';scene.dataset.dotProof='31:expired';dock.remove();mutation();assert.equal(restartRay.attrs['data-leave'],'yes');assert.equal(pulse(restartRay).style.display,'none');
scene.dataset.dotObservation='unknown';scene.dataset.dotProof='99:terminal';mutation();assert.equal(dr().length,0);

// A real role remains visible independent of incomplete task-card metadata.
// Only its inbound Dot ray is active; every outgoing task/plan ray is off.
scene.dataset.motionReady='no';scene.dataset.dotObservation='active';scene.dataset.dotProof='31:active';
dock.dataset.dotStreams='T-0003';dock.dataset.dotStreamEpochs='T-0003:31';slot.append(dock);mutation();
assert.equal(dr().length,1);assert.equal(pulse(dr()[0]).style.display,'');assert(lit().every(e=>e.attrs['data-dot-edge']==='yes'));
const independent=dr()[0];scene.dataset.motionReady='yes';mutation();assert.equal(dr()[0],independent);
scene.dataset.motionReady='no';scene.dataset.dotObservation='expired';scene.dataset.dotProof='31:expired';dock.remove();mutation();assert.equal(independent.attrs['data-leave'],'yes');assert.equal(pulse(independent).style.display,'none');
scene.dataset.dotObservation='unknown';scene.dataset.dotProof='';mutation();assert.equal(dr().length,0);
console.log('PASS real core pulse with partial task snapshot, all task/plan pulses off; stable on restored cards and exact expiry withdrawal');

// Reduced motion leaves static paths, no enter/leave animations.
reduced=true;listeners.get('media:change')();tick();assert(!rays().some(e=>e.attrs['data-enter']||e.attrs['data-leave']));
console.log('PASS real SVG renderer: two distinct incoming paths, exact scoped plan branches, waiting dim, stable identity, one terminal leaves other, unknown removes, reduced motion');

// Genuine standalone personal work has a root session beam, but never a task ray.
scene.dataset.dotObservation='active';
scene.dataset.dotProof='40:active';
dock.dataset.dotStreams='';
dock.dataset.dotStreamEpochs='';
dock.dataset.dotIndependent='yes';
slot.append(dock);mutation();
assert.equal(dr().length,1);assert.equal(dr()[0].attrs['data-orchestrator-root'],'dot');assert(lit().every(e=>e.attrs['data-dot-edge']==='yes'));
console.log('PASS independent Dot has one session beam, no false task rays');
