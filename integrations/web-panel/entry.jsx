import React, {useState, useEffect, useRef} from 'react';
import {createRoot} from 'react-dom/client';
import {BalancesPanel} from './panel.js';
import {Coordination,createDisplayProjection,pollVisible,validTaskSnapshot,lastKnownTaskSnapshot} from './coordination.js';
const h=React.createElement;
// Conditional reads are same-origin, in-memory only. Never replay a cached value after a failed read.
const conditionalPaths=new Set(['balances','tasks','spend','economy','agents','attention','queue','projects','version','goals'].map(x=>'storage/'+x+'.json'));
const snapshotMemory=new Map();let snapshotEpoch=0;
function clearSnapshotMemory(){snapshotEpoch++;snapshotMemory.clear()}
const etagOk=e=>typeof e==='string'&&/^"[0-9a-f]{64}"$/.test(e);
async function api(path,kind='read',signal) {
  const conditional=kind==='read'&&conditionalPaths.has(path), previous=conditional?snapshotMemory.get(path):null,epoch=snapshotEpoch;
  try{
    const res=await fetch('/api/file?path='+encodeURIComponent(path)+'&kind='+kind,{cache:'no-store',credentials:'same-origin',signal,
      ...(previous?{headers:{'If-None-Match':previous.etag}}:{})});
    if(res.status===304&&previous&&res.headers.get('ETag')===previous.etag)return previous.value;
    if(!res.ok) throw new Error('Недоступно ('+res.status+')');
    const value=await res.json();
    if(conditional&&epoch===snapshotEpoch){const etag=res.headers.get('ETag');
      if(etagOk(etag)&&typeof value.text==='string'&&value.text.length<=2*1024*1024)snapshotMemory.set(path,{etag,value});
      else snapshotMemory.delete(path);
    }
    return value;
  }catch(error){if(conditional&&epoch===snapshotEpoch)snapshotMemory.delete(path);throw error;}
}

async function readObservation(signal) {
  const res=await fetch('/api/coordination',{cache:'no-store',credentials:'same-origin',signal});
  if(!res.ok) throw new Error('Источник событий недоступен');
  return res.json();
}
const remote={workspaceFiles:{
  read:(_session,path)=>api(path),
  stat:(_session,path)=>api(path,'stat')
},session:{openWorkspacePath:()=>Promise.resolve({ok:false})}};
function App({enterDisplay}) {
 const [file,setFile]=useState(null);
 const [health,setHealth]=useState('checking'), [refresh,setRefresh]=useState(0), req=useRef(0), dialog=useRef(null);
 useEffect(()=>{ let active=true; const check=()=>fetch('/api/health',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json()}).then(d=>{if(active)setHealth(d.ready?'ok':'partial')}).catch(()=>{if(active)setHealth('offline')});check();const timer=setInterval(check,15000);return()=>{active=false;clearInterval(timer)}},[]);
 useEffect(()=>{if(file && dialog.current&&!dialog.current.open)dialog.current.showModal();else if(!file&&dialog.current?.open)dialog.current.close()},[file]);
 const openTask=async item=>{const path=item?.path;if(!path)return;const id=++req.current;setFile({path,loading:true});try{let d=await api(path);if(req.current===id)setFile({path,text:d.text})}catch(e){if(req.current===id)setFile({path,error:'Документ недоступен или не входит в список разрешённых файлов.'})}};
 const close=()=>{req.current++;setFile(null)};
 const icon=(symbol)=>h('span',{'aria-hidden':'true',className:'head-icon'},symbol);
 return h('div',{className:'app-shell'},
 h('header',{className:'app-header'},
 h('div',{className:'brand'},h('div',{className:'brand-mark','aria-hidden':'true'},h('svg',{width:'27',height:'27',viewBox:'0 0 32 32',fill:'none'},h('path',{d:'M7 23L16 6l9 17M11 17h10M7 23h5m8 0h5',stroke:'currentColor',strokeWidth:2.4,strokeLinecap:'round',strokeLinejoin:'round'}))),h('div',null,h('h1',null,'AI-Hub'),h('p',null,'Рабочая панель'))),
 h('div',{className:'header-actions'},h('button',{type:'button',className:'display-enter',onClick:enterDisplay},'Режим демонстрации'),h('span',{className:'connection '+health,role:'status'},h('i'),health==='ok'?'Локально':health==='partial'?'Не все данные':health==='offline'?'Нет связи':'Проверка'),
 h('button',{className:'icon-button',title:'Обновить панель', 'aria-label':'Обновить панель',onClick:()=>setRefresh(x=>x+1)},icon('↻')))),
 h('main',{className:'main'},h(BalancesPanel,{refresh,remote,sessionId:'local-web',openTask,readObservation})),
 h('dialog',{ref:dialog,className:'doc-dialog','aria-labelledby':'document-title',onCancel:close,onClose:close},file&&h(React.Fragment,null,
 h('header',{className:'doc-head'},h('div',null,h('div',{className:'doc-label'},'Документ AI-Hub · только чтение'),h('strong',{id:'document-title'},file.path)),
 h('button',{className:'icon-button',type:'button','aria-label':'Закрыть документ',onClick:close},'×')),
 h('section',{className:'doc-body'},file.loading?h('p',{role:'status'},'Загрузка…'):file.error?h('p',{role:'alert'},file.error):h('pre',null,file.text)))));
}
const displayRequested=()=>new URLSearchParams(location.search).get('display')==='1';
function setDisplayUrl(on){const url=new URL(location.href);if(on)url.searchParams.set('display','1');else url.searchParams.delete('display');history.replaceState(null,'',url.pathname+url.search);}
function Presentation({exitDisplay,fullscreen,fullError,requestFull}){
  const projection=useRef(null);if(!projection.current)projection.current=createDisplayProjection();
  const p=projection.current, [tasks,setTasks]=useState(null), [loading,setLoading]=useState(true), [taskReadStatus,setTaskReadStatus]=useState('loading');
  const observe=React.useCallback(async signal=>p.observation(await readObservation(signal)),[p]);
  // In public display mode the retained conditional value is already anonymized, never raw task text.
  useEffect(()=>{let memory=null;return pollVisible(async signal=>{
    const previous=memory;
    try{
      const res=await fetch('/api/file?path='+encodeURIComponent('storage/tasks.json')+'&kind=read',{cache:'no-store',credentials:'same-origin',signal,
        ...(previous?{headers:{'If-None-Match':previous.etag}}:{})});
      if(res.status===304&&previous&&res.headers.get('ETag')===previous.etag)return previous.value;
      if(!res.ok)throw Error();const value=await res.json(),snapshot=JSON.parse(value.text);if(!validTaskSnapshot(snapshot))throw Error();
      const projected=p.snapshot(snapshot),etag=res.headers.get('ETag');memory=etagOk(etag)?{etag,value:projected}:null;return projected;
    }catch(error){memory=null;throw error;}
  },v=>{setTasks(v);setTaskReadStatus('ok');setLoading(false)},()=>{setTaskReadStatus('unavailable');setLoading(false)},{interval:4000,timeout:7000});},[p]);
  return h('div',{className:'display-shell'},
    h('header',{className:'display-head'},h('div',{className:'display-brand'},h('strong',null,'AI-Hub'),h('span',null,'Режим демонстрации · скрыты названия и финансовые данные')),
      h('nav',{'aria-label':'Управление демонстрацией'},
        !fullscreen&&h('button',{type:'button',className:'display-action',onClick:requestFull},'На весь экран'),
        h('button',{type:'button',className:'display-action display-exit',onClick:exitDisplay},'Выйти'))),
    fullError&&h('p',{className:'display-help',role:'status'},'Полноэкранный режим недоступен. Нажмите F11 в браузере.'),
    h('main',{className:'display-main'},h(Coordination,{tasks:lastKnownTaskSnapshot(tasks,taskReadStatus),tasksLoading:loading,readObservation:observe,displayProjection:p})),
    h('footer',{className:'display-foot'},'Карточки обезличены · F11 — полный экран'));
}
function Root(){
  const [display,setDisplay]=useState(displayRequested),[fullscreen,setFullscreen]=useState(!!document.fullscreenElement),[fullError,setFullError]=useState(false);
  const requestFull=()=>{setFullError(false);try{if(!document.documentElement.requestFullscreen){setFullError(true);return}document.documentElement.requestFullscreen().catch(()=>setFullError(true))}catch{setFullError(true)}};
  useEffect(()=>{document.title=display?'AI-Hub Display':'AI-Hub · Рабочая панель'},[display]);
  const enter=()=>{clearSnapshotMemory();setDisplayUrl(true);setDisplay(true);requestFull()};
  const exit=()=>{clearSnapshotMemory();setDisplayUrl(false);setDisplay(false);setFullError(false);if(document.fullscreenElement)document.exitFullscreen().catch(()=>{})};
  useEffect(()=>{const sync=()=>setFullscreen(!!document.fullscreenElement);document.addEventListener('fullscreenchange',sync);return()=>document.removeEventListener('fullscreenchange',sync)},[]);
  return display?h(Presentation,{exitDisplay:exit,fullscreen,fullError,requestFull}):h(App,{enterDisplay:enter});
}
createRoot(document.getElementById('root')).render(h(Root));
