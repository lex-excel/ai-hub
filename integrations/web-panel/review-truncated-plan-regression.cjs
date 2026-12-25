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
 querySelector(q){if(q==='.ahpc-core canvas')return this.all().find(x=>x.tag==='canvas');if(q==='.ahpc-core svg')return this.all().find(x=>x.attrs.core==='yes');if(q==='.threads')return this.all().find(x=>x.cls==='threads');if(q==='.ahpc-branch')return this.all().find(x=>x.cls==='ahpc-branch');return null}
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
assert.deepEqual(M.connectorDelta(new Map([['x',1],['y',2]]),new Map([['y',1],['z',2]])),{added:['z'],removed:['x'],retained:['y']})
assert.deepEqual(M.connectorDelta(new Map(),new Map([['y',1]]),false),{added:[],removed:[],retained:[]})
assert.deepEqual(M.flipVector({left:10,top:3},{left:1,top:2}),{x:9,y:1});assert.equal(M.flipVector({left:10,top:3},{left:11,top:3}),null)
assert.match(M.connectorPath([50,20],[100,100],1),/^M50 20 C/);assert.match(M.connectorPath([50,20],[100,100],1,true,12),/ Q/)
const old=new Map([['T-0001',{zone:'map',state:'RUNNING'}],['T-0002',{zone:'owner',state:'REVIEW'}]]),next=new Map([['T-0002',{zone:'map',state:'event-wait'}],['T-0003',{zone:'map',state:'QUEUED'}]])
assert.deepEqual(M.transitionDelta(old,next,new Map([['T-0001','COMPLETED']])),{arrivals:['T-0003'],handoffs:['T-0002'],departures:['T-0001']})
assert.deepEqual(M.transitionDelta(next,next,new Map()),{arrivals:[],handoffs:[],departures:[]})
assert.deepEqual(M.transitionDelta(old,next,new Map(),false),{arrivals:[],handoffs:[],departures:[]})
console.log('PASS stable actual SVG nodes; no endpoint circles; simultaneous additions/removal; dim wait; no repeat on polling; reduced motion/hidden reset; geometry and lifecycle')

;(async()=>{
 reduced=false;
 const planGroup=new Element('div','mapGroup');planGroup.side=-1;
 const plan=new Element('button','mapPlan',{x:80,y:95,width:200,height:50});
 plan.dataset={plan:'P-0001',state:'wait'};
 planGroup.append(plan);scene.append(planGroup);
 assert.equal(M.completePlanSnapshot({plans:{items:[],total:0,owner_total:0}}),true);
 assert.equal(M.completePlanSnapshot({plans:{items:[{id:'P-0001'}],total:1,owner_total:1}}),false);
 assert.equal(M.completePlanSnapshot({plans:{items:[{id:'P-0001'},{id:'P-0001'}],total:2,owner_total:0}}),false);
 assert.equal(M.completePlanSnapshot({plans:{items:[],total:'0',owner_total:0}}),false);
 const full={open_tasks:{items:[],total:0},plans:{items:[{id:'P-0001'}],total:1,owner_total:0}};
 const partial={open_tasks:{items:[],total:0},plans:{items:[],total:1,owner_total:0}};
 scene.dataset.motionReady=M.completeMotionSnapshot(full)?'yes':'no';
 listeners.get('media:change')();tick();
 const oldPlanRay=rays().at(-1);assert.equal(oldPlanRay.attrs['data-enter'],undefined);
 planGroup.remove();
 scene.dataset.motionReady=M.completeMotionSnapshot(partial)?'yes':'no';
 mutation();
 const falseLeave=oldPlanRay.attrs['data-leave']==='yes';
 await new Promise(resolve=>setTimeout(resolve,925));
 scene.append(planGroup);
 scene.dataset.motionReady=M.completeMotionSnapshot(full)?'yes':'no';mutation();
 const falseArrival=rays().at(-1).attrs['data-enter']==='yes';
 console.log('partial plans='+partial.plans.items.length+'/'+partial.plans.total+' motionReady='+M.completeMotionSnapshot(partial)+' falseLeave='+falseLeave+' falseArrival='+falseArrival);
 assert.equal(falseLeave,false,'truncated plan snapshot falsely animates departure');
 assert.equal(falseArrival,false,'existing plan falsely animates arrival');
})().catch(e=>{console.error(e);process.exitCode=1});
