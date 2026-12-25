import json,os,sys,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'integrations/web-panel'))
import role_execution as re
import dot_work,role_signal
class DotParallel(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name).resolve();self.now=2_000_000
  for n in ('agents','storage','tasks','plans'):(self.root/n).mkdir()
  (self.root/'agents/office.json').write_text(json.dumps([{'id':'analyst','name':'Analyst','source':'role'}]),encoding='utf8')
  for t in ('T-0100','T-0101','T-0102'):(self.root/'tasks'/f'{t}.md').write_text(f'---\nid: {t}\nstatus: RUNNING\n---\n',encoding='utf8')
  (self.root/'plans/P-0100.md').write_text('---\nid: P-0100\ntasks: T-0100, T-0101\n---\n',encoding='utf8')
 def emit(self,p,**kw):
  with patch.object(re,'clock',return_value=self.now):return dot_work.attest(self.root,p,**kw)
 def start(self,t='T-0100',p='P-0100'):return self.emit('start',task=t,plan=p)
 def read(self):return re.read_dot_attempts(self.root,self.now)
 def test_parallel_end_independent(self):
  a=self.start(); self.now+=100; b=self.start('T-0101');self.assertNotEqual(a,b)
  rows,status=self.read();self.assertEqual(status,'ok');self.assertEqual({x['task_id'] for x in rows},{'T-0100','T-0101'});self.assertTrue(all(x['freshness']=='fresh' and 'execution' not in x and x['execution_id'] not in (a,b) for x in rows))
  self.now+=100;self.emit('heartbeat',attempt=a);self.emit('done',attempt=b)
  rows,status=self.read();self.assertEqual({x['task_id']:x['phase'] for x in rows},{'T-0100':'heartbeat','T-0101':'done'})
  with self.assertRaises(ValueError):self.emit('heartbeat',attempt=b)
  with patch.object(role_signal.time,'time',return_value=self.now/1000),patch.object(re,'clock',return_value=self.now):
   data=role_signal.snapshot(self.root); dot=next(x for x in data if x['role']=='dot-work');self.assertEqual(dot['dot_status'],'ok');self.assertEqual(dot['task_id'],'T-0100');self.assertEqual(len(dot['dot_attempts']),2);self.assertNotIn('execution',dot);self.assertEqual(sum(x['role']=='dot-work' for x in data),1)
 def test_legacy_handle_survives_parallel_start(self):
  folder=self.root/'storage/role-signals';folder.mkdir();a='a'*32; old=dict(role='dot-work',source='coordinator-report',execution=a,phase='start',started=self.now,heartbeat=self.now,task_id='T-0100',plan_id='P-0100');(folder/'dot-work.json').write_text(json.dumps(old),encoding='utf8')
  self.now+=50;b=self.start('T-0101');self.emit('done',attempt=a);self.assertTrue((folder/'dot-work.json').exists());self.assertEqual({x['task_id']:x['phase'] for x in self.read()[0]},{'T-0100':'done','T-0101':'start'});self.assertTrue(re.dot_path(self.root,b).exists())
 def test_same_task_no_duplicate_and_stale_explicit_reobserve(self):
  a=self.start();self.now+=1
  with self.assertRaises(ValueError):self.start()
  self.now+=re.TTL_MS;self.assertEqual(self.read()[0][0]['freshness'],'stale')
  with self.assertRaises(ValueError):self.emit('heartbeat',attempt=a)
  self.emit('reobserve',attempt=a);self.assertEqual(self.read()[0][0]['freshness'],'fresh');self.assertEqual(self.read()[0][0]['started'],2_000_000)
  with self.assertRaises(ValueError):self.emit('reobserve',attempt=a)
  self.now+=re.TTL_MS;b=self.start();self.assertNotEqual(a,b)
  with self.assertRaises(ValueError):self.emit('reobserve',attempt=a)
  self.emit('done',attempt=a);self.assertEqual({x['freshness'] for x in self.read()[0]},{'fresh','terminal'})
 def test_partial_and_immutability(self):
  a=self.start();self.now+=10
  with self.assertRaises(ValueError):self.emit('heartbeat',attempt=a,task='T-0101')
  with self.assertRaises(ValueError):self.start('T-0102')
  bad=self.root/'storage/role-signals/dot-work-malformed.json';bad.write_text('{}',encoding='utf8'); self.assertEqual(self.read()[1],'partial')
  with self.assertRaises(ValueError):self.start('T-0101')
  with patch.object(role_signal.time,'time',return_value=self.now/1000),patch.object(re,'clock',return_value=self.now):
   dot=next(x for x in role_signal.snapshot(self.root) if x['role']=='dot-work');self.assertEqual(dot['dot_attempts'],[]);self.assertEqual(dot['phase'],'unavailable')
  bad.unlink();p=re.dot_path(self.root,a);d=p.read_text();p.write_text(d.replace('"source":','"source":"duplicate","source":'),encoding='utf8');self.assertEqual(self.read()[1],'partial')
 def test_unknown_and_capacity_lock(self):
  self.assertEqual(self.read(),([], 'ok'));a=self.start();self.now+=1
  folder=self.root/'storage/role-signals'
  with re.exclusive(folder/'dot-work.lock'):
   with self.assertRaises(FileExistsError):self.start('T-0101')
  with patch.object(re,'MAX_FILES',1),self.assertRaises(ValueError):self.start('T-0101')
  self.assertTrue(re.dot_path(self.root,a).exists())
 def test_core_report_and_exact_link_validation(self):
  self.emit('start');self.now+=1;self.start();self.assertEqual(len(self.read()[0]),2)
  with self.assertRaises(ValueError):self.emit('start')
  self.now+=30; (self.root/'tasks/T-0100-copy.md').write_text('---\nid: T-0100\n---\n');self.assertEqual(self.read()[1],'partial')
 def test_archived_terminal_does_not_hide_current_task(self):
  a=self.start();self.now+=1;self.emit('done',attempt=a);self.now+=1;self.start('T-0101');(self.root/'tasks/T-0100.md').unlink()
  rows,status=self.read();self.assertEqual(status,'ok');self.assertEqual([x['task_id'] for x in rows if x['freshness']=='fresh'],['T-0101'])
 def test_terminal_retention_and_separate_ids(self):
  a=self.start();self.now+=1;self.emit('done',attempt=a);self.now+=re.TERMINAL_VIEW_MS;self.assertEqual(self.read(),([], 'ok'));self.assertTrue(re.dot_path(self.root,a).exists())
 def test_hardlink_rejected(self):
  a=self.start(); p=re.dot_path(self.root,a)
  try:os.link(p,p.with_suffix('.copy'))
  except OSError:self.skipTest('hardlink unavailable')
  self.assertEqual(self.read()[1],'partial')
  self.now+=1
  with self.assertRaises(OSError):self.emit('heartbeat',attempt=a)
if __name__=='__main__':unittest.main()
