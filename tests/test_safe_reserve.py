import json, hashlib, sys, tempfile, unittest, os, shutil, copy
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import hub,hubio,budget,safe_reserve as sr,worker,role_execution,time
from gateway_transport import LocalGateway

class Tests(unittest.TestCase):
 def setUp(self):
  self.ctx=tempfile.TemporaryDirectory();self.addCleanup(self.ctx.cleanup);self.root=Path(self.ctx.name)
  for folder in ('config','tasks','storage','artifacts','input/T-9901'):(self.root/folder).mkdir(parents=True,exist_ok=True)
  self.task="T-9901";self.file=self.root/'tasks/T-9901-safe.md';self.payload=self.root/'input/T-9901/fallback-advice.json'
  shutil.copy2(ROOT/'config/routes.yaml',self.root/'config/routes.yaml')
  (self.root/'config/budget.yaml').write_text('weekly_cap: 700\n')
  (self.root/'config/prices.yaml').write_text('# сверено '+datetime.now(timezone.utc).date().isoformat()+'\n- model: deepseek-flash\n  provider: deepseek-account\n  currency: USD\n  input: 0.3\n  output: 1.2\n',encoding='utf-8')
  self.conf=self.root/'config/auto-reserve.json'
  self.conf.write_text(json.dumps({"enabled":True,"mode":sr.MODE,"max_task_rub":30,"max_week_rub":700,"source_classification":"L0"}))
  self.patch=patch.multiple(hub,HUB=self.root,TASKS_DIR=self.root/'tasks',STORAGE_DIR=self.root/'storage')
  self.patch.start();self.addCleanup(self.patch.stop)
  self.ledger=self.root/'storage/budget.json';budget.save_state({"week":budget.week_key(),"entries":[]},self.ledger)
  self.now=datetime.now(timezone.utc)
  self.report={"control":{"codex":{"stale":False,"blocked":True,"threshold_percent":95,"as_of":self.now.isoformat(),"five_hour":{"used_percent":100,"reset_at":(self.now+timedelta(minutes=5)).isoformat()},"week":{"used_percent":20,"reset_at":(self.now+timedelta(days=1)).isoformat()}},
                          "rates":{"USD":90},"rates_daily":{"generated_at":self.now.isoformat(),"days":{self.now.date().isoformat():{"USD":82}}},
                          "budget":{"week_start":budget.week_bounds()[0].date().isoformat(),"spent_rub":5,"spend_fresh":True,"unknown_prices":False}},
               "balances":[{"source":"deepseek","status":"ok","currency":"USD","balance":10,"as_of":self.now.isoformat()}]}
  self.ep=patch.object(sr.economy,'snapshot',return_value=self.report);self.ep.start();self.addCleanup(self.ep.stop)
  self.write_card()
 def write_card(self,question="Review a synthetic sorting algorithm.",status="QUEUED",marker=True):
  raw=json.dumps({"kind":"advice","classification":"L0","question":question},ensure_ascii=False).encode()
  self.payload.write_bytes(raw)
  meta={"id":self.task,"title":"Synthetic","project":"ai-hub","level":"L1","type":"code-change","assignee":"codex","status":status,"scope_version":"2","created":"2026-12-28"}
  if status=="RUNNING":meta["worker_attempt"]="a"*32
  body="## Цель\nTest advisory stage\n\n## Требования\n"+("DeepSeek L0 advice SHA256: "+hashlib.sha256(raw).hexdigest()+"\nDeepSeek task budget: ledger complete\n" if marker else "")+"\n## Критерии готовности\nReview output\n\n## История\n"
  meta["approved_scope"]=hub.scope_digest(meta,body);hubio.write_card(self.file,meta,body);self.ref=hub.task_ref(meta,body)
  return meta
 def test_preflight(self):
  meta=self.write_card()
  self.assertEqual(sr.preflight(meta,self.ref)["route"],"safe-reserve")
 def test_only_after_confirmed_quota(self):
  meta=self.write_card();self.report["control"]["codex"]["blocked"]=False
  self.assertIsNone(sr.preflight(meta,self.ref))
 def test_no_approved_package(self):
  meta=self.write_card(marker=False);self.assertIsNone(sr.preflight(meta,self.ref))
 def test_sensitive_package(self):
  for question in ("token=supersecretfake","db-private","NODE99"):
   meta=self.write_card(question=question);self.assertIsNone(sr.preflight(meta,self.ref))
 def test_disabled(self):
  meta=self.write_card();self.conf.unlink();self.assertIsNone(sr.preflight(meta,self.ref))
 def test_balance_and_budget_gate(self):
  meta=self.write_card();self.report["control"]["budget"]["spent_rub"]=680;self.assertIsNone(sr.preflight(meta,self.ref))
 def test_missing_or_duplicate_ledger_fails_closed(self):
  meta=self.write_card();self.ledger.unlink();self.assertIsNone(sr.preflight(meta,self.ref))
  budget.save_state({"week":budget.week_key(),"entries":[{"id":"same","task":self.task,"amount":0,"actual":0,"status":"spent"},{"id":"same","task":self.task,"amount":0,"actual":0,"status":"spent"}]},self.ledger)
  self.assertIsNone(sr.preflight(meta,self.ref))
 def test_one_task_marker_prevents_new_scope(self):
  meta=self.write_card();marker=sr.task_marker(self.task);marker.parent.mkdir(exist_ok=True);marker.write_text("{}")
  self.assertIsNone(sr.preflight(meta,self.ref))
  meta=self.write_card(question="A new approved public technique");self.assertIsNone(sr.preflight(meta,self.ref))
 def test_task_cap_before_claim(self):
  meta=self.write_card()
  state=budget.load_state(self.ledger);state["entries"].append({"id":"fixture-budget","task":self.task,"status":"spent","amount":2.0,"actual":2.0,"at":self.now.isoformat()})
  budget.save_state(state,self.ledger)
  self.assertIsNone(sr.preflight(meta,self.ref))
 def test_worker_selection(self):
  meta=self.write_card()
  with patch.object(worker,'preflight',return_value=(None,'quota')),patch.object(worker,'eligible_tasks',return_value=[(meta,self.ref)]):
   self.assertEqual(worker.choose_waiting([(meta,self.ref)],{},{} )[-1]["route"],"safe-reserve")
 def test_running_admission_requires_exact_attempt(self):
  meta=self.write_card(status="RUNNING")
  self.assertIsNotNone(sr.preflight(meta,self.ref,expected_status="RUNNING",attempt="a"*32))
  self.assertIsNone(sr.preflight(meta,self.ref,expected_status="RUNNING",attempt="b"*32))
  self.assertIsNone(sr.preflight(meta,self.ref))  # default queue cannot claim an in-progress task
 def test_primary_remains_preferred(self):
  meta=self.write_card()
  launch={"route":"standard","model":"test","effort":"low"}
  with patch.object(worker,'preflight',return_value=(launch,'')),patch.object(worker,'eligible_tasks',return_value=[(meta,self.ref)]):
   self.assertEqual(worker.choose_waiting([(meta,self.ref)],{},{} )[-1]["route"],"standard")
 def test_one_paid_advice_and_review(self):
  self.write_card();launch=sr.preflight({"id":self.task},self.ref)
  self.write_card(status="RUNNING")
  active={"task":self.task,"ref":self.ref,"attempt":"a"*32}
  calls=[]
  class Fake:
   def __init__(self,**kwargs):self.permit=kwargs["authorize"]
   def send(self,key,raw,task,max_kopecks,**kwargs):
    calls.append(key)
    assert self.permit(key,task,sr._payload(raw,sr.MAX_OUTPUT),max_kopecks)
    return {"billed":2,"model":sr.MODEL,"receipt_sha256":"c"*64,"advice":"Synthetic advice"}
  with patch.object(sr,"LocalGateway",Fake):r=sr.execute(active,launch)
  self.assertTrue(r["ok"],r);self.assertEqual(len(calls),1)
  self.assertEqual(budget.load_state(self.ledger)["entries"][0]["actual"],.02)
  self.assertEqual(sr.recovered(active)[0],True)
  self.assertTrue(sr.has_marker(self.task,launch["scope"]))
 def test_exact_http_gateway_and_role(self):
  self.write_card();launch=sr.preflight({"id":self.task},self.ref);self.write_card(status="RUNNING")
  active={"task":self.task,"ref":self.ref,"attempt":"a"*32}
  (self.root/"agents").mkdir()
  (self.root/"agents/office.json").write_text(json.dumps([{"id":"analyst","name":"Analyst","source":"role"}]))
  calls=[]
  class Response:
   def __init__(self,status,hdr,obj):self.status=status;self.hdr=hdr;self.raw=json.dumps(obj).encode()
   def getheaders(self):return self.hdr
   def read(self,n):return self.raw[:n]
  class Connection:
   def __init__(self,host,port,timeout):assert (host,port,timeout)==("127.0.0.1",4000,30)
   def request(self,method,path,body=None,headers=None):
    self.method=method;calls.append(method)
    if method=="POST":
     p=json.loads(body);assert p["model"]=="deepseek/chat" and p["num_retries"]==0 and p["disable_fallbacks"] is True
     assert "synthetic sorting" in p["messages"][0]["content"]
    else:assert "request_id=fixture-call-777" in path
   def getresponse(self):
    if self.method=="POST":return Response(200,[("x-litellm-call-id","fixture-call-777")],{"choices":[{"message":{"content":"Synthetic answer"}}]})
    return Response(200,[],{"data":[{"request_id":"fixture-call-777","model_group":"deepseek/chat","model":"deepseek/deepseek-flash","custom_llm_provider":"deepseek","status":"success","prompt_tokens":25,"completion_tokens":20,"total_tokens":45,"spend":0.00003}]})
   def close(self):pass
  with patch.object(sr,"credentials",return_value="fixture-key"),patch.object(sr,"LocalGateway",side_effect=lambda **kw:LocalGateway(connection=Connection,sleep=lambda _:None,**kw)):
   r=sr.execute(active,launch)
  self.assertTrue(r["ok"],r);self.assertEqual(calls,["POST","GET"])
  rows,status=role_execution.read_executions(self.root,{"analyst"},int(time.time()*1000))
  self.assertEqual(status,"ok");self.assertEqual(rows["analyst"][0]["phase"],"done");self.assertEqual(rows["analyst"][0]["client"],"deepseek")
  self.assertTrue(sr.recovered(active)[0])
 def test_ambiguous_keeps_reserve(self):
  self.write_card();launch=sr.preflight({"id":self.task},self.ref);self.write_card(status="RUNNING")
  active={"task":self.task,"ref":self.ref,"attempt":"a"*32}
  class Fake:
   def __init__(self,**kwargs):pass
   def send(self,*args,**kwargs):raise sr.bounded.Stop("unknown_outcome")
  with patch.object(sr,"LocalGateway",Fake):r=sr.execute(active,launch)
  self.assertFalse(r["ok"]);self.assertEqual(budget.load_state(self.ledger)["entries"][0]["status"],"reserved")
  self.assertTrue(sr.has_marker(self.task,launch["scope"]))
if __name__=="__main__":unittest.main()
