import json, os, tempfile, threading, unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from urllib.parse import quote
from server import PanelServer, DotObservationCache, DotObservationBusy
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
 def test_dot_busy_is_not_source_unavailable(self):
  self.server.dot_cache=DotObservationCache(lambda: {'dot_status':'ok','dot_attempts':[]},lock_timeout=.03)
  self.server.dot_cache.lock.acquire()
  try:self.status('/api/dot',503)
  finally:self.server.dot_cache.lock.release()
  self.assertEqual(json.load(self.get('/api/dot'))['dot_status'],'ok')
 def test_dot_source_invalidates_cache(self):
  now=[0]; responses=iter([{'dot_status':'ok','dot_attempts':[{'phase':'start'}]}, {'dot_status':'partial','dot_attempts':[]}])
  cache=DotObservationCache(lambda:next(responses),monotonic=lambda:now[0])
  self.assertEqual(cache.get()['dot_status'],'ok');self.assertEqual(cache.get()['dot_status'],'ok')
  now[0]=2.01;self.assertEqual(cache.get(),{'dot_status':'partial','dot_attempts':[]})
  self.assertIsNone(cache.value)
 def test_dot_parallel_coalesces_slow_read(self):
  entered=threading.Event();release=threading.Event();calls=[];out=[]
  def read():
   calls.append(1);entered.set();self.assertTrue(release.wait(2));return {'dot_status':'ok','dot_attempts':[]}
  cache=DotObservationCache(read,lock_timeout=1)
  first=threading.Thread(target=lambda:out.append(cache.get()));first.start();self.assertTrue(entered.wait(1))
  other=threading.Thread(target=lambda:out.append(cache.get()));other.start();release.set();first.join(2);other.join(2)
  self.assertEqual(len(calls),1);self.assertEqual(len(out),2);self.assertTrue(all(d['dot_status']=='ok' for d in out))
 def test_dot_real_read_failure_is_unavailable(self):
  def fail():raise OSError('test')
  self.server.dot_cache=DotObservationCache(fail)
  d=json.load(self.get('/api/dot'));self.assertEqual(d['dot_status'],'unavailable');self.assertEqual(d['dot_attempts'],[])
 def test_display_query_exact_only(self):
  self.assertIn(b'AI-Hub',self.get('/?display=1').read())
  self.assertIn(b'AI-Hub',self.get('/index.html?display=1').read())
  for p in ['/?display=0','/?display=1&x=2','/?display=1&display=1','/app.js?display=1','/?path=storage/tasks.json']:
   self.status(p,404)
  self.status('/?display=1',403,{'Host':'evil.test'})
  self.status('/?display=1',403,{'Origin':'https://evil.test'})
 def test_snapshot_etag_exact_scrubbed_representation(self):
  endpoint=self.path('storage/tasks.json'); path=self.server.root/'storage/tasks.json'
  with self.get(endpoint) as response:
   tag=response.headers['ETag']; before=json.load(response);self.assertNotIn('fake',before['text']);self.assertEqual(response.headers['Cache-Control'],'no-store')
  with self.assertRaises(HTTPError) as caught:self.get(endpoint,{'If-None-Match':tag})
  result=caught.exception;self.assertEqual(result.code,304);self.assertEqual(result.headers['ETag'],tag);self.assertEqual(result.headers['Cache-Control'],'no-store');self.assertEqual(result.read(),b'')
  original=path.stat();body=path.read_text(encoding='utf-8').replace('fake','FAKE');path.write_text(body,encoding='utf-8');os.utime(path,ns=(original.st_atime_ns,original.st_mtime_ns))
  self.status(endpoint,304,{'If-None-Match':tag}) # sensitive-only change leaves identical scrubbed representation
  body=body.replace('T-0001','T-0002');path.write_text(body,encoding='utf-8');os.utime(path,ns=(original.st_atime_ns,original.st_mtime_ns))
  with self.get(endpoint,{'If-None-Match':tag}) as response:
   self.assertEqual(response.code,200);self.assertNotEqual(response.headers['ETag'],tag);self.assertIn('T-0002',json.load(response)['text'])
  path.write_text('{broken',encoding='utf-8');self.status(endpoint,400,{'If-None-Match':tag});path.unlink();self.status(endpoint,404,{'If-None-Match':tag})
 def test_conditional_does_not_bypass_guards_or_cache_documents(self):
  endpoint=self.path('storage/tasks.json');tag=self.get(endpoint).headers['ETag']
  for h in ({'Host':'evil.test'},{'Origin':'https://evil.test'},{'Sec-Fetch-Site':'cross-site'}): self.status(endpoint,403,{**h,'If-None-Match':tag})
  self.status(self.path('storage/journal.jsonl'),403,{'If-None-Match':tag})
  self.assertEqual(self.get(self.path('tasks/T-0001-test.md'),{'If-None-Match':tag}).code,200)
  self.assertIsNone(self.get(self.path('tasks/T-0001-test.md')).headers['ETag'])
 def test_conditional_snapshot_transfer_measure(self):
  endpoint=self.path('storage/tasks.json'); path=self.server.root/'storage/tasks.json'
  path.write_text(json.dumps({'generated_at':'synthetic','tasks':{'items':[{'id':f'T-{i:04d}','title':'X'*650} for i in range(406)]}}),encoding='utf-8')
  with self.get(endpoint) as response:
   tag=response.headers['ETag']; size=len(response.read())
  transferred=size
  for i in range(14):
   with self.assertRaises(HTTPError) as caught:self.get(endpoint,{'If-None-Match':tag})
   self.assertEqual(caught.exception.code,304);transferred+=len(caught.exception.read())
  self.assertEqual(transferred,size)
  print(f'\nSYNTHETIC 15 polls: full body {size*15} bytes; conditional body {transferred} bytes (headers excluded).')
if __name__=='__main__':unittest.main(verbosity=2)


class MergedRoleDeadlineTests(unittest.TestCase):
    def test_capability_expiry_is_not_hidden_by_parent(self):
        from server import role_deadline
        rows=[{'role':'technician','phase':'unknown','capabilities':[
            {'source_role':'model-watch','phase':'heartbeat','heartbeat':990000,'freshness':'fresh'},
            {'source_role':'backup','phase':'unknown'}]}]
        self.assertEqual(role_deadline(rows,1109),1)
        self.assertEqual(role_deadline(rows,1110),0)
