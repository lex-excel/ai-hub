const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const source=fs.readFileSync(process.argv[2],'utf8');
const delta=source.slice(source.indexOf('export function transitionDelta'),source.indexOf('export function completeOpenSnapshot')).replace('export ','');
const flip=source.slice(source.indexOf('export function flipVector'),source.indexOf('function useNodeLifecycle')).replace('export ','');
const hook=source.slice(source.indexOf('function useNodeLifecycle'),source.indexOf('// One in-flight request per consumer'));
let refIndex=0,refs=[],effects=[],timer=0;const timers=new Map();
class Element {
 constructor(){this.children=[];this.style={setProperty(){}};this.dataset={};this.classList={add(){},remove(){}};this.rect={left:10,top:10,width:100,height:20};}
 getBoundingClientRect(){return this.rect}
 querySelector(q){return q==='strong'?{textContent:'Synthetic'}:null}
 querySelectorAll(){return this.children}
 append(x){this.children.push(x);x.parent=this}
 replaceChildren(){this.children=[]}
 remove(){if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this)}
 setAttribute(){} dispatchEvent(){}
}
const root=new Element(),host=new Element(),mapRef={current:root},ghostRef={current:host};
const env={React:{useRef(v){let k=refIndex++;return refs[k]??(refs[k]={current:v})},useLayoutEffect(fn){fn()},useEffect(fn){if(!effects.length)effects.push(fn())}},
 window:{matchMedia(){return {matches:false,addEventListener(){},removeEventListener(){}}},addEventListener(){},removeEventListener(){}},
 document:{hidden:false,createElement(){return new Element()},addEventListener(){},removeEventListener(){}},
 CustomEvent:class{},ResizeObserver:class{observe(){} disconnect(){}},
 setTimeout(fn){const id=++timer;timers.set(id,fn);return id},clearTimeout(id){timers.delete(id)}};
const use=vm.runInNewContext(delta+flip+hook+';useNodeLifecycle',env);
function render(present,state){refIndex=0;root.children=[];if(present){const x=new Element();x.dataset.id='T-0001';root.append(x)}
 const logical=new Map(present?[['T-0001',{zone:'map',state}]]:[]);
 use(mapRef,ghostRef,logical,new Map([['T-0001',state]]),true,String(timer));}
render(true,'RUNNING');render(false,'COMPLETED');assert.equal(host.children.length,1);
render(true,'RUNNING');console.log('actual hook reentry: visible real nodes='+root.children.length+' stale ghosts='+host.children.length);
assert.equal(root.children.length,1);assert.equal(host.children.length,0,'stale ghost remains on reappearance');
