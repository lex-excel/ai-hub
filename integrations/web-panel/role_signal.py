from signal_io import bounded
from role_execution import read_executions,read_dot_attempts,role_registry,MERGED_CAPABILITIES
"""One explicit execution per office role. No inference from provider or task stage."""
import json,os,re,time,secrets,argparse
from pathlib import Path
def profiles(root):
    return {p['id']:p['name'] for p in json.loads(bounded(root,root/'agents/office.json',65536)) if p['source']=='role' and re.fullmatch('[a-z][a-z-]{0,39}',p['id'])}
def read_one(path,role):
    b=bounded(path.parents[2],path,1024)
    if len(b)>1024: raise ValueError()
    r=json.loads(b)
    if not isinstance(r,dict) or set(r)!=set('source role execution phase started heartbeat task_id plan_id'.split()) or r['source']!=('coordinator-report' if role=='dot-work' else 'role-v1') or r['role']!=role or r['phase'] not in ('start','heartbeat','done','error') or not re.fullmatch('[a-f0-9]{32}',r['execution']):raise ValueError()
    for k,p in [('task_id','T'),('plan_id','P')]:
        if r[k]!=None and not re.fullmatch(p+'-[0-9]{4,8}',r[k]):raise ValueError()
    if any(type(r[k])!=int for k in ('started','heartbeat')) or not 0<r['started']<=r['heartbeat']<=int(time.time()*1000):raise ValueError()
    if r['phase']=='heartbeat' and r['heartbeat']<=r['started']:raise ValueError()
    return r
def scheduled_source(root,role):
    try:
        r=read_one(root/'storage/role-signals'/(role+'.json'),role)
        del r['execution']
    except FileNotFoundError:r={'role':role,'phase':'unknown'}
    except Exception:r={'role':role,'phase':'unavailable'}
    return r


def snapshot(root,include_dot=True):
    out=[]
    try:
        roles=profiles(root)
        current,_,merged=role_registry(root)
        if current!=set(roles):return None
    except Exception:return None
    executions,coverage=read_executions(root,set(roles))
    if include_dot: roles['dot-work']='Dot · личный помощник'
    for role,name in roles.items():
        if role=='backup':continue
        if role=='dot-work':
            attempts,status=read_dot_attempts(root,now=int(time.time()*1000))
            best=next((x for x in attempts if x['freshness']=='fresh'),attempts[0] if attempts else None)
            r={k:v for k,v in best.items() if k not in ('execution_id','freshness')} if status=='ok' and best else {'role':role,'phase':'unknown' if status=='ok' else 'unavailable'}
            out.append(dict(r,name=name,dot_status=status,dot_attempts=attempts if status=='ok' else []))
            continue
        r=scheduled_source(root,role)
        r.update(executions=executions.get(role,[]),executions_status=coverage)
        if merged and role=="technician":
            from backup_run import backup
            # Independent sources. No scheduled phase or local-copy evidence
            # is converted into an explicit coordinator execution.
            r['capabilities']=[
                dict(scheduled_source(root,"technician"),source_role="technician"),
                dict(scheduled_source(root,"model-watch"),source_role="model-watch"),
                dict(backup(root),source_role="backup"),
            ]
        out.append(dict(r,name=name))
    if merged:return out
    from backup_run import backup
    return out+[backup(root)]



def dot_snapshot(root):
    """Only the existing Dot ledger + exact card workflow; no registry/backup/provider reads."""
    from role_execution import checked, TASK, PLAN, MAX_SCAN
    root=Path(root); now=int(time.time()*1000)
    rows,coverage=read_dot_attempts(root,now=now)
    parent={'role':'dot-work','source':'coordinator-report','name':'Dot','dot_status':coverage,'dot_attempts':[],'dot_workflow_v1':True,'observed_at':now}
    if coverage!='ok':return parent
    indexes={}; memo={}
    def index(folder):
        if folder in indexes:return indexes[folder]
        path=root/folder; before=checked(path,True); result={}
        with os.scandir(path) as entries:
            for i,entry in enumerate(entries):
                if i>=MAX_SCAN*4:raise ValueError('card index bound')
                match=re.fullmatch(r'([TP]-[0-9]{4,8})(?:-.+)?\.md',entry.name,re.I)
                if match:
                    k=match.group(1).upper();result.setdefault(k,[]).append(path/entry.name)
        if not os.path.samestat(before,checked(path,True)):raise OSError('card index changed')
        indexes[folder]=(path,before,result);return indexes[folder]
    def fields(folder,identifier):
        key=(folder,identifier)
        if key in memo:return memo[key]
        path,before,idx=index(folder); names=idx.get(identifier,[])
        if len(names)!=1:raise ValueError('unknown or ambiguous card')
        data=bounded(root,names[0],2*1024*1024).decode('utf-8-sig').splitlines();out={}
        if not data or data[0]!='---' or '---' not in data[1:]:raise ValueError('card header')
        for line in data[1:data.index('---',1)]:
            k,sep,v=line.partition(':')
            if sep and k in ('id','status','tasks','wait_reason'):
                if k in out:raise ValueError('duplicate card metadata')
                out[k]=v.strip().removeprefix('"').removesuffix('"')
        if out.get('id')!=identifier or not out.get('status'):raise ValueError('card identity')
        memo[key]=out;return out
    def task_running(task):
        f=fields('tasks',task);return f['status']=='RUNNING' and not f.get('wait_reason','').strip()
    def plan_fields(plan):
        f=fields('plans',plan); linked=[x for x in re.split(r'[,\s]+',f.get('tasks','')) if x]
        if len(linked)>512 or any(not TASK.fullmatch(x) for x in linked):raise ValueError('plan task link')
        return f,linked
    def workflow(row):
        task,plan=row['task_id'],row['plan_id']
        if task:
            running=task_running(task)
            if plan:
                _,linked=plan_fields(plan)
                if task not in linked:raise ValueError('plan link')
            return 'running' if running else 'inactive'
        if plan:
            f,linked=plan_fields(plan)
            if f['status']!='ACTIVE' or f.get('wait_reason','').strip():return 'inactive'
            return 'running' if any(task_running(t) for t in linked) else 'inactive'
        return 'standalone'
    try:
        for r in rows:
            if not r['reported_active']:continue
            try:r['workflow']=workflow(r)
            except (OSError,ValueError,UnicodeError):
                if r['freshness']=='fresh':raise
                r['workflow']='unknown'
        # Directory timestamps detect new/removed/renamed duplicate cards during indexing.
        for path,before,_ in indexes.values():
            after=checked(path,True)
            if not os.path.samestat(before,after) or before.st_mtime_ns!=after.st_mtime_ns:raise OSError('card index changed')
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        parent['dot_status']='partial';return parent
    parent['dot_attempts']=rows
    return parent
