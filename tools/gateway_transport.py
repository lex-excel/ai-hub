"""TEST-18: adapter for the already installed localhost LiteLLM gateway.

No automatic credential lookup; no production CLI entry; provider and model are fixed.
The caller must provide an approved credential accessor, actual preflight evidence,
a one-flight permit, and the factual event recorder. The worker still owns the ledger.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import http.client
import json
import os
import re
import time
from urllib.parse import urlencode

import bounded
import hub
import hubio
from gateway_receipt import ALIAS, capture, settle_evidence

MODEL="deepseek/deepseek-flash"
PROVIDER="deepseek-account"
MAX_BODY=65536
MAX_RECEIPT=131072

def _decode(raw):
    if not isinstance(raw,bytes):
        raise bounded.Stop("invalid_response")
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:
                raise bounded.Stop("duplicate_json")
            out[k]=v
        return out
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique)

def _payload(request, output_cap):
    bounded.require(isinstance(request,bytes) and len(request)<=12000,"dlp")
    obj=_decode(request)
    if type(obj) is dict and obj.get("kind")=="advice":
        bounded.require(set(obj)=={"kind","classification","question"} and obj["classification"]=="L0"
                        and isinstance(obj["question"],str) and 1<=len(obj["question"])<=2400,"dlp")
        content="Provide an advisory answer only. Do not execute actions or request credentials. "+obj["question"]
        bounded.integer(output_cap,1,512)
        return json.dumps({"model":ALIAS,"messages":[{"role":"user","content":content}],"max_tokens":output_cap,
                           "stream":False,"thinking":{"type":"disabled"},"num_retries":0,"disable_fallbacks":True},
                          ensure_ascii=True,separators=(",",":")).encode("ascii")
    bounded.require(type(obj) is dict and set(obj)=={"source","examples","response"}
                    and isinstance(obj["source"],str) and bounded.FIXTURE.fullmatch(obj["source"])
                    and obj["response"]=="operator" and type(obj["examples"]) is list
                    and len(obj["examples"])==2,"dlp")
    for row in obj["examples"]:
        bounded.require(type(row) is list and len(row)==3 and all(type(x) is int and -1000<=x<=1000 for x in row),"dlp")
    bounded.integer(output_cap,1,256)
    content="Choose one arithmetic operator matching these examples. Return exactly one JSON object with key operator and value +, -, or *.\n"+json.dumps(obj,ensure_ascii=True,separators=(",",":"))
    return json.dumps({"model":ALIAS,"messages":[{"role":"user","content":content}],"max_tokens":output_cap,
                       "stream":False,"thinking":{"type":"disabled"},"num_retries":0,"disable_fallbacks":True},
                      ensure_ascii=True,separators=(",",":")).encode("ascii")

def record_receipt(task,key,captured):
    """Durable local evidence, never the API response, credential or prompt."""
    bounded.require(re.fullmatch(r"T-[0-9]{4,8}",task) and re.fullmatch(r"[a-f0-9]{64}",key),"scope")
    folder=bounded.safe_child(hub.HUB,"artifacts",task,"bounded-"+key)
    run=hubio.read_json(bounded.safe_child(folder,"run.json"))
    bounded.require(run.get("task")==task and run.get("run_id")==key and run.get("events",[])[-1]["kind"]=="dispatch_intent","scope")
    target=bounded.safe_child(folder,"gateway-received.json")
    with target.open("x",encoding="utf-8") as f:
        json.dump({"task":task,"run_id":key,**captured},f)
        f.flush();os.fsync(f.fileno())

def _patch(raw):
    # A paid but invalid response is still settled; validation of change remains local.
    try:
        obj=_decode(raw)
        content=obj["choices"][0]["message"]["content"]
        if not isinstance(content,str) or len(content)>100:
            return {}
        ans=_decode(content.encode("utf-8"))
        return ans if type(ans) is dict and set(ans)=={"operator"} and ans.get("operator") in bounded.OPS else {}
    except (ValueError,KeyError,IndexError,TypeError,AttributeError):
        return {}

class LocalGateway:
    def __init__(self, *, credentials, authorize, signal, tariff_quote, connection=http.client.HTTPConnection,
                 sleep=time.sleep, now=lambda:datetime.now(timezone.utc), receipt_sink=record_receipt):
        self.credentials=credentials
        self.authorize=authorize
        self.signal=signal
        self.tariff_quote=tariff_quote
        self.connection=connection
        self.sleep=sleep
        self.now=now
        self.receipt_sink=receipt_sink
        self.sent=set()

    def _request(self, method, path, key, *, body=None, sent=None, received=None, max_size=MAX_BODY):
        # No configurable host, arbitrary URL, redirects, proxies or API-key logging.
        bounded.require(isinstance(key,str) and 0<len(key)<=4096 and "\r" not in key and "\n" not in key,"credential_unavailable")
        conn=self.connection("127.0.0.1",4000,timeout=30)
        try:
            headers={"Authorization":"Bearer "+key,"Accept":"application/json"}
            if method=="POST":
                headers["Content-Type"]="application/json"
            conn.request(method,path,body=body,headers=headers)
            if sent:
                sent()
            response=conn.getresponse()
            headers=response.getheaders()
            # Capture exact, unique call id before reading potentially incomplete/oversized body.
            ids=[value for name,value in headers if name.lower()=="x-litellm-call-id"]
            if received:
                captured=capture(response.status,{"x-litellm-call-id":ids[0]} if len(ids)==1 else {})
                received(captured)
            raw=response.read(max_size+1)
            bounded.require(len(raw)<=max_size,"response_too_large")
            return response.status,dict(headers),raw
        finally:
            conn.close()

    def send(self,key,request,*,model,input_cap,output_cap,max_kopecks,timeout,retries,task):
        bounded.require(model==MODEL and timeout==30 and retries==0,"route")
        bounded.integer(input_cap,1,1048576);bounded.integer(max_kopecks,1,3000)
        body=_payload(request,output_cap)
        # ASCII bytes give a conservative upper envelope for the small fixed prompt.
        bounded.require(len(body)+256<=input_cap,"input_bound")
        bounded.require(key not in self.sent and self.authorize(key,task,body,max_kopecks) is True,"permit_missing_or_replayed")
        post_key=self.credentials("completion")
        receipt_key=self.credentials("receipt")
        bounded.require(isinstance(post_key,str) and bool(post_key) and isinstance(receipt_key,str) and bool(receipt_key),"credential_unavailable")
        quote=self.tariff_quote()
        bounded.require(type(quote) is dict and set(quote)=={"input_usd","output_usd","fx","valid_until"},"unknown_cost")
        started=self.now()
        try:
            in_rate,out_rate,fx=map(lambda x:Decimal(str(x)),(quote["input_usd"],quote["output_usd"],quote["fx"]))
            valid_until=datetime.fromisoformat(quote["valid_until"])
            bounded.require(valid_until>=started+timedelta(seconds=30) and all(x.is_finite() and x>0 for x in (in_rate,out_rate,fx)),"unknown_cost")
            bound=(in_rate*input_cap+out_rate*output_cap)*fx/Decimal(1000000)
            bounded.require(bound<=Decimal(max_kopecks)/100,"budget")
        except (ValueError,TypeError,ArithmeticError):
            raise bounded.Stop("unknown_cost") from None
        self.sent.add(key)
        handle=None;seen=None
        def actual_start():
            nonlocal handle
            # Callback after request bytes were sent, not beforehand; in TEST this is a fixture.
            handle=self.signal("start",task,key,None)
        def actual_received(captured):
            nonlocal seen
            self.receipt_sink(task,key,captured);seen=captured
        try:
            status,headers,raw=self._request("POST","/v1/chat/completions",post_key,body=body,sent=actual_start,received=actual_received)
        except Exception:
            if handle is not None:
                self.signal("error",task,key,handle)
            raise bounded.Stop("unknown_outcome") from None
        if handle is not None:
            self.signal("done" if status==200 else "error",task,key,handle)
        bounded.require(seen is not None and bool(seen["call_id"]) and status==200,"unknown_outcome")
        end=self.now()
        query=urlencode({"request_id":seen["call_id"],"model_group":ALIAS,
                         "start_date":(started-timedelta(seconds=2)).strftime("%Y-%m-%d %H:%M:%S"),
                         "end_date":(max(end,started+timedelta(seconds=60))).strftime("%Y-%m-%d %H:%M:%S"),
                         "page":1,"page_size":2})
        # At most four bounded READ attempts for the same call-ID; log ingestion may lag. No second POST.
        proof=None
        for delay in (0,2,5,15):
            if delay:self.sleep(delay)
            try:
                log_status,_,log_raw=self._request("GET","/spend/logs/v2?"+query,receipt_key,max_size=MAX_RECEIPT)
                if log_status==200:
                    payload=_decode(log_raw)
                    rows=payload.get("data") if isinstance(payload,dict) else payload
                    if isinstance(rows,list) and len(rows)==1 and isinstance(rows[0],dict):
                        proof=settle_evidence(seen,rows[0],max_input=input_cap,max_output=output_cap,reserve_rub=Decimal(max_kopecks)/100,input_usd=in_rate,output_usd=out_rate,fx=fx)
                        if proof is not None:break
                    elif isinstance(rows,list) and len(rows)>1:
                        raise bounded.Stop("ambiguous_receipt")
            except bounded.Stop:
                raise
            except Exception:
                pass
        bounded.require(proof is not None,"unknown_outcome")
        advice=None
        if _decode(request).get("kind")=="advice":
            try:
                text=_decode(raw)["choices"][0]["message"]["content"]
                if isinstance(text,str) and 0<len(text)<=12000:advice=text
            except (ValueError,KeyError,IndexError,TypeError):pass
        return {"id":key,"final":True,"model":model,"requests":1,"input":proof["prompt_tokens"],
                "output":proof["completion_tokens"],"settled":True,"billed":int(Decimal(proof["actual_rub"])*100),
                "http":status,"patch":_patch(raw),"advice":advice,"receipt_sha256":proof["receipt_sha256"]}

class GatewayAdapter:
    """TEST worker injection point. Primary and policy must be actual trusted callbacks."""
    def __init__(self, *, policy, primary, gateway, ready):
        self.policy=policy; self._primary=primary; self.gateway=gateway; self._ready=ready
        self.task=None
    def contract(self,task,ref):
        self.task=task["id"] if isinstance(task,dict) else task
        return self.policy(task,ref)
    def primary(self,key):
        return self._primary(key)
    def ready(self,provider,model):
        return provider==PROVIDER and model==MODEL and self._ready() is True
    def send(self,key,request,**bounds):
        bounded.require(self.task is not None,"scope")
        return self.gateway.send(key,request,task=self.task,**bounds)
