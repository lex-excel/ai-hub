import {createHash} from 'node:crypto';
import {lstatSync,opendirSync,realpathSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {bounded} from './signal-io';

const TTL=120_000, TERMINAL_VIEW=86_400_000, MAX_FILES=512, MAX_SCAN=4096;
const FILE=/^execution-([a-f0-9]{32})\.json$/;
const TASK=/^T-[0-9]{4,8}$/, PLAN=/^P-[0-9]{4,8}$/;
const ROLE=/^[a-z][a-z-]{0,39}$/;
const CLIENT=new Set([null,'dot','codex','deepseek','claude','opencode','local','other']);
const KEYS='client,evidence,execution,heartbeat,phase,plan_id,role,source,started,task_id';
export type Execution={source:'coordinator-execution-v1';role:string;source_role?:string;phase:'start'|'heartbeat'|'done'|'error';task_id:string;plan_id:string|null;client:string|null;started:number;heartbeat:number;evidence:'observed-running'|'callback';execution_id:string;freshness:'fresh'|'stale'|'terminal'};
export type Coverage='ok'|'partial'|'unavailable';

class NotInitialized extends Error {}
function scan(root:string,parts:string[],limit:number,allowMissing=false){
  const anchor=resolve(root),dirs=[anchor,...parts.map((_,i)=>join(anchor,...parts.slice(0,i+1)))];
  function identity(p:string){const s=lstatSync(p,{bigint:true});if(!s.ino||!s.isDirectory()||s.isSymbolicLink()||realpathSync.native(p).toLowerCase()!==p.toLowerCase())throw Error('unsafe directory');return s;}
  const before:ReturnType<typeof identity>[]=[];
  for(let i=0;i<dirs.length;i++){try{before.push(identity(dirs[i]!));}catch(e){
    if(allowMissing&&i>0&&(e as NodeJS.ErrnoException).code==='ENOENT'&&dirs.slice(0,i).every((p,j)=>{const s=identity(p);return s.ino===before[j]!.ino&&s.dev===before[j]!.dev;}))throw new NotInitialized();
    throw e;
  }}
  const folder=dirs.at(-1)!;const directory=opendirSync(folder), names:string[]=[];
  try{let entry;while((entry=directory.readSync())!==null){if(names.length>=limit)throw Error('scan bound');names.push(entry.name);}}finally{directory.closeSync();}
  if(dirs.some((p,i)=>{const s=identity(p);return s.ino!==before[i]!.ino||s.dev!==before[i]!.dev;}))throw Error('directory changed');
  return names;
}
function fields(root:string,folder:'tasks'|'plans',id:string){
  const names=()=>scan(root,[folder],MAX_SCAN*4).filter(n=>{const lower=n.toLowerCase(),base=id.toLowerCase();return lower===base+'.md'||lower.startsWith(base+'-')&&lower.endsWith('.md');}).sort();
  const list=names();if(list.length!==1)throw Error('ambiguous card');
  // Exact card filename can be Cyrillic. Dedicated bounded-card validation never permits path separators or ADS.
  const raw=bounded(root,[folder,list[0]!],2*1024*1024,false,true).replace(/^\uFEFF/,'');
  if(JSON.stringify(list)!==JSON.stringify(names()))throw Error('card membership changed');
  const front=/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(raw)?.[1];if(front===undefined)throw Error('card header');
  const result:Record<string,string>={};for(const line of front.split(/\r?\n/)){const i=line.indexOf(':');if(i<0)continue;const key=line.slice(0,i);if(key==='id'||key==='tasks'){if(Object.hasOwn(result,key))throw Error('duplicate card metadata');result[key]=line.slice(i+1).trim();}}
  if(result.id!==id)throw Error('card identity');return result;
}
function links(root:string,task:string,plan:string|null){fields(root,'tasks',task);if(plan!==null&&!fields(root,'plans',plan).tasks?.split(/[,\s]+/).includes(task))throw Error('plan link');}
export function parseExecution(raw:string,handle:string,allowed:ReadonlySet<string>,now:number):Execution{
  // Writer emits only flat ASCII scalar fields; reject escaped keys and duplicate fields before JSON.parse.
  if(raw.includes('\\'))throw Error('escaped fields');
  const keys=[...raw.matchAll(/"([a-z_]+)"\s*:/g)].map(m=>m[1]);
  if(keys.length!==10||new Set(keys).size!==10)throw Error('duplicate or missing fields');
  const e=JSON.parse(raw);if(!e||typeof e!=='object'||Array.isArray(e)||Object.keys(e).sort().join(',')!==KEYS||e.execution!==handle||!/^[a-f0-9]{32}$/.test(handle)||e.source!=='coordinator-execution-v1'||typeof e.role!=='string'||!ROLE.test(e.role)||!allowed.has(e.role)||typeof e.task_id!=='string'||!TASK.test(e.task_id)||!(e.plan_id===null||typeof e.plan_id==='string'&&PLAN.test(e.plan_id))||!CLIENT.has(e.client))throw Error('schema');
  const active=e.phase==='start'||e.phase==='heartbeat',terminal=e.phase==='done'||e.phase==='error';
  if(!(active||terminal)||e.evidence!==(active?'observed-running':'callback')||!Number.isSafeInteger(e.started)||!Number.isSafeInteger(e.heartbeat)||e.started<=0||e.heartbeat<e.started||e.heartbeat>now||(e.phase==='start'&&e.started!==e.heartbeat)||(e.phase==='heartbeat'&&e.started===e.heartbeat))throw Error('invalid observation');
  const {execution:_,...projected}=e;
  return {...projected,execution_id:createHash('sha256').update('role-execution:'+handle,'ascii').digest('hex'),freshness:terminal?'terminal':now-e.heartbeat<TTL?'fresh':'stale'};
}
export function executionSnapshot(root:string,allowed:ReadonlySet<string>,now=Date.now(),retired:ReadonlyMap<string,string>=new Map()){
  const sources=new Set([...allowed,...retired.keys()]);
  const rows=new Map<string,Execution[]>();for(const role of allowed)rows.set(role,[]);
  let names:string[],malformed=false;try{const all=scan(root,['storage','role-signals'],MAX_SCAN,true);names=all.filter(n=>FILE.test(n));if(names.length>MAX_FILES)throw Error('file cap');malformed=all.some(n=>n.toLowerCase().startsWith('execution-')&&!FILE.test(n)&&n!=='execution-index.lock'&&!/^execution-[a-f0-9]{32}\.lock$/.test(n));}
  catch(e){return {rows,coverage:(e instanceof NotInitialized?'ok':'unavailable') as Coverage};}
  let coverage:Coverage=malformed?'partial':'ok';const checked=new Map<string,boolean>();const latest=new Map<string,Execution>();
  for(const name of names){try{
    const handle=FILE.exec(name)![1]!,rawRecord=parseExecution(bounded(root,['storage','role-signals',name],1024),handle,sources,now);
    const canonical=retired.get(rawRecord.role)??rawRecord.role;
    if(!allowed.has(canonical))throw Error('invalid projected role');
    const record:Execution=retired.size&&canonical==='technician'?{...rawRecord,role:canonical,source_role:rawRecord.role}:rawRecord;
    const k=scopeKey(record),old=latest.get(k);if(!old||attemptCompare(record,old)>0)latest.set(k,record);else if(attemptCompare(record,old)===0&&record.execution_id!==old.execution_id)coverage='partial';
    if(record.freshness==='terminal'&&now-record.heartbeat>=TERMINAL_VIEW)continue;
    const key=record.task_id+'|'+(record.plan_id??'');if(!checked.has(key)){try{links(root,record.task_id,record.plan_id);checked.set(key,true);}catch{checked.set(key,false);}}
    if(!checked.get(key))throw Error('invalid link');rows.get(record.role)!.push(record);
  }catch{coverage='partial';}}
  for(const [role,row] of rows)rows.set(role,row.filter(r=>r.freshness==='terminal'||latest.get(scopeKey(r))===r).sort((a,b)=>b.heartbeat-a.heartbeat||b.execution_id.localeCompare(a.execution_id)));
  return {rows,coverage};
}
const scopeKey=(r:Execution)=>JSON.stringify([r.source_role??r.role,r.task_id,r.plan_id,r.client]);
const attemptCompare=(a:Execution,b:Execution)=>a.started-b.started||a.heartbeat-b.heartbeat||Number(a.freshness==='terminal')-Number(b.freshness==='terminal');
export function summarizeExecution(rows:Execution[],coverage:Coverage,scheduled:string,ref:string){
  const latest=new Map<string,Execution>();for(const r of rows){const k=scopeKey(r),old=latest.get(k);if(!old||attemptCompare(r,old)>0)latest.set(k,r);else if(attemptCompare(r,old)===0&&r.execution_id!==old.execution_id)coverage='partial';}
  rows=rows.filter(r=>r.freshness==='terminal'||latest.get(scopeKey(r))===r);
  const active=coverage==='ok'?rows.filter(r=>r.freshness==='fresh'):[];
  const stale=coverage==='ok'?rows.filter(r=>r.freshness==='stale'):[];
  const terminal=coverage==='ok'?rows.filter(r=>r.freshness==='terminal'):[];
  const warning=coverage==='partial'?'Часть сигналов недоступна':coverage==='unavailable'?'Источник выполнений недоступен':'';
  const shown=active.length?active:stale.length?stale:terminal.slice(0,1);
  const refs=shown.slice(0,6).map(r=>[r.task_id,r.plan_id,r.client].filter(Boolean).join(' · '));
  if(shown.length>6)refs.push(`+${shown.length-6}`);
  // Scheduled role-v1 is independent: an explicit stale run never cancels a valid scheduled signal.
  const label=active.length||scheduled==='Работает'?'Работает':warning?scheduled:stale.length?'Сигнал устарел':scheduled!=='Нет подтверждения'?scheduled:terminal.length?(terminal[0]!.phase==='done'?'Завершено':'Ошибка'):'Нет подтверждения';
  const title=active.length?`Работает · ${active.length} вып.`:warning&&scheduled!=='Работает'?`${label} · ${warning}`:label;
  const detail=[shown.length?'По наблюдению Координатора':'',...refs,warning,scheduled!=='Нет подтверждения'?`Штатный сигнал: ${[scheduled,ref].filter(Boolean).join(' · ')}`:''].filter(Boolean).join('; ');
  // Hash stable set of public projections once per actual set/phase (no heartbeat timestamp; no handles).
  const key=shown.length?createHash('sha256').update(shown.map(r=>r.execution_id+':'+(r.freshness==='fresh'?'active':r.phase+':'+r.freshness)).sort().join('|')+'|'+scheduled+'|'+ref).digest('hex'):null;
  return {label,title,detail,key};
}

// Dot is a task attribution only, not role telemetry. Match the local Python
// projection's latest-attempt precedence, including old terminal receipts.
const DOT_FILE=/^dot-work-([a-f0-9]{32})\.json$/;
const DOT_KEYS='execution,heartbeat,phase,plan_id,role,source,started,task_id';
type DotEvent={execution:string;heartbeat:number;phase:'start'|'heartbeat'|'done'|'error';plan_id:string|null;role:'dot-work';source:'coordinator-report';started:number;task_id:string|null};
export type DotAttribution='fresh'|'saved';
const dotTerminal=(e:DotEvent)=>e.phase==='done'||e.phase==='error';
function parseDot(raw:string,name:string,now:number):DotEvent{
  if(raw.includes('\\'))throw Error('escaped fields');
  const keys=[...raw.matchAll(/"([a-z_]+)"\s*:/g)].map(m=>m[1]);
  if(keys.length!==8||new Set(keys).size!==8)throw Error('duplicate fields');
  const e=JSON.parse(raw);
  if(!e||typeof e!=='object'||Array.isArray(e)||Object.keys(e).sort().join(',')!==DOT_KEYS||typeof e.execution!=='string'||!/^[a-f0-9]{32}$/.test(e.execution)||(name!=='dot-work.json'&&DOT_FILE.exec(name)?.[1]!==e.execution)||e.role!=='dot-work'||e.source!=='coordinator-report'||!['start','heartbeat','done','error'].includes(e.phase)||!(e.task_id===null||typeof e.task_id==='string'&&TASK.test(e.task_id))||!(e.plan_id===null||typeof e.plan_id==='string'&&PLAN.test(e.plan_id))||!Number.isSafeInteger(e.started)||!Number.isSafeInteger(e.heartbeat)||e.started<=0||e.heartbeat<e.started||e.heartbeat>now||e.phase==='start'&&e.started!==e.heartbeat||e.phase==='heartbeat'&&e.started===e.heartbeat)throw Error('Dot schema');
  return e;
}
export function dotAttributions(root:string,now=Date.now()):Map<string,DotAttribution>{
  // Fail closed for any partial inventory: old receipts can suppress an active winner.
  try{
    const inventory=()=>{const all=scan(root,['storage','role-signals'],MAX_SCAN,true);const names=all.filter(n=>n==='dot-work.json'||DOT_FILE.test(n)).sort();if(names.length>MAX_FILES||all.some(n=>n.toLowerCase().startsWith('dot-work')&&n!=='dot-work.lock'&&n!=='dot-work.json'&&!DOT_FILE.test(n)))throw Error('Dot namespace');return names;};
    const names=inventory(),seen=new Set<string>(),fresh=new Set<string>(),latest=new Map<string,{e:DotEvent;tie:boolean}>();
    const key=(e:DotEvent)=>e.task_id??('standalone:'+(e.plan_id??''));
    const compare=(a:DotEvent,b:DotEvent)=>a.started-b.started||a.heartbeat-b.heartbeat||Number(dotTerminal(a))-Number(dotTerminal(b));
    for(const name of names){const e=parseDot(bounded(root,['storage','role-signals',name],1024),name,now);if(seen.has(e.execution))throw Error('duplicate Dot identity');seen.add(e.execution);const k=key(e),old=latest.get(k);
      const rank=old?compare(e,old.e):1;if(rank>0)latest.set(k,{e,tie:false});else if(rank===0&&old)old.tie=true;
      if(!dotTerminal(e)&&now-e.heartbeat<TTL){if(fresh.has(k))throw Error('duplicate active Dot task');fresh.add(k);if(e.task_id!==null)links(root,e.task_id,e.plan_id);else if(e.plan_id!==null)fields(root,'plans',e.plan_id);}
    }
    const result=new Map<string,DotAttribution>();for(const {e,tie} of latest.values())if(!tie&&e.task_id!==null&&!dotTerminal(e)){try{links(root,e.task_id,e.plan_id);}catch{if(now-e.heartbeat<TTL)throw Error('fresh Dot link');continue;}result.set(e.task_id,now-e.heartbeat<TTL?'fresh':'saved');}
    if(JSON.stringify(names)!==JSON.stringify(inventory()))throw Error('Dot membership changed');return result;
  }catch{return new Map();}
}
