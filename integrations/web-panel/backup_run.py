import json,re,time,ctypes,socket,datetime
from pathlib import Path
from signal_io import bounded,checked
def live(pid,start):
    if not 0<pid<2**32:return False
    k=ctypes.WinDLL('kernel32')
    k.OpenProcess.restype=ctypes.c_void_p
    h=k.OpenProcess(0x101000,False,pid)
    if not h:return False
    try:
        a,b,c,d=(ctypes.c_uint64() for _ in range(4))
        if not k.GetProcessTimes(ctypes.c_void_p(h),*[ctypes.byref(x) for x in (a,b,c,d)]):return False
        created=a.value//10000-11644473600000
        return start-21600000<=created<=start+999 and k.WaitForSingleObject(ctypes.c_void_p(h),0)==258
    finally:k.CloseHandle(ctypes.c_void_p(h))
def backup(root):
    out=dict(role='backup',name='Бэкапы',phase='unknown',source='local-copy')
    try:
        cfg=json.loads(bounded(root,root/'config/backup.json',262144))
        d=Path(cfg['destination'])
        if not re.match(r'^[A-Za-z]:[\\/]',str(d)):return out
        lock=d/'_state/backup.lock'
        if not lock.exists():
            v=json.loads(bounded(root,root/'storage/backup-status.json',262144))
            t=int(datetime.datetime.fromisoformat(v['last_run']).timestamp()*1000)
            if v['last_result'] in ('ok','no-changes','partial','failed'):
                out.update(phase='done' if v['last_result'] in ('ok','no-changes') else 'error',started=t,heartbeat=t,task_id=None,plan_id=None)
            return out
        if lock.is_symlink() or lock.stat().st_size>256:return out
        pid,host,at=bounded(d,lock,256).decode().split()
        start=int(datetime.datetime.fromisoformat(at).timestamp()*1000)
        now=int(time.time()*1000)
        if host.lower()!=socket.gethostname().lower() or not 0<=now-start<21600000 or not live(int(pid),start):return out
        best=0
        for p in cfg['projects']:
            name=p['name']
            if Path(name).name!=name or name in ('','.','..'):continue
            if not (d/name).exists():continue
            checked(d/name,True)
            for f in (d/name).glob('.*.partial'):
                if not re.fullmatch(r'\.\d{4}-\d\d-\d\d_\d{6}_\d{6}(?:_\d{3})?\.partial',f.name) or not f.is_dir() or f.is_symlink():continue
                info=checked(f,True)
                if int(info.st_ctime*1000)>=start:best=max(best,int(info.st_mtime*1000))
        if start<=best<=now:out.update(phase='start',started=start,heartbeat=best,task_id=None,plan_id=None)
    except Exception:pass
    return out
