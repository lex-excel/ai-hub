"""Closed set from de10917 agents/office.json. Never expose text or event IDs."""
import json,re,time
SOURCES={'ai-curator':('Куратор ИИ','curator-events.jsonl'),'data-lineage':('Путь данных','data-lineage-events.jsonl'),'portal-quality':('Качество порталов','portal-quality-events.jsonl'),'local-server-server':('Сервер local-server','local-server-server-events.jsonl')}
def specialist(root,role):
 name,file=SOURCES[role]
 base=dict(role=role,name=name,source='office-event',phase='unknown')
 try:
    p=root/'storage/office-events'/file
    from signal_io import bounded
    raw=bounded(root,p,524288,tail=True)
    pos=0
    events={}
    now=int(time.time()*1000)
    for line in raw.split(b'\n')[int(pos>0):]:
        if not line.strip():continue
        obj=json.loads(line)
        k=obj['taskId']; t=obj['at']; phase=obj['phase']
        if type(k)!=str or not 0<len(k)<=160 or type(t)!=int or not 0<t<=now or phase not in ('start','heartbeat','done','error'):return base
        prev=events.get(k)
        if prev and (t<prev['heartbeat'] or (t==prev['heartbeat'] and phase==prev['phase'])):continue
        if phase=='heartbeat' and (not prev or prev['phase'] not in ('start','heartbeat')):continue
        if prev and t==prev['heartbeat'] and prev['phase'] in ('done','error'):continue
        task=obj.get('task_id',k)
        plan=obj.get('plan_id')
        events[k]=dict(base,phase=phase,started=prev['started'] if prev and phase!='start' else t,heartbeat=t,
            task_id=task if isinstance(task,str) and re.fullmatch('T-[0-9]{4,8}',task) else None,
            plan_id=plan if isinstance(plan,str) and re.fullmatch('P-[0-9]{4,8}',plan) else None)
    return max(events.values(),key=lambda r:(r['phase'] in ('start','heartbeat') and now-r['heartbeat']<120000,r['heartbeat']),default=base)
 except Exception:return base
