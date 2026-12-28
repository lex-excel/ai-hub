"""Limited automatic reserve. Only explicitly approved L0 advisory packages.
No automatic source/project files, commands or generated patch application.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
import hashlib,json,math,os,re,time,uuid
from pathlib import Path

import budget,bounded,economy,gate,hub,hubio,role_execution,route
from gateway_transport import LocalGateway,MODEL,_payload

CONFIG="auto-reserve.json"
MODE="curated-advice-v1"
CAP=Decimal("30")
WEEK=Decimal("700")
MAX_INPUT=1048576
MAX_OUTPUT=512
PRICE_MAX_AGE_DAYS=7
MARKER=re.compile(r"(?m)^DeepSeek L0 advice SHA256: ([a-f0-9]{64})$")
DLP=re.compile(r"(?i)(?:sk-[a-z0-9_\-]{12,}|gh[pousr]_[a-z0-9]{12,}|password\s*[:=]|api[_-]?key\s*[:=]|token\s*[:=]|BEGIN [A-Z ]*PRIVATE KEY|\\\\|[A-Z]:[\\/]|\b(?:\d{1,3}\.){3}\d{1,3}\b|[\w.]+@[\w.]+\.[a-z]{2,}|\bdb-[a-z0-9-]+\b|\b[a-z]{2,}\d{2,}\b)")

def config():
    try:
        path=bounded.safe_child(hub.HUB,"config",CONFIG)
        obj=hubio.read_json(path)
        if obj=={"enabled":True,"mode":MODE,"max_task_rub":30,"max_week_rub":700,"source_classification":"L0"}:return obj
    except (OSError,ValueError,TypeError,budget.BudgetError):pass
    return None

def approved(task,reference,expected_status,attempt=None):
    meta,body=hub.read_task(hub.get_task_path(task))
    scope=hub.scope_digest(meta,body)
    bounded.require(meta.get("id")==task and meta.get("status")==expected_status
                    and hub.task_ref(meta,body)==reference and meta.get("approved_scope")==scope
                    and meta.get("level") in ("L0","L1") and meta.get("assignee")=="codex"
                    and meta.get("type") in ("code-change","infra") and not meta.get("wait_reason"),"scope")
    if attempt:bounded.require(meta.get("worker_attempt")==attempt,"attempt")
    cfg=route.load_config(hub.HUB / "config/routes.yaml")
    spec=cfg["routes"]["fast"]
    bounded.require(cfg["types"][meta["type"]]["executor"]=="codex" and cfg["types"][meta["type"]]["fallback"]=="fast"
                    and spec["provider"]=="deepseek-account" and spec["model"]==MODEL
                    and spec["provider"] in cfg["approved_providers"] and spec["billing"]=="api"
                    and gate.decide("L0","cloud",approved_provider=True)[0],"gate")
    # Owner-approved requirements bind this exact sanitized artifact, not the whole card.
    req=body.partition("## Требования")[2].partition("\n## ")[0] if "## Требования" in body else ""
    # The Russian section name is stable and the hash must be in the approved body.
    hits=MARKER.findall(req)
    bounded.require(len(hits)==1 and "DeepSeek task budget: ledger complete" in req.splitlines(),"no_approved_L0_package_or_budget_proof")
    path=bounded.safe_child(hub.HUB,"input",task,"fallback-advice.json")
    bounded.require(path.stat().st_size<=12000,"payload_size")
    raw=path.read_bytes()
    bounded.require(hashlib.sha256(raw).hexdigest()==hits[0],"scope")
    obj=json.loads(raw.decode("utf-8"))
    bounded.require(type(obj) is dict and set(obj)=={"kind","classification","question"} and obj["kind"]=="advice"
                    and obj["classification"]=="L0" and isinstance(obj["question"],str)
                    and 1<=len(obj["question"])<=2400 and not DLP.search(obj["question"]),"dlp")
    return scope,raw

def marker(task,scope):
    return bounded.safe_child(hub.HUB,"artifacts",task,"handoff-"+scope+"-advice.json")

def task_marker(task):
    return bounded.safe_child(hub.HUB,"artifacts",task,"deepseek-auto-attempt.json")

def has_marker(task,scope):
    try:return marker(task,scope).exists()
    except (OSError,ValueError):return True

def _time(value):
    return datetime.fromisoformat(str(value).replace("Z","+00:00"))

def current_quote(report, now):
    # Local canonical rate card and conservative maximum of official/manual FX.
    import yaml
    path=hub.HUB/"config/prices.yaml"
    st=datetime.fromtimestamp(path.stat().st_mtime,timezone.utc)
    bounded.require(timedelta(0)<=now-st<=timedelta(days=PRICE_MAX_AGE_DAYS),"stale_price")
    source=path.read_text(encoding="utf-8")
    verified=re.search(r"сверено (20[0-9]{2}-[0-9]{2}-[0-9]{2})",source)
    bounded.require(verified and timedelta(0)<=now.date()-datetime.fromisoformat(verified.group(1)).date()<=timedelta(days=PRICE_MAX_AGE_DAYS),"stale_price")
    rows=yaml.safe_load(source)
    rows=[x for x in rows if x.get("model")=="deepseek-flash" and x.get("provider")=="deepseek-account" and x.get("currency")=="USD"]
    bounded.require(len(rows)==1,"price")
    inp,out=Decimal(str(rows[0]["input"])),Decimal(str(rows[0]["output"]))
    control=report["control"]
    fx=Decimal(str(control["rates"]["USD"]))
    daily=control.get("rates_daily") or {}
    generated=_time(daily["generated_at"])
    bounded.require(timedelta(0)<=now-generated<=timedelta(days=2),"stale_fx")
    days=daily.get("days") or {}
    # Existing configured RUB ceiling is conservative; require positive and add 2% buffer.
    dates=[k for k in days if k<=now.date().isoformat()]
    bounded.require(bool(dates),"stale_fx")
    last=max(dates)
    bounded.require(timedelta(0)<=now.date()-datetime.fromisoformat(last).date()<=timedelta(days=4),"stale_fx")
    latest=days[last]
    bounded.require(isinstance(latest,dict) and latest.get("USD") is not None,"stale_fx")
    fx=max(fx,Decimal(str(latest["USD"])))
    fx*=Decimal("1.02")
    bounded.require(all(v.is_finite() and v>0 for v in (inp,out,fx)),"quote")
    hold=((inp*MAX_INPUT+out*MAX_OUTPUT)*fx/Decimal(1000000)).quantize(Decimal(".01"),rounding=ROUND_CEILING)
    bounded.require(Decimal(0)<hold<=CAP,"task_cap")
    balances=[x for x in report.get("balances",[]) if x.get("source")=="deepseek" and x.get("status")=="ok" and x.get("currency")=="USD"]
    bounded.require(len(balances)==1 and timedelta(0)<=now-_time(balances[0]["as_of"])<=timedelta(minutes=3),"balance_stale")
    bounded.require(Decimal(str(balances[0]["balance"]))*fx>=hold,"balance")
    return {"input_usd":str(inp),"output_usd":str(out),"fx":str(fx),"valid_until":(now+timedelta(seconds=45)).isoformat()},hold

def quota_blocked(report,now):
    q=report["control"]["codex"]
    bounded.require(q.get("stale") is False and q.get("blocked") is True
                    and timedelta(0)<=now-_time(q["as_of"])<=timedelta(minutes=3),"quota_unknown")
    threshold=min(95,int(q["threshold_percent"]))
    wins=[q.get("five_hour") or {},q.get("week") or {}]
    bounded.require(all(type(x.get("used_percent")) in (float,int) and 0<=x["used_percent"]<=100 for x in wins),"quota_unknown")
    bounded.require(any(x["used_percent"]>=threshold and _time(x["reset_at"])>now for x in wins),"quota_unknown")

def checked_ledger():
    path=bounded.safe_child(hub.HUB,"storage","budget.json")
    bounded.require(path.is_file(),"ledger_missing")
    state=budget.load_state(path)
    bounded.require(len(state.get("archive",[]))<500,"ledger_history_incomplete")
    ids=set()
    for row in state.get("entries",[])+state.get("archive",[]):
        ident=row.get("id")
        bounded.require(isinstance(ident,str) and bool(ident) and ident not in ids and isinstance(row.get("task"),str)
                        and row.get("status") in ("spent","reserved"),"ledger_invalid")
        ids.add(ident)
        value=Decimal(str(row["actual"] if row["status"]=="spent" else row["amount"]))
        bounded.require(value.is_finite() and value>=0,"ledger_invalid")
    return state

def task_exposure(state,task):
    amount=Decimal(0)
    for row in state.get("entries",[])+state.get("archive",[]):
        if row.get("task")==task:
            bounded.require(row.get("status") in ("spent","reserved"),"ledger")
            value=Decimal(str(row["actual"] if row["status"]=="spent" else row["amount"]))
            bounded.require(value.is_finite() and value>=0,"ledger")
            amount+=value
    return amount

def preflight(task,reference,*,expected_status="QUEUED",attempt=None):
    if config() is None:return None
    try:
        scope,raw=approved(task["id"],reference,expected_status,attempt)
        bounded.require(not has_marker(task["id"],scope) and not task_marker(task["id"]).exists(),"already_claimed")
        report=economy.snapshot();now=datetime.now(timezone.utc);quota_blocked(report,now)
        quote,hold=current_quote(report,now)
        bounded.require(task_exposure(checked_ledger(),task["id"])+hold<=CAP,"task_cap")
        bounded.require(budget.check(float(hold),path=hub.STORAGE_DIR/"budget.json",cap=min(float(WEEK),budget.load_cap(hub.HUB/"config/budget.yaml")),aggregate=True,report=report)["allow"] is True,"budget")
        return {"route":"safe-reserve","scope":scope,"model":MODEL,"effort":"low"}
    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,SystemExit,budget.BudgetError):return None

def reserve(task,key,hold,report):
    with budget.budget_lock(hub.STORAGE_DIR/"budget.json"):
        state=checked_ledger()
        observed=report["control"]["budget"]
        amounts=budget.aggregate_amounts(state,observed)
        cap=min(WEEK,Decimal(str(budget.load_cap(hub.HUB/"config/budget.yaml"))))
        bounded.require(sum(amounts.values())+hold<=cap,"weekly_cap")
        entries=state.get("entries",[])+state.get("archive",[])
        total=Decimal(0)
        for row in entries:
            if row.get("run_id")==key:raise bounded.Stop("already_reserved")
            if row.get("task")==task:
                bounded.require(row.get("status") in ("spent","reserved"),"ledger")
                total+=Decimal(str(row["actual"] if row["status"]=="spent" else row["amount"]))
        bounded.require(total+hold<=CAP,"task_cap")
        entry=dict(id=uuid.uuid4().hex[:12],task=task,amount=float(hold),status="reserved",
                   note="AI-Hub L0 safe reserve",part_id="advice",run_id=key,at=datetime.now(timezone.utc).isoformat())
        state["entries"].append(entry);budget.save_state(state,hub.STORAGE_DIR/"budget.json")
        return entry["id"]

def settle_exact(entry,task,key,hold,actual):
    bounded.require(actual.is_finite() and Decimal(0)<=actual<=hold,"invalid_cost")
    path=hub.STORAGE_DIR/"budget.json"
    with budget.budget_lock(path):
        state=checked_ledger()
        rows=[x for x in state["entries"]+state.get("archive",[]) if x.get("id")==entry]
        bounded.require(len(rows)==1 and rows[0].get("run_id")==key and rows[0].get("task")==task
                        and rows[0]["status"]=="reserved" and Decimal(str(rows[0]["amount"]))==hold,"reconcile")
        rows[0].update(status="spent",actual=float(actual),settled_at=datetime.now(timezone.utc).isoformat())
        budget.save_state(state,path)
        return True

def credentials(role):
    # Narrow approved credential accessor; no key printed or copied to another process.
    from dotenv import get_key
    name={"completion":"LITELLM_VIRTUAL_KEY_DESKTOP","receipt":"LITELLM_MASTER_KEY"}[role]
    return get_key(hub.HUB/".env",name)

def signal(phase,task,key,handle):
    if phase=="start":return role_execution.attest(hub.HUB,phase,role="analyst",task=task,client="deepseek",evidence="observed-running",observed_at=int(time.time()*1000))
    return role_execution.attest(hub.HUB,phase,execution=handle,evidence="callback",observed_at=int(time.time()*1000))

def execute(active,launch):
    task,reference,attempt=active["task"],active["ref"],active["attempt"]
    scope=reference.partition(":")[2];key=hashlib.sha256((reference+":advice:"+attempt).encode()).hexdigest()
    folder=bounded.safe_child(hub.HUB,"artifacts",task,"bounded-"+key)
    folder.mkdir(parents=True,exist_ok=False)
    r=dict(task=task,scope=scope,worker_attempt=attempt,run_id=key,worker="safe-reserve",route="safe-reserve",run_dir=str(folder),
           executed=False,ok=False,exit=None,events=[],status="waiting")
    def save(kind):
        r["events"].append({"kind":kind,"at":datetime.now(timezone.utc).isoformat()})
        hubio.write_json_atomic(folder/"run.json",r)
    save("checkpoint")
    entry=None;gateway=None
    try:
        bounded.require(config() is not None,"disabled")
        verified_scope,raw=approved(task,reference,"RUNNING",attempt)
        bounded.require(verified_scope==scope==launch["scope"],"scope")
        report=economy.snapshot();now=datetime.now(timezone.utc);quota_blocked(report,now)
        quote,hold=current_quote(report,now)
        with task_marker(task).open("x",encoding="utf8") as f:
            json.dump({"run_id":key,"scope":scope,"worker_attempt":attempt},f);f.flush();os.fsync(f.fileno())
        with marker(task,scope).open("x",encoding="utf8") as f:
            json.dump({"run_id":key,"worker_attempt":attempt,"sha":hashlib.sha256(raw).hexdigest()},f);f.flush();os.fsync(f.fileno())
        entry=reserve(task,key,hold,report);r.update(reservation=entry,maximum_kopecks=int(hold*100));save("reserved")
        def permit(k,t,body,ko):
            if k!=key or t!=task or ko!=int(hold*100) or body!=_payload(raw,MAX_OUTPUT) or config() is None:return False
            try:
                bounded.require(approved(task,reference,"RUNNING",attempt)==(scope,raw),"scope")
                quota_blocked(economy.snapshot(),datetime.now(timezone.utc))
                with budget.budget_lock(hub.STORAGE_DIR/"budget.json"):
                    rows=[x for x in checked_ledger()["entries"] if x.get("id")==entry]
                    return len(rows)==1 and rows[0]["status"]=="reserved" and rows[0].get("run_id")==key
            except (OSError,ValueError,KeyError,TypeError,SystemExit,budget.BudgetError):return False
        gateway=LocalGateway(credentials=credentials,authorize=permit,signal=signal,tariff_quote=lambda:quote)
        save("dispatch_intent")
        response=gateway.send(key,raw,task=task,model=MODEL,input_cap=MAX_INPUT,output_cap=MAX_OUTPUT,max_kopecks=int(hold*100),timeout=30,retries=0)
        actual=Decimal(response["billed"])/100
        bounded.require(settle_exact(entry,task,key,hold,actual),"reconcile")
        r.update(executed=True,confirmed_model=response["model"],actual_kopecks=int(actual*100),receipt_sha256=response["receipt_sha256"]);save("settled")
        bounded.require(approved(task,reference,"RUNNING",attempt)==(scope,raw) and isinstance(response.get("advice"),str) and response["advice"].strip(),"advice_invalid")
        content=response["advice"].encode("utf-8")
        (folder/"advice.md").write_bytes(content)
        r.update(ok=True,exit=0,status="review",result_sha=hashlib.sha256(content).hexdigest());save("checks_passed")
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,SystemExit,budget.BudgetError) as e:
        if entry and gateway is not None and hasattr(gateway,"sent") and key not in gateway.sent:
            # No request was attempted. Only then is releasing the reserve safe.
            try:
                if settle_exact(entry,task,key,hold,Decimal(0)):r["reservation_released"]=True
            except (OSError,ValueError,TypeError,budget.BudgetError):pass
        r.update(error=str(e) if isinstance(e,bounded.Stop) else "requires_reconciliation",status="waiting");save("waiting")
    return r

def recovered(active):
    task,ref,attempt=active["task"],active["ref"],active["attempt"]
    key=hashlib.sha256((ref+":advice:"+attempt).encode()).hexdigest()
    folder=bounded.safe_child(hub.HUB,"artifacts",task,"bounded-"+key)
    try:
        r=hubio.read_json(bounded.safe_child(folder,"run.json"))
        entry=[x for x in checked_ledger()["entries"] if x.get("id")==r["reservation"] and x.get("run_id")==key and x.get("status")=="spent"]
        proof=hubio.read_json(marker(task,ref.partition(":")[2]))
        return bool(len(entry)==1 and entry[0].get("task")==task and Decimal(str(entry[0]["actual"]))*100==r["actual_kopecks"]
                    and proof.get("run_id")==key and proof.get("worker_attempt")==attempt
                    and r["task"]==task and r["scope"]==ref.partition(":")[2] and r["run_id"]==key
                    and r["worker_attempt"]==attempt and r["route"]=="safe-reserve" and r["ok"] is True and r["status"]=="review"
                    and re.fullmatch(r"[a-f0-9]{64}",r["receipt_sha256"]) and r["events"][-1]["kind"]=="checks_passed"
                    and r["result_sha"]==hashlib.sha256(bounded.safe_child(folder,"advice.md").read_bytes()).hexdigest()),str(folder)
    except (OSError,ValueError,KeyError,TypeError,budget.BudgetError):return False,str(folder)
