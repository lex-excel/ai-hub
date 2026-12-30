from pathlib import Path
import os,sys,tempfile,subprocess,unittest,json,shutil,socket,time,urllib.request,zipfile
from unittest.mock import patch
root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/'tools')); import hub
class SafeDest(unittest.TestCase):
 def setUp(self):
  self.scope=tempfile.TemporaryDirectory(dir=root); self.addCleanup(self.scope.cleanup)
  self.base=Path(self.scope.name); self.h=self.base/'source';self.h.mkdir(); (self.h/'backups').mkdir()
  self.p=patch.object(hub,'HUB',self.h);self.p.start();self.addCleanup(self.p.stop)
 def test_nonempty_force(self):
  target=self.base/'existing';target.mkdir();sentinel=target/'sentinel.txt';sentinel.write_text('KEEP');
  with self.assertRaises(ValueError):hub._template_target(target,True)
  self.assertEqual(sentinel.read_text(),'KEEP')
 def test_empty_force(self):
  target=self.base/'empty';target.mkdir()
  with self.assertRaises(ValueError):hub._template_target(target,False)
  self.assertEqual(hub._template_target(target,True),target)
 def test_protected_source_and_ancestor(self):
  for p in [self.h,self.base,self.h/'tools'/'future']:
   with self.assertRaises(ValueError):hub._template_target(p,True)
 def test_file_archive_guard(self):
  target=self.base/'out'; archive=self.base/'out.zip';archive.write_text('KEEP')
  with self.assertRaises(ValueError):hub._template_target(target,True,True)
  self.assertEqual(archive.read_text(),'KEEP')
 def test_dest_file(self):
  p=self.base/'file';p.write_text('KEEP')
  with self.assertRaises(ValueError):hub._template_target(p,True)
  self.assertEqual(p.read_text(),'KEEP')
 def test_failed_stage_preserves_empty_destination(self):
  p=self.base/'empty';p.mkdir()
  from argparse import Namespace
  with patch.object(hub,'load_template_manifest',return_value={}),patch.object(hub,'_build_template',side_effect=ValueError('synthetic')):
   with self.assertRaises(SystemExit):hub.cmd_template_export(Namespace(out=p,force=True,zip=False))
  self.assertTrue(p.is_dir());self.assertEqual(list(p.iterdir()),[])
 def test_stage_failure_no_new_output(self):
  p=self.base/'new'
  from argparse import Namespace
  with patch.object(hub,'load_template_manifest',return_value={}),patch.object(hub,'_build_template',side_effect=ValueError('synthetic')):
   with self.assertRaises(SystemExit):hub.cmd_template_export(Namespace(out=p,force=True,zip=False))
  self.assertFalse(p.exists())
 def test_force_empty_publish(self):
  p=self.base/'empty';p.mkdir()
  from argparse import Namespace
  def fake(m,o): (o/'file').write_text('synthetic')
  with patch.object(hub,'load_template_manifest',return_value={}),patch.object(hub,'_build_template',side_effect=fake),patch.object(hub,'log_action'):
   hub.cmd_template_export(Namespace(out=p,force=True,zip=True))
  self.assertEqual((p/'file').read_text(),'synthetic');self.assertTrue(p.with_name('empty.zip').is_file())
 def test_manifest_traversal_rejected(self):
  out=self.base/'stage';out.mkdir()
  with self.assertRaises(ValueError):hub._build_template({'include':['../sentinel'],'transform':{}},out)
 def test_root_and_home_rejected_without_writes(self):
  for p in [Path(self.base.anchor),Path.home()]:
   with self.assertRaises(ValueError):hub._template_target(p,True)
 def test_secret_scan(self):
  p=self.base/'stage';p.mkdir(); (p/'x.js').write_text('const key="'+'sk-'+'A'*36+'";')
  self.assertEqual(len(hub.leak_scan(p,{'leak_patterns':[]})),1)
 def test_dlp_template_no_live_dictionary(self):
  man=hub.load_template_manifest.__globals__['TEMPLATE_DOC']
  if not man.is_file(): self.skipTest('source-only template manifest not distributed')
  import re
  m=json.loads(re.search(r'```json template-manifest\s*\n(.*?)\n```',man.read_text(encoding='utf8'),re.S).group(1)); self.assertNotIn('security/dictionary-ru.txt',m['include']);self.assertIn('security/dictionary-ru.txt',m['defaults'])
if __name__=='__main__':unittest.main()
