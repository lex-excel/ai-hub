import json, os, tempfile, threading, unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from urllib.parse import quote
from server import PanelServer
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();r=Path(self.tmp.name);(r/'storage').mkdir();(r/'tasks').mkdir();(r/'public').mkdir()
  (r/'storage/tasks.json').write_text(json.dumps({'tasks':{'items':[{'id':'T-0001','title':'Тест','password':'fake'}]}}),encoding='utf-8')
  (r/'storage/balances.json').write_text('{}',encoding='utf-8')
  (r/'storage/journal.jsonl').write_text('secret')
  (r/'tasks/T-0001-test.md').write_text('test',encoding='utf-8')
  (r/'public/index.html').write_text('<h1>AI-Hub</h1>',encoding='utf-8')
  (r/'.env').write_text('FAKE')
  self.server=PanelServer(r,0,public=r/'public',rules=[])
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
  self.base=f'http://127.0.0.1:{self.server.server_port}'
 def tearDown(self):
  self.server.shutdown();self.server.server_close();self.thread.join(2);self.tmp.cleanup()
 def get(self,p,headers=None):return urlopen(Request(self.base+p,headers=headers or {}),timeout=3)
 def path(self,p):return '/api/file?path='+quote(p,safe='')
 def status(self,p,code,headers=None):
  with self.assertRaises(HTTPError) as c:self.get(p,headers)
  self.assertEqual(c.exception.code,code)
 def test_health(self):self.assertTrue(json.load(self.get('/api/health'))['ready'])
 def test_no_duplicate_listener(self):
  with self.assertRaises(OSError):PanelServer(Path(self.tmp.name),self.server.server_port,public=Path(self.tmp.name)/'public',rules=[])
 def test_static(self):self.assertIn(b'AI-Hub',self.get('/').read())
 def test_safe_snapshot(self):
  v=json.loads(json.load(self.get(self.path('storage/tasks.json')))['text']);self.assertEqual(v['tasks']['items'][0],{'id':'T-0001','title':'Тест'})
 def test_task(self):self.assertEqual(json.load(self.get(self.path('tasks/T-0001-test.md')))['text'],'test')
 def test_secrets(self):
  for p in ['.env','storage/journal.jsonl','../.env','tasks/../.env','C:/Windows/win.ini','//server/share','tasks\\..\\.env','storage/tasks.json:stream','storage/./tasks.json']:
   with self.subTest(p=p):
    with self.assertRaises(HTTPError) as c:self.get(self.path(p))
    self.assertIn(c.exception.code,[400,403])
 def test_bad_host(self):self.status('/api/health',403,{'Host':'evil.test'})
 def test_cross_origin(self):self.status('/api/health',403,{'Origin':'https://evil.test'})
 def test_cross_site(self):self.status('/api/health',403,{'Sec-Fetch-Site':'cross-site'})
 def test_post(self):
  with self.assertRaises(HTTPError) as e:urlopen(Request(self.base+'/api/file',data=b'{}'),timeout=3)
  self.assertEqual(e.exception.code,405)
 def test_missing_source(self):self.status(self.path('storage/spend.json'),404)
 def test_headers(self):
  h=self.get('/').headers;self.assertEqual(h['Cache-Control'],'no-store');self.assertIn("connect-src 'self'",h['Content-Security-Policy']);self.assertIsNone(h.get('Access-Control-Allow-Origin'))
 def test_coordination_endpoint_guards(self):
  endpoint='/api/coordination'
  self.assertEqual(json.load(self.get(endpoint))['runs'],[])
  self.status(endpoint+'?path=anything',404)
  for headers in ({'Host':'evil.test'}, {'Origin':'https://evil.test'}, {'Sec-Fetch-Site':'cross-site'}):
   self.status(endpoint,403,headers)
  self.status(self.path('storage/coordination-events/run.jsonl'),403)
  with self.assertRaises(HTTPError) as e:
   urlopen(Request(self.base+endpoint,data=b'{}'),timeout=3)
  self.assertEqual(e.exception.code,405)
 def test_coordination_projection(self):
  folder=self.server.root/'storage'/'coordination-events'
  folder.mkdir()
  now=datetime.now(timezone.utc).isoformat()
  def event(kind,sequence,**extra):
   return json.dumps(dict(event_id=f'run:{sequence}',task_id='T-0001',run_id='run',
                          kind=kind,source='delegate',started_at=now,observed_at=now,
                          confirmed_model=None,**extra))
  path=folder/'run.jsonl'
  path.write_text('\n'.join(['x'*9000,'{',event('start',1),event('heartbeat',2,secret='canary'),event('heartbeat',2).replace('null','"forged-model"'),
                             event('heartbeat',3,requested_model='deepseek/deepseek-chat'),event('finish',4,receipt_written=True,ok=True),
                             event('heartbeat',5),'{'])+'\n',encoding='ascii')
  response=json.load(self.get('/api/coordination'))
  run,=response['runs']
  self.assertEqual([e['kind'] for e in run['events']],['start','heartbeat','finish'])
  self.assertEqual(run['latest']['event_id'],'run:4')
  self.assertNotIn('canary',json.dumps(response))
  self.assertNotIn('forged-model',json.dumps(response))
  self.assertEqual(run['events'][1]['requested_model'],'deepseek/deepseek-chat')
  path.unlink()
  folder.rmdir()
  folder.write_text('not a directory',encoding='ascii')
  self.status('/api/coordination',503)
 def test_coordination_skips_hardlinks(self):
  folder=self.server.root/'storage'/'coordination-events'
  folder.mkdir()
  try:
   os.link(self.server.root/'storage'/'journal.jsonl',folder/'linked.jsonl')
  except OSError as error:
   self.skipTest(str(error))
  self.assertEqual(json.load(self.get('/api/coordination'))['runs'],[])
if __name__=='__main__':unittest.main(verbosity=2)
