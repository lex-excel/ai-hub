from signal_io import bounded
from role_execution import read_executions,read_dot_attempts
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
def snapshot(root):
    out=[]
    try: roles=profiles(root)
    except Exception:return None
    executions,coverage=read_executions(root,set(roles))
    roles['dot-work']='Dot · личный помощник'
    for role,name in roles.items():
        if role=='backup':continue
        if role=='dot-work':
            attempts,status=read_dot_attempts(root,now=int(time.time()*1000))
            best=next((x for x in attempts if x['freshness']=='fresh'),attempts[0] if attempts else None)
            r={k:v for k,v in best.items() if k not in ('execution_id','freshness')} if status=='ok' and best else {'role':role,'phase':'unknown' if status=='ok' else 'unavailable'}
            out.append(dict(r,name=name,dot_status=status,dot_attempts=attempts if status=='ok' else []))
            continue
        try:
            r=read_one(root/'storage/role-signals'/(role+'.json'),role)
            del r['execution']
        except FileNotFoundError:r={'role':role,'phase':'unknown'}
        except Exception:r={'role':role,'phase':'unavailable'}
        if role!='dot-work':
            r.update(executions=executions.get(role,[]),executions_status=coverage)
        out.append(dict(r,name=name))
    from backup_run import backup
    return out+[backup(root)]
