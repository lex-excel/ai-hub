import datetime as dt, pathlib, tempfile, unittest, sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"tools"))
import automation_cycle as a
class Tests(unittest.TestCase):
 def test_due(self):
  n=dt.datetime(2026,12,22,10,10,tzinfo=a.MSK)
  self.assertEqual(a.due("data-lineage",n),"2026-12-22")
  self.assertEqual(a.due("docs",n),"2026-12-21")
  self.assertEqual(a.due("github-snapshot",n),"2026-12-20")
  self.assertIsNone(a.due("audit",n))
 def test_one_claim(self):
  with tempfile.TemporaryDirectory() as t:
   r=pathlib.Path(t);period="2026-12-22"
   self.assertTrue(a.claim(r,"data-lineage",period,"dot")[0])
   self.assertFalse(a.claim(r,"data-lineage",period,"codex")[0])
   self.assertEqual(a.finish(r,"data-lineage",period,"completed","proof")["state"],"completed")
   self.assertFalse(a.claim(r,"data-lineage",period,"dot")[0])
 def test_partial_not_completed(self):
  with tempfile.TemporaryDirectory() as t:
   r=pathlib.Path(t);a.claim(r,"docs","2026-12-21","dot")
   self.assertEqual(a.finish(r,"docs","2026-12-21","partial","missing access")["state"],"partial")
 def test_path_rejected(self):
  with self.assertRaises(ValueError):a.record_path(pathlib.Path("."),"docs","../bad")
if __name__=="__main__":unittest.main()
