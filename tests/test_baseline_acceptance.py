"""Synthetic offline regression for the P-0062 risk-v1 baseline acceptance receipt."""
import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import hubtest  # isolated temporary directories
import task_acceptance as a
import hub
class Baseline(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.project=Path(self.temp.name).resolve();self.root=self.project/'artifacts/T-1234';self.root.mkdir(parents=True)
  self.names=['tools/hub.py'];self.meta={'id':'T-1234','type':'code-change','weight':'heavy','project':'ai-hub','baseline_policy':a.BASELINE_POLICY};self.scope='x'*64
  for n,v in [('tools/hub.py','from pathlib import Path\n'),('tools/worker.py','print(1)\n'),('tests/test_one.py','def test_one(): pass\n'),('docs/example.md','hello')]:
   p=self.project/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(v,encoding='utf8')
  self.p=patch.object(a,'review_project',return_value=self.project);self.p.start();self.addCleanup(self.p.stop)
  (self.root/'targeted.log').write_text('targeted synthetic evidence',encoding='utf8');self.baseline()
 def baseline(self,**kwargs):
  log=self.root/'baseline.log';log.write_text('....s\n----------------------------------------------------------------------\nRan 5 tests in 0.012s\n\nOK (skipped=1)\n',encoding='utf8')
  value=a.baseline_context(self.root,self.meta,self.scope,self.names);value.update(exit=0,total=5,passed=4,failed=0,skipped=1,skip_reason='synthetic platform skip',log='baseline.log',log_sha256=hashlib.sha256(log.read_bytes()).hexdigest());value.update(kwargs)
  p=self.root/'baseline.json';p.write_text(json.dumps(value),encoding='utf8');(self.root/'review.md').write_text('Independent reviewer checked exact baseline '+hashlib.sha256(p.read_bytes()).hexdigest(),encoding='utf8');return value
 def record(self,**kwargs):
  options=dict(checked='targeted and full baseline',artifacts=['targeted.log'],executor='executor',reviewer='reviewer',review='review.md',result_files=self.names,baseline_artifact='baseline.json');options.update(kwargs);return a.record(self.root,self.meta,self.scope,**options)
 def verify(self):return a.verify(self.root,self.meta,self.scope)
 def test_positive(self): self.record();self.assertIn('full baseline: 4/5, skipped 1',self.verify())
 def test_missing_baseline_new_shared(self):
  with self.assertRaises(ValueError):self.record(baseline_artifact=None)
 def test_legacy_no_baseline(self):
  self.meta.pop('baseline_policy');self.record(baseline_artifact=None);self.assertTrue(self.verify())
 def test_noncore_independent_no_baseline(self):
  self.names=['docs/example.md'];self.record(baseline_artifact=None);self.assertTrue(self.verify())
 def test_checklist_unchanged(self):
  self.meta.update(type='summary',weight='light');self.assertEqual(self.verify(),'')
 def test_empty_result_files(self):
  with self.assertRaises(ValueError):self.record(result_files=[])
 def test_wrong_scope(self):
  self.baseline(scope='other');
  with self.assertRaises(ValueError):self.record()
 def test_wrong_result_file(self):
  self.baseline(result_files=[])
  with self.assertRaises(ValueError):self.record()
 def test_old_inventory(self):
  self.baseline();(self.project/'tools/worker.py').write_text('changed')
  with self.assertRaises(ValueError):self.record()
 def test_inventory_changes_after_receipt(self):
  self.record();(self.project/'tests/test_one.py').write_text('changed')
  with self.assertRaises(ValueError):self.verify()
 def test_unrelated_runtime_ignored(self):
  self.record();p=self.project/'storage/private.json';p.parent.mkdir();p.write_text('synthetic');self.assertTrue(self.verify())
 def test_failed_exit(self):
  self.baseline(exit=1)
  with self.assertRaises(ValueError):self.record()
 def test_boolean_exit(self):
  self.baseline(exit=False)
  with self.assertRaises(ValueError):self.record()
 def test_wrong_count(self):
  self.baseline(passed=5)
  with self.assertRaises(ValueError):self.record()
 def test_skip_no_reason(self):
  self.baseline(skip_reason='')
  with self.assertRaises(ValueError):self.record()
 def test_narrow_suite(self):
  self.baseline(command=a.BASELINE_COMMAND+' -p test_one.py')
  with self.assertRaises(ValueError):self.record()
 def test_altered_log(self):
  self.record();(self.root/'baseline.log').write_text('changed')
  with self.assertRaises(ValueError):self.verify()
 def test_fake_passing_text(self):
  value=self.baseline();log=self.root/'baseline.log';log.write_text('Everything passed!');value['log_sha256']=hashlib.sha256(log.read_bytes()).hexdigest();p=self.root/'baseline.json';p.write_text(json.dumps(value));(self.root/'review.md').write_text(hashlib.sha256(p.read_bytes()).hexdigest());
  with self.assertRaises(ValueError):self.record()
 def test_wrong_reviewer_baseline_sha(self):
  (self.root/'review.md').write_text('no baseline cited')
  with self.assertRaises(ValueError):self.record()
 def test_same_reviewer(self):
  with self.assertRaises(ValueError):self.record(reviewer='EXECUTOR')
 def test_missing_baseline_in_stored_receipt(self):
  self.record();p=self.root/'acceptance.json';v=json.loads(p.read_text());v.pop('baseline');p.write_text(json.dumps(v));
  with self.assertRaises(ValueError):self.verify()
 def test_path_escape(self):
  self.baseline(log='../outside.log');
  with self.assertRaises(ValueError):self.record()
 def test_unknown_policy(self):
  self.meta['baseline_policy']='unknown'
  with self.assertRaises(ValueError):self.record()
 def test_baseline_context_read_only(self):
  before=sorted(str(p) for p in self.root.iterdir());a.baseline_context(self.root,self.meta,self.scope,self.names);self.assertEqual(before,sorted(str(p) for p in self.root.iterdir()))
 def test_scope_digest_old_unchanged_new_bound(self):
  meta={'id':'T-1234','project':'ai-hub','title':'synthetic','level':'L1','scope_version':'2','type':'code-change','weight':'heavy'};body='## Goal\nFixture\n'
  # Frozen old scope_digest fixture computed using the pre-change algorithm.
  before=hashlib.sha256(json.dumps([('title','synthetic'),('project','ai-hub'),('level','L1'),('type','code-change'),('weight','heavy'),('Goal','Fixture')],ensure_ascii=False).encode()).hexdigest()
  self.assertEqual(before,hub.scope_digest(meta,body));meta['baseline_policy']=a.BASELINE_POLICY;self.assertNotEqual(before,hub.scope_digest(meta,body))
if __name__=='__main__':unittest.main(verbosity=2)
