"""Provider-neutral claims and receipts for one AI-Hub automation per period."""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import secrets, hashlib, re

ROOT = Path(__file__).resolve().parent.parent
MSK = dt.timezone(dt.timedelta(hours=3))
# kind, weekday/day, hour, first allowed calendar date
JOBS = {
    "model-watch": ("weekly",0,9,"2026-12-14"),
    "docs": ("weekly",0,10,"2026-12-14"),
    "agents-audit": ("weekly",0,11,"2026-12-14"),
    "data-lineage": ("daily",0,10,"2026-12-08"),
    "github-snapshot": ("weekly",6,18,"2026-12-13"),
    "audit": ("monthly",7,10,"2027-01-07"),
}
def moment(now=None):
    return (now or dt.datetime.now(MSK)).astimezone(MSK)
def due(job, now=None):
    n=moment(now)
    kind,day,hour,first=JOBS[job]
    current=n.replace(hour=hour,minute=0,second=0,microsecond=0)
    if kind=="weekly":
        current-=dt.timedelta(days=(n.weekday()-day)%7)
        if current>n: current-=dt.timedelta(days=7)
    elif kind=="monthly":
        current=current.replace(day=day)
        if current>n:
            previous=current.replace(day=1)-dt.timedelta(days=1)
            current=previous.replace(day=day)
    elif current>n: current-=dt.timedelta(days=1)
    return current.date().isoformat() if current.date().isoformat()>=first else None
def record_path(root,job,period):
    if job not in JOBS: raise ValueError("unknown job")
    if dt.date.fromisoformat(period).isoformat()!=period: raise ValueError("invalid period")
    return root/"storage"/"automation-cycles"/job/(period+".json")
def read(path):
    try:return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):return None
def atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,prefix=".cycle-",suffix=".tmp",delete=False) as f:
        temp=Path(f.name);json.dump(value,f,ensure_ascii=False,indent=2)
    try:os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()
def watch_signal(root,run,phase,*,period=None,attempt=None):
    if phase=='heartbeat' and (not period or not is_owner(run,period,attempt)):return
    # Never turn an observation failure into an automation retry.
    try:
        from signal_io import publish
        started=int(dt.datetime.fromisoformat(run['started_at']).timestamp()*1000)
        stamp=started if phase=='start' else int(moment().timestamp()*1000)
        if phase=='heartbeat' and stamp<=started:return
        publish(root,dict(source='role-v1',role='model-watch',execution=run['observation_id'],
            started=started,heartbeat=stamp,phase=phase,task_id=None,plan_id=None))
    except (ImportError,ValueError,TypeError,OSError,KeyError,OverflowError):
        print('model-watch: сигнал недоступен',file=sys.stderr)

def is_owner(run,period,attempt):
    if not isinstance(attempt,str) or not re.fullmatch('[0-9a-f]{64}',attempt):return False
    return (run.get('id')=='model-watch' and run.get('period')==period and
            run.get('state')=='running' and isinstance(run.get('observation_id'),str) and
            secrets.compare_digest(hashlib.sha256(attempt.encode()).hexdigest(),run.get('attempt_digest','')))

def watch_progress(root,period=None,attempt=None):
    from signal_io import bounded
    if not period or not attempt or period!=due('model-watch'):return
    try:
        run=json.loads(bounded(root,record_path(root,'model-watch',period),16384))
        if isinstance(run,dict) and is_owner(run,period,attempt):
            age=(moment()-dt.datetime.fromisoformat(run['started_at'])).total_seconds()
            if 0<=age<21600:watch_signal(root,run,'heartbeat',period=period,attempt=attempt)
    except (OSError,KeyError,ValueError,TypeError):pass

def claim(root,job,period,executor,now=None):
    path=record_path(root,job,period);path.parent.mkdir(parents=True,exist_ok=True)
    result={"id":job,"period":period,"state":"running","executor":executor,"started_at":moment(now).isoformat()}
    if job=='model-watch':
        attempt=secrets.token_hex(32)
        result.update(observation_id=secrets.token_hex(16),attempt_digest=hashlib.sha256(attempt.encode()).hexdigest())
    try:
        with path.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
    except FileExistsError:return False,read(path)
    if job=='model-watch':
        watch_signal(root,result,'start')
        return True,dict(result,attempt=attempt)
    return True,result
def finish(root,job,period,state,evidence,now=None,*,attempt=None):
    if state not in ("completed","partial","failed"):raise ValueError("invalid result")
    if not evidence.strip():raise ValueError("evidence required")
    path=record_path(root,job,period);value=read(path)
    if not value or value.get("state")!="running":raise ValueError("no active claim")
    if job=='model-watch' and 'observation_id' in value and not is_owner(value,period,attempt):
        raise ValueError('model-watch requires matching owner attempt')
    value.update(state=state,evidence=evidence[:1200],finished_at=moment(now).isoformat())
    atomic(path,value)
    if job=='model-watch' and 'observation_id' in value:
        watch_signal(root,value,'done' if state=='completed' else 'error')
    return value
RECHECK_JOBS = frozenset(("docs", "agents-audit", "github-snapshot"))

def recheck_path(root,job,period):
    return record_path(root,job,period).with_suffix(".recheck.json")

def record_recheck(root,job,period,executor,evidence,now=None):
    """Record an actually completed manual verification, preserving the failed/partial receipt.
    Never starts a job, permits a paid call, or changes the one-claim-per-period guard.
    """
    if job not in RECHECK_JOBS or period != due(job,now):
        raise ValueError("recheck only supported for current read-only audit/snapshot period")
    if not executor.strip() or not evidence.strip():
        raise ValueError("executor and actual evidence required")
    source=record_path(root,job,period)
    raw=source.read_bytes()
    original=json.loads(raw.decode("utf-8-sig"))
    if not isinstance(original,dict) or original.get("period")!=period or original.get("id")!=job or original.get("state") not in ("failed","partial"):
        raise ValueError("recheck needs an original failed or partial receipt")
    value={"id":job,"period":period,"state":"completed","executor":executor,
           "finished_at":moment(now).isoformat(),"evidence":evidence[:1200],
           "original_sha256":hashlib.sha256(raw).hexdigest()}
    path=recheck_path(root,job,period)
    with path.open("x",encoding="utf-8") as f:json.dump(value,f,ensure_ascii=False,indent=2)
    return value

def status(root,job,now=None):
    period=due(job,now)
    if not period:return None
    path=record_path(root,job,period)
    original=read(path)
    if not isinstance(original,dict) or job not in RECHECK_JOBS or original.get("state") not in ("failed","partial"):
        return original
    try:
        checked=read(recheck_path(root,job,period))
        if (isinstance(checked,dict) and checked.get("id")==job and checked.get("period")==period
            and checked.get("state")=="completed" and checked.get("original_sha256")==hashlib.sha256(path.read_bytes()).hexdigest()
            and isinstance(checked.get("evidence"),str) and checked["evidence"].strip()
            and isinstance(checked.get("executor"),str) and checked["executor"].strip()
            and isinstance(checked.get("finished_at"),str)
            and dt.datetime.fromisoformat(checked["finished_at"])>=dt.datetime.fromisoformat(original["finished_at"])
            and dt.datetime.fromisoformat(checked["finished_at"])<=moment(now)):
            return dict(original, state="completed", rechecked=True, initial_state=original["state"],
                        finished_at=checked["finished_at"], evidence=checked["evidence"])
    except (OSError,ValueError,TypeError,KeyError):pass
    return original
def github(root,period):
    # Build only in our own generated directory; never reuse the owner's release checkout.
    if not (root/"scripts/github-snapshot.py").is_file() or not (root/"scripts/build-github-release.py").is_file():
        return False,"Инструменты сборки доступны только в репозитории сопровождающего."
    try:
        repo=json.loads((root/"config/version.json").read_text(encoding="utf-8"))["repo"]
    except (OSError, ValueError, KeyError, TypeError):
        return False,"Не задан GitHub-репозиторий в config/version.json."
    import re
    if not isinstance(repo,str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo):
        return False,"Неверный формат GitHub-репозитория."
    base=root/"artifacts"/"github-automatic"/period
    base.mkdir(parents=True,exist_ok=False)
    local_base=Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()))/"AI-Hub"/"github-preview"/period
    local_base.mkdir(parents=True,exist_ok=False)
    checkout=local_base/"preview"; staging=local_base/"staging"
    log=base/"build.log"
    with log.open("w",encoding="utf-8") as dest:
        def run(args,timeout):
            p=subprocess.run(args,cwd=root,stdout=dest,stderr=subprocess.STDOUT,
                             timeout=timeout,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            return p.returncode
        rc=run(["git","clone","--depth","1","--branch","main",
                "https://github.com/"+repo+".git",str(checkout)],180)
        if rc: return False,"Публичный baseline недоступен; старый выпуск не изменён."
        rc=run([sys.executable,"-X","utf8","-B",str(root/"scripts/github-snapshot.py"),
                "--out",str(checkout),"--staging",str(staging),"--quiet"],600)
    return rc==0,("Локальный снимок и проверка; без push. " if rc==0 else "Сборка/лик-скан не прошли. ")+str(log.relative_to(root))+"; "+str(checkout)
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest="cmd",required=True)
    for name in ("due","claim","finish","status","github","recheck"):
        q=s.add_parser(name);q.add_argument("id",choices=JOBS)
        if name in ("claim","finish","recheck"):q.add_argument("--period",required=name=="recheck")
        if name in ("claim","recheck"):q.add_argument("--executor",required=True)
        if name=="recheck":q.add_argument("--evidence",required=True)
        if name=="finish":
            q.add_argument("--attempt")
            q.add_argument("--state",choices=["completed","partial","failed"],required=True);q.add_argument("--evidence",required=True)
    a=p.parse_args(argv);period=getattr(a,"period",None) or due(a.id)
    if a.cmd=="due":out={"id":a.id,"period":period}
    elif a.cmd=="status":out={"id":a.id,"period":period,"run":status(ROOT,a.id)}
    elif not period:out={"id":a.id,"period":None,"claimed":False}
    elif a.cmd=="recheck":
        out=record_recheck(ROOT,a.id,period,a.executor,a.evidence)
    elif a.cmd=="claim":
        ok,value=claim(ROOT,a.id,period,a.executor);out={"claimed":ok,"run":value}
    elif a.cmd=="finish":
        if a.id=='model-watch' and a.attempt and not a.period:p.error('explicit --period required')
        out=finish(ROOT,a.id,period,a.state,a.evidence,attempt=a.attempt)
    else:
        if a.id!="github-snapshot":p.error("github accepts only github-snapshot")
        ok,value=claim(ROOT,a.id,period,"windows")
        if not ok:
            out={"claimed":False,"run":value}
        else:
            try:success,evidence=github(ROOT,period)
            except (OSError,ValueError,subprocess.SubprocessError) as e:
                success,evidence=False,"Ошибка независимой сборки: "+type(e).__name__
            out=finish(ROOT,a.id,period,"completed" if success else "failed",evidence)
    if sys.stdout is not None:
        print(json.dumps(out,ensure_ascii=False))
    return 1 if out.get("state")=="failed" else 0
if __name__=="__main__":
    raise SystemExit(main())
