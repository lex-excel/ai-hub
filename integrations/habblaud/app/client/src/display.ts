// Display-only privacy projection. This hides information on a monitor, not an access-control boundary.
import { OfficeStore, type EventSourceLike } from './net/store';
import { displayProjection, displayTaskCounts } from './display-projection';
import { createWorld } from './world';

function filteredStream(url:string, project:ReturnType<typeof displayProjection>, invalid:()=>void):EventSourceLike {
  const src=new EventSource(url);
  return {get readyState(){return src.readyState},close:()=>src.close(),addEventListener(type,listener){
    if(type==='snapshot')src.addEventListener(type,ev=>{
      try{const safe=project(JSON.parse((ev as MessageEvent).data));if(!safe){invalid();return;}listener(new MessageEvent('snapshot',{data:JSON.stringify(safe)}));}
      catch{invalid();}
    });else if(type==='open'||type==='error')src.addEventListener(type,listener);
    // Never deliver raw feed, notice or any other event into the presentation store.
  }};
}
const style = 'position:fixed;top:10px;left:12px;right:12px;z-index:20;display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 14px;border:1px solid #546b83;border-radius:13px;background:#142233eb;color:#edf4ff;font:600 15px system-ui;box-shadow:0 4px 18px #0005;';
const controlStyle='font:inherit;color:#edf4ff;background:#233b53;border:1px solid #60778d;border-radius:8px;padding:8px 12px;cursor:pointer;text-decoration:none;';
function button(text:string,action:()=>void){const b=document.createElement('button');b.type='button';b.textContent=text;b.addEventListener('click',action);b.style.cssText=controlStyle;return b;}
function link(text:string,url:string){const a=document.createElement('a');a.textContent=text;a.href=url;a.style.cssText=controlStyle;return a;}
export function startDisplay(){
  const worldCanvas=document.getElementById('world') as HTMLCanvasElement;
  const root=document.getElementById('ui') as HTMLElement;
  root.replaceChildren();document.title='AI-Hub · Офис';
  const bar=document.createElement('div');bar.style.cssText=style;bar.setAttribute('role','region');bar.setAttribute('aria-label','Режим показа');
  const title=document.createElement('strong');title.textContent='AI-Hub · Офис';title.style.marginRight='8px';
  const status=document.createElement('span');status.setAttribute('role','status');status.textContent='Ожидание данных';status.style.marginRight='auto';
  const full=button('На весь экран',()=>{if(document.fullscreenElement)void document.exitFullscreen().catch(()=>{});else if(document.documentElement.requestFullscreen)void document.documentElement.requestFullscreen().catch(()=>{status.textContent='Полноэкранный режим: F11'});else status.textContent='Полноэкранный режим: F11';});
  const updateFull=()=>{full.textContent=document.fullscreenElement?'Обычный экран':'На весь экран';};
  document.addEventListener('fullscreenchange',updateFull);
  bar.append(title,status,link('Ядро','http://127.0.0.1:8765/?display=1'),full,link('Выйти',location.pathname));
  root.append(bar);
  worldCanvas.style.pointerEvents='none';worldCanvas.removeAttribute('tabindex');worldCanvas.setAttribute('aria-label','Визуализация состояния офиса без деталей');
  const project=displayProjection();
  let valid=false;
  const refresh=()=>{worldCanvas.style.visibility=valid?'visible':'hidden';};
  const store=new OfficeStore({mock:false,eventSource:url=>filteredStream(url,project,()=>{valid=false;status.textContent='Данные не подтверждены';refresh();})});
  const world=createWorld(worldCanvas,store);
  world.setOptions({showNames:true,bubbles:'none',followSelected:false,theme:'auto',season:'auto'});
  const inset=()=>world.setViewInsets?.({top:bar.getBoundingClientRect().bottom+6,left:0,right:0,bottom:0});
  const ro=new ResizeObserver(inset);ro.observe(bar);inset();world.overview();refresh();
  store.on('snapshot',()=>{valid=true;const c=displayTaskCounts(store.snapshot?.agents??[]);status.textContent='В работе '+c.running+' · Ждут меня '+c.owner+' · В ожидании '+c.waiting+' · Отложенные '+c.deferred+(c.agentsWorking>0?' · ИИ работают '+c.agentsWorking:'');refresh();});
  store.on('connection',state=>{if(state!=='open'){valid=false;status.textContent='Связь недоступна';refresh();}});
  // No normal UI mount, exposed store, sidebar, details fetching or interaction. Browser F11 remains native.
  store.connect();
  addEventListener('pageshow',event=>{if(event.persisted)location.reload();});
  addEventListener('pagehide',()=>{ro.disconnect();store.disconnect();world.destroy();document.removeEventListener('fullscreenchange',updateFull);},{once:true});
}
