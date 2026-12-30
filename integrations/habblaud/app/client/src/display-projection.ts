import type { AgentInfo, AgentStatus, HubTaskWorkflow, OfficeSnapshot, RoomInfo } from '../../shared/types';
import { isOfficeSnapshot } from './net/store';

const ROLE_NAMES: Readonly<Record<string,string>> = Object.freeze({
  'ai-hub-role-conductor':'Координатор', 'ai-hub-role-analyst':'Аналитик',
  'ai-hub-role-developer':'Разработчик', 'ai-hub-role-creative-producer':'Дизайнер',
  'ai-hub-role-technician':'Сисадмин', 'ai-hub-role-auditor':'Аудитор',
});
const STATUSES = new Set<AgentStatus>(['working','waiting','idle','shell','done','offline']);
const WORKFLOWS = new Set<HubTaskWorkflow>(['running','owner','waiting','deferred','terminal','unknown']);
const num = (v:unknown, fallback=0) => typeof v==='number'&&Number.isFinite(v)?v:fallback;

export function displayProjection() {
  // IDs and captions are synthetic per page; no raw task number/session ID/path is projected.
  const rooms = new Map<string,string>(), agents = new Map<string,{id:string;name:string}>();
  let roomSeq=0,taskSeq=0,agentSeq=0;
  return (raw:unknown):OfficeSnapshot|null => {
    if(!isOfficeSnapshot(raw)||raw.meta.demo) return null;
    const safeRooms:RoomInfo[]=[];const roomIds=new Map<string,string>();
    for(const r of raw.rooms){
      if(roomIds.has(r.id))continue;
      let safe=rooms.get(r.id);
      if(!safe){safe=r.id==='ai-hub:work'?'ai-hub:work':r.id==='ai-hub:control'?'ai-hub:control':'display-room-'+(++roomSeq);rooms.set(r.id,safe);}
      roomIds.set(r.id,safe);
      const name=safe==='ai-hub:work'?'Работа':safe==='ai-hub:control'?'Контроль':r.persistent===true&&r.name==='Управление'?'Управление':'Комната '+safe.slice('display-room-'.length);
      safeRooms.push({id:safe,name,path:'',slot:num(r.slot,safeRooms.length),seed:num(r.seed)>>>0,createdAt:num(r.createdAt),...(r.persistent===true?{persistent:true as const}:{})});
    }
    const safeAgents:AgentInfo[]=[];const used=new Set<string>();const pairs=new Map<string,string>();
    for(const a of raw.agents){
      if(a.id.startsWith('demo:')||used.has(a.id)||!roomIds.has(a.roomId))continue;
      if((a.id==='backup'&&a.hubProfile===true)||(['ai-hub-role-model-watch','ai-hub-role-backup'].includes(a.id)&&a.account==='ai-hub'&&a.permanent===true))continue;
      used.add(a.id);
      const known=Object.hasOwn(ROLE_NAMES,a.id)&&(a.hubProfile===true||a.account==='ai-hub'&&a.permanent===true);
      const task=/^ai-hub-task-T-\d{4,}$/.test(a.id)&&WORKFLOWS.has(a.hubWorkflow as HubTaskWorkflow);
      let item=agents.get(a.id);
      if(!item){const n=task?++taskSeq:++agentSeq;item=known?{id:a.id,name:ROLE_NAMES[a.id]!}:task?{id:'ai-hub-task-T-'+String(n).padStart(4,'0'),name:'Задача '+n}:{id:'display-agent-'+n,name:'Агент '+n};agents.set(a.id,item);}
      if(a.kind==='sub'&&typeof a.parentId==='string')pairs.set(item.id,a.parentId);
      const status=STATUSES.has(a.status)?a.status:'offline';
      safeAgents.push({id:item.id,name:item.name,kind:'main',roomId:roomIds.get(a.roomId)!,look:a.look==='f'?'f':'m',
        role:known?item.name:task?'Задача':'Агент',sessionId:item.id,account:'display',status,
        recent:[],tasks:[],startedAt:num(a.startedAt),lastEventAt:num(a.lastEventAt),statusSince:num(a.statusSince),
        stats:{toolCalls:0,tokensIn:0,tokensOut:0,subagents:0},seed:num(a.seed)>>>0,
        ...(task?{hubWorkflow:a.hubWorkflow}:{}),...(known?{hubProfile:true as const,permanent:true as const}:{})});
    }
    for(const a of safeAgents){const sourceParent=pairs.get(a.id);const parent=sourceParent&&used.has(sourceParent)?agents.get(sourceParent):undefined;if(parent&&parent.id!==a.id){a.kind='sub';a.parentId=parent.id;}}
    return {rev:num(raw.rev),serverTime:num(raw.serverTime),rooms:safeRooms,agents:safeAgents,accounts:[],
      meta:{demo:false,sources:[],startedAt:num(raw.meta.startedAt),version:''}};
  };
}


/** Counts are based only on unique projected task avatars; executor status is separate. */
export function displayTaskCounts(rows: readonly AgentInfo[]) {
  const counts = {running:0,owner:0,waiting:0,deferred:0,agentsWorking:0};
  const used = new Set<string>();
  for(const a of rows){
    if(used.has(a.id))continue;
    used.add(a.id);
    if(/^ai-hub-task-T-\d{4,}$/.test(a.id)){
      if(a.status!=='offline'&&(a.hubWorkflow==='running'||a.hubWorkflow==='owner'||a.hubWorkflow==='waiting'||a.hubWorkflow==='deferred'))counts[a.hubWorkflow]++;
    }else if(a.status==='working')counts.agentsWorking++;
  }
  return counts;
}
