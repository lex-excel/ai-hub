import json, tempfile, threading, unittest, os, copy
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from server import PanelServer, project_goals
def sample():
 return {'schema':1,'goals':[{'id':'test','title':'Goal','project':'Synthetic','why':'Benefit','deadline':'2027','updated':'2026-12-30','metrics':[{'label':'Amount','target':100,'actual':None,'unit':'RUB','period':'2027'}],'next':{'task':'T-0001','title':'Next','detail':'Practice','when':'Jan','duration':'15 min'},'planRefs':['P-0001'],'currentStage':'one','stages':[{'id':'one','period':'Jan','title':'Stage','detail':'Task','refs':['T-0001'],'steps':[{'when':'Jan','title':'Record','detail':'Local','ref':'T-0001'}]}]}]}
class Goals(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'storage').mkdir();(self.root/'public').mkdir()
  self.p=self.root/'storage/goals.json';self.p.write_text(json.dumps(sample()),encoding='utf-8')
  self.srv=PanelServer(self.root,0,public=self.root/'public',rules=[]);self.worker=threading.Thread(target=self.srv.serve_forever,daemon=True);self.worker.start();self.url='http://127.0.0.1:'+str(self.srv.server_port)+'/api/file?path=storage%2Fgoals.json'
 def tearDown(self):self.srv.shutdown();self.srv.server_close();self.worker.join(3);self.tmp.cleanup()
 def deny(self,code,headers=None,url=None,data=None):
  with self.assertRaises(HTTPError)as c:urlopen(Request(url or self.url,headers=headers or {},data=data),timeout=3)
  self.assertEqual(c.exception.code,code)
 def test_valid_and_conditional(self):
  with urlopen(self.url,timeout=3)as r:
   e=r.headers['ETag'];self.assertEqual(json.loads(json.load(r)['text']),sample())
  self.deny(304,{'If-None-Match':e})
 def test_cross_site_write_stat(self):
  self.deny(403,{'Origin':'https://evil.test'}); self.deny(403,{'Sec-Fetch-Site':'cross-site'}); self.deny(405,data=b'{}');self.deny(403,url=self.url+'&kind=stat')
 def test_no_extra_keys(self):
  d=sample();d['goals'][0]['secret']='fake';self.p.write_text(json.dumps(d),encoding='utf-8');self.deny(400)
 def test_bad_actual(self):
  d=sample();d['goals'][0]['metrics'][0]['actual']=True;self.p.write_text(json.dumps(d),encoding='utf-8');self.deny(400)
 def test_bounded(self):
  self.p.write_bytes(b' '*65537);self.deny(400)
 def test_hardlink(self):
  q=self.root/'storage/other.json'
  try:os.link(self.p,q)
  except OSError:self.skipTest('hardlinks not supported')
  self.deny(503)
 def test_archive_paths(self):
  d=sample();d['goals'][0]['refPaths']={'T-0001':'tasks/T-0001-prototype.md'}
  self.p.write_text(json.dumps(d),encoding='utf-8')
  with urlopen(self.url,timeout=3)as r:self.assertEqual(json.loads(json.load(r)['text']),d)
  d['goals'][0]['refPaths']['T-0001']='plans/P-0001-secret.md';self.p.write_text(json.dumps(d),encoding='utf-8');self.deny(400)
 def test_historical_evidence(self):
  d=sample();d['goals'][0]['stages'][0]['completedEvidence']={'date':'2026-12-30','result':'Verified'}
  self.p.write_text(json.dumps(d),encoding='utf-8')
  with urlopen(self.url,timeout=3)as r:self.assertEqual(json.loads(json.load(r)['text']),d)
 def test_archive_lifecycle(self):
  d=sample();d['goals'][0]['archived']=True;self.p.write_text(json.dumps(d),encoding='utf-8')
  with urlopen(self.url,timeout=3)as r:self.assertEqual(json.loads(json.load(r)['text']),d)
  d['goals'][0]['archived']='false';self.p.write_text(json.dumps(d),encoding='utf-8');self.deny(400)
 def test_missing(self):
  self.p.unlink();self.deny(404)
if __name__=='__main__':unittest.main()
