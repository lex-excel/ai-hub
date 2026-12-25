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
 querySelectorAll(q){const cs=this.all();if(q==='.mapPlan[data-plan]')return cs.filter(x=>x.cls.includes('mapPlan')&&x.dataset.plan);if(q==='.mapGroup')return cs.filter(x=>x.cls.includes('mapGroup'));if(q==='.mapNode[data-id]')return cs.filter(x=>x.cls.includes('mapNode')&&x.dataset.id);return []}
 querySelector(q){if(q==='.ahpc-core canvas')return this.all().find(x=>x.tag==='canvas');if(q==='.ahpc-core svg')return this.all().find(x=>x.attrs.core==='yes');if(q==='.threads')return this.all().find(x=>x.cls==='threads');if(q==='.coreDotDock')return this.all().find(x=>x.cls==='coreDotDock');if(q==='.ahpc-branch')return this.all().find(x=>x.cls==='ahpc-branch');return null}
 closest(q){return q==='.side0'&&this.side===-1?this:null}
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
const M=require(process.argv[2])
const tick=()=>{const todo=[...frames.entries()];frames.clear();now+=16;for(const [,fn] of todo)fn(now)}
const mutation=()=>{[...callbacks.entries()].filter(([k])=>k.startsWith('mutation')).at(-1)[1]([{type:'childList'}]);tick()}
const rays=()=>scene.querySelector('.threads').all().filter(x=>x.cls==='beamEdge')
const pulse=e=>e.all().find(x=>x.cls==='signal')
tick();assert.equal(rays().length,2);assert(!scene.querySelector('.threads').all().some(x=>x.tag==='circle'))
const [first,second]=rays();assert.equal(first.attrs['data-enter'],undefined);assert.equal(pulse(first).style.display,'');assert.equal(pulse(second).style.display,'none')
mutation();assert.equal(rays()[0],first)
a.branch.rect.x=100;mutation();assert.equal(rays()[0],first)
const c=mk('T-0003','queued',75,330),d=mk('T-0004','active',980,350);mutation();assert.equal(rays().length,4);assert.equal(rays()[2].attrs['data-enter'],'yes');assert.equal(rays()[3].attrs['data-enter'],'yes')
a.group.remove();mutation();assert.equal(first.attrs['data-leave'],'yes');assert.equal(pulse(first).style.display,'none') // leaving line has no execution pulse
scene.dataset.motionReady='no';mutation();assert.equal(pulse(rays().find(x=>x===second)).style.display,'none')
reduced=true;listeners.get('media:change')();tick();assert(!rays().some(x=>x.attrs['data-enter']||x.attrs['data-leave']))
document.hidden=true;listeners.get('visibilitychange')();assert.equal(scene.querySelector('.threads'),undefined)
document.hidden=false;listeners.get('visibilitychange')();tick();assert.equal(rays().length,3);assert(!rays().some(x=>x.attrs['data-enter']))
// Fresh Dot node above core, exact target only; other waits remain non-pulsing.
reduced=false;scene.dataset.motionReady='yes';listeners.get('media:change')();tick()
const dock=new Element('div','coreDotDock',{x:585,y:70,width:110,height:40});scene.append(dock)
c.node.dataset.dotTask='yes';c.node.dataset.state='unobserved';mutation()
assert.equal(rays().length,4);const incoming=rays().at(-1);assert.equal(pulse(incoming).style.display,'')
assert.match(incoming.all().find(x=>x.cls.includes('beamMain')).attrs.d,/^M639 109 C/)
assert.equal(pulse(rays()[0]).style.display,'none') // unrelated waiting T-0002
assert.equal(pulse(rays()[1]).style.display,'') // exact Dot T-0003; T-0004 independent observed
dock.remove();delete c.node.dataset.dotTask;mutation();assert.equal(pulse(incoming).style.display,'none');assert.equal(pulse(rays()[1]).style.display,'none')
c.node.dataset.roleTask='yes';mutation();assert.equal(pulse(rays()[1]).style.display,'');assert.equal(rays()[1].all().find(x=>x.cls==='signalTrail').style.display,'')
assert.equal(rays()[1].all().find(x=>x.cls==='signalTrail').attrs['stroke-width'],'8');assert.equal(pulse(rays()[1]).attrs['stroke-width'],'3.8')
c.node.dataset.state='wait';mutation();assert.equal(pulse(rays()[1]).style.display,'none');assert.equal(rays()[1].all().find(x=>x.cls==='signalTrail').style.display,'none')
delete c.node.dataset.roleTask;mutation()

assert.deepEqual(M.connectorDelta(new Map([['x',1],['y',2]]),new Map([['y',1],['z',2]])),{added:['z'],removed:['x'],retained:['y']})
assert.deepEqual(M.connectorDelta(new Map(),new Map([['y',1]]),false),{added:[],removed:[],retained:[]})
assert.deepEqual(M.flipVector({left:10,top:3},{left:1,top:2}),{x:9,y:1});assert.equal(M.flipVector({left:10,top:3},{left:11,top:3}),null)
assert.match(M.connectorPath([50,20],[100,100],1),/^M50 20 C/);assert.match(M.connectorPath([50,20],[100,100],1,true,12),/ Q/)
const old=new Map([['T-0001',{zone:'map',state:'RUNNING'}],['T-0002',{zone:'owner',state:'REVIEW'}]]),next=new Map([['T-0002',{zone:'map',state:'event-wait'}],['T-0003',{zone:'map',state:'QUEUED'}]])
assert.deepEqual(M.transitionDelta(old,next,new Map([['T-0001','COMPLETED']])),{arrivals:['T-0003'],handoffs:['T-0002'],departures:['T-0001']})
assert.deepEqual(M.transitionDelta(next,next,new Map()),{arrivals:[],handoffs:[],departures:[]})
assert.deepEqual(M.transitionDelta(old,next,new Map(),false),{arrivals:[],handoffs:[],departures:[]})
console.log('PASS stable actual SVG nodes; no endpoint circles; simultaneous additions/removal; dim wait; no repeat on polling; reduced motion/hidden reset; geometry and lifecycle')

;(()=>{
 // Two roles on separate explicit plan IDs; T1 participates in both plans.
 const time=Date.now(),T1={id:'T-0101',status:'RUNNING',path:'tasks/one.md'},T2={id:'T-0102',status:'RUNNING',path:'tasks/two.md'};
 const working=[{taskId:T1.id,task:T1,activePlanIds:['P-0101','P-0102']},{taskId:T2.id,task:T2,activePlanIds:['P-0102']}];
 const mkRole=(role,task_id,plan_id)=>({role,source:'role-v1',name:role,phase:'start',started:time-1000,heartbeat:time-1000,task_id,plan_id});
 const roles=M.selectMapRoles([mkRole('analyst',T1.id,'P-0101'),mkRole('developer',T2.id,'P-0102')],time,working,true);
 assert.equal(roles.byTask.get(T1.id)[0].planId,'P-0101');
 assert.equal(roles.byTask.get(T2.id)[0].planId,'P-0102');
 // Mirror the actual SSR attributes: role-plan computed globally for each plan; role-task boolean per task.
 const p1g=new Element('div','mapGroup'),p2g=new Element('div','mapGroup');p1g.side=-1;p2g.side=-1;
 const p1=new Element('button','mapPlan',{x:50,y:80,width:160,height:40}),p2=new Element('button','mapPlan',{x:250,y:80,width:160,height:40});
 p1.dataset={plan:'P-0101',state:'wait',rolePlan:'yes'};p2.dataset={plan:'P-0102',state:'wait',rolePlan:'yes'};
 p1g.append(p1);p2g.append(p2);scene.append(p1g);scene.append(p2g);
 const t1=mk(T1.id,'unobserved',70,465,'P-0101,P-0102'),t2=mk(T2.id,'unobserved',250,465,'P-0102');
 t1.node.dataset.roleTask='yes';t2.node.dataset.roleTask='yes';
 const plans=[{id:'P-0101'},{id:'P-0102'}];
 t1.node.dataset.rolePlans=M.eligibleRolePlanIds(working[0],roles.byTask.get(T1.id),plans).join(',');
 t2.node.dataset.rolePlans=M.eligibleRolePlanIds(working[1],roles.byTask.get(T2.id),plans).join(',');
 assert.equal(t1.node.dataset.rolePlans,'P-0101');assert.equal(t2.node.dataset.rolePlans,'P-0102');
 assert.deepEqual(M.eligibleRolePlanIds(working[0],roles.byTask.get(T1.id),[{id:'P-0101',wait:{kind:'event'}}]),[]);
 assert.deepEqual(M.eligibleRolePlanIds(working[0],roles.byTask.get(T1.id),[{id:'P-0101',waiting:{on:'owner'}}]),[]);
 assert.deepEqual(M.eligibleRolePlanIds({...working[0],task:{...T1,status:'REVIEW'}},roles.byTask.get(T1.id),plans),[]);
 listeners.get('media:change')();tick();
 // Plan2 left side x=249 y=99; T1 right edge x=269 y=496. No role scoped to P2/T1.
 const edge=rays().find(e=>{const d=e.all().find(x=>x.cls.includes('beamMain'))?.attrs.d;return d?.startsWith('M249 99 C')&&d?.endsWith('269 496')});
 assert.ok(edge,'actual cross-plan relation located');
 console.log('role P1/T1 and P2/T2, P2/T1 pulse='+ (pulse(edge).style.display===''));
 assert.equal(pulse(edge).style.display,'none','role energy leaked from other task/plan');
 const actual=rays().find(e=>{const d=e.all().find(x=>x.cls.includes('beamMain'))?.attrs.d;return d?.startsWith('M49 99 C')&&d?.endsWith('269 496')});
 assert.ok(actual,'scoped P1/T1 edge');assert.equal(pulse(actual).style.display,'');
 const other=rays().find(e=>{const d=e.all().find(x=>x.cls.includes('beamMain'))?.attrs.d;return d?.startsWith('M249 99 C')&&d?.endsWith('449 496')});
 assert.ok(other,'scoped P2/T2 edge');assert.equal(pulse(other).style.display,'');
})()
