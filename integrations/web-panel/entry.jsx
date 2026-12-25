import React, {useState, useEffect, useRef} from 'react';
import {createRoot} from 'react-dom/client';
import {BalancesPanel} from './panel.js';
const h=React.createElement;
async function api(path,kind='read') {
  const res=await fetch('/api/file?path='+encodeURIComponent(path)+'&kind='+kind,{cache:'no-store',credentials:'same-origin'});
  if(!res.ok) throw new Error('Недоступно ('+res.status+')');
  return res.json();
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
function App() {
 const [file,setFile]=useState(null),[theme,setTheme]=useState(()=>localStorage.getItem('aihub-web-theme')||'light');
 const [health,setHealth]=useState('checking'), [refresh,setRefresh]=useState(0), req=useRef(0), dialog=useRef(null);
 useEffect(()=>{document.documentElement.dataset.theme=theme;localStorage.setItem('aihub-web-theme',theme)},[theme]);
 useEffect(()=>{ let active=true; const check=()=>fetch('/api/health',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json()}).then(d=>{if(active)setHealth(d.ready?'ok':'partial')}).catch(()=>{if(active)setHealth('offline')});check();const timer=setInterval(check,15000);return()=>{active=false;clearInterval(timer)}},[]);
 useEffect(()=>{if(file && dialog.current&&!dialog.current.open)dialog.current.showModal();else if(!file&&dialog.current?.open)dialog.current.close()},[file]);
 const openTask=async item=>{const path=item?.path;if(!path)return;const id=++req.current;setFile({path,loading:true});try{let d=await api(path);if(req.current===id)setFile({path,text:d.text})}catch(e){if(req.current===id)setFile({path,error:'Документ недоступен или не входит в список разрешённых файлов.'})}};
 const close=()=>{req.current++;setFile(null)};
 const icon=(symbol)=>h('span',{'aria-hidden':'true',className:'head-icon'},symbol);
 return h('div',{className:'app-shell'},
 h('header',{className:'app-header'},
 h('div',{className:'brand'},h('div',{className:'brand-mark','aria-hidden':'true'},h('svg',{width:'27',height:'27',viewBox:'0 0 32 32',fill:'none'},h('path',{d:'M7 23L16 6l9 17M11 17h10M7 23h5m8 0h5',stroke:'currentColor',strokeWidth:2.4,strokeLinecap:'round',strokeLinejoin:'round'}))),h('div',null,h('h1',null,'AI-Hub'),h('p',null,'Рабочая панель'))),
 h('div',{className:'header-actions'},h('span',{className:'connection '+health,role:'status'},h('i'),health==='ok'?'Локально':health==='partial'?'Не все данные':health==='offline'?'Нет связи':'Проверка'),
 h('button',{className:'icon-button',title:'Обновить панель', 'aria-label':'Обновить панель',onClick:()=>setRefresh(x=>x+1)},icon('↻')),
 h('button',{className:'icon-button',title:theme==='dark'?'Светлая тема':'Тёмная тема','aria-label':'Сменить тему',onClick:()=>setTheme(x=>x==='dark'?'light':'dark')},icon(theme==='dark'?'☀':'☾')))),
 h('main',{className:'main'},h(BalancesPanel,{key:refresh,remote,sessionId:'local-web',openTask,readObservation})),
 h('dialog',{ref:dialog,className:'doc-dialog',onCancel:close,onClose:close},file&&h(React.Fragment,null,
 h('header',{className:'doc-head'},h('div',null,h('div',{className:'doc-label'},'Документ AI-Hub · только чтение'),h('strong',null,file.path)),
 h('button',{className:'icon-button',type:'button','aria-label':'Закрыть документ',onClick:close},'×')),
 h('section',{className:'doc-body'},file.loading?h('p',{role:'status'},'Загрузка…'):file.error?h('p',{role:'alert'},file.error):h('pre',null,file.text)))));
}
createRoot(document.getElementById('root')).render(h(App));
