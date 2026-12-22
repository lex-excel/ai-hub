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
def claim(root,job,period,executor,now=None):
    path=record_path(root,job,period);path.parent.mkdir(parents=True,exist_ok=True)
    result={"id":job,"period":period,"state":"running","executor":executor,"started_at":moment(now).isoformat()}
    try:
        with path.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
    except FileExistsError:return False,read(path)
    return True,result
def finish(root,job,period,state,evidence,now=None):
    if state not in ("completed","partial","failed"):raise ValueError("invalid result")
    if not evidence.strip():raise ValueError("evidence required")
    path=record_path(root,job,period);value=read(path)
    if not value or value.get("state")!="running":raise ValueError("no active claim")
    value.update(state=state,evidence=evidence[:1200],finished_at=moment(now).isoformat())
    atomic(path,value)
    return value
def status(root,job,now=None):
    period=due(job,now)
    return read(record_path(root,job,period)) if period else None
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
    for name in ("due","claim","finish","status","github"):
        q=s.add_parser(name);q.add_argument("id",choices=JOBS)
        if name in ("claim","finish"):q.add_argument("--period")
        if name=="claim":q.add_argument("--executor",required=True)
        if name=="finish":
            q.add_argument("--state",choices=["completed","partial","failed"],required=True);q.add_argument("--evidence",required=True)
    a=p.parse_args(argv);period=getattr(a,"period",None) or due(a.id)
    if a.cmd=="due":out={"id":a.id,"period":period}
    elif a.cmd=="status":out={"id":a.id,"period":period,"run":status(ROOT,a.id)}
    elif not period:out={"id":a.id,"period":None,"claimed":False}
    elif a.cmd=="claim":
        ok,value=claim(ROOT,a.id,period,a.executor);out={"claimed":ok,"run":value}
    elif a.cmd=="finish":
        out=finish(ROOT,a.id,period,a.state,a.evidence)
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
