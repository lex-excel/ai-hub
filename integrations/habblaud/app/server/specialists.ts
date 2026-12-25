import {bounded} from './signal-io'
import type {Signal} from './role-state'
export const specialists=[
 ['ai-curator','Куратор ИИ','curator-events.jsonl'],['data-lineage','Путь данных','data-lineage-events.jsonl'],
 ['portal-quality','Качество порталов','portal-quality-events.jsonl'],['local-server','Локальный сервер','local-server-events.jsonl']
] as const
export function specialist(root:string,role:string):Signal|undefined {
 const spec=specialists.find(s=>s[0]===role)
 if(!spec)return
 try{
  const raw=bounded(root,['storage','office-events',spec[2]],524288,true),pos=0
  const now=Date.now(),events=new Map<string,Signal>()
  for(const line of raw.split('\n').slice(pos?1:0)){
   if(!line.trim())continue
   const obj=JSON.parse(line),{taskId:k,at:t,phase}=obj
   if(typeof k!=='string'||!k.length||k.length>160||!Number.isSafeInteger(t)||t<=0||t>now||!['start','heartbeat','done','error'].includes(phase))return
   const prev=events.get(k)
   if(prev&&(t<prev.heartbeat!||(t===prev.heartbeat&&(phase===prev.phase||['done','error'].includes(prev.phase)))))continue
   if(phase==='heartbeat'&&(!prev||!['start','heartbeat'].includes(prev.phase)))continue
   const task=obj.task_id===undefined?k:obj.task_id,plan=obj.plan_id
   events.set(k,{role,source:'office-event',phase,started:prev&&phase!=='start'?prev.started:t,heartbeat:t,
    task_id:typeof task==='string'&&/^T-[0-9]{4,8}$/.test(task)?task:null,plan_id:typeof plan==='string'&&/^P-[0-9]{4,8}$/.test(plan)?plan:null})
  }
  const live=(r:Signal)=>Number(['start','heartbeat'].includes(r.phase)&&now-r.heartbeat!<120000)
  return [...events.values()].sort((a,b)=>live(b)-live(a)||b.heartbeat!-a.heartbeat!)[0]
 }catch{return}
}
