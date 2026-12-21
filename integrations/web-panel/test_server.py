import json, tempfile, threading, unittest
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
if __name__=='__main__':unittest.main(verbosity=2)
