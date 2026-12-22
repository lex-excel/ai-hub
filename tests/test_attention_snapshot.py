import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import attention_snapshot as a

class AttentionSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.path=self.root/"storage/attention.json"
        self.path.parent.mkdir()
    def tearDown(self): self.tmp.cleanup()
    def put(self,age=0,ok=True):
        self.path.write_text(json.dumps({"ok":ok,"items":[],"checked_at":(dt.datetime.now(dt.timezone.utc)-dt.timedelta(seconds=age)).isoformat()}))
    def test_fresh_skips(self):
        self.put()
        self.assertEqual(a.publish(self.root,lambda _: self.fail("unexpected collection")),"FRESH_SKIP")
    def test_stale_refresh(self):
        self.put(180)
        self.assertEqual(a.publish(self.root,lambda _: {"items":[{"id":"T-0001"}],"receipts":{}}),"UPDATED")
        result=json.loads(self.path.read_text())
        self.assertTrue(a.fresh(self.path))
        self.assertEqual(result["count"],1)
        self.assertEqual(result["schema"],1)
    def test_invalid_and_failed_are_stale(self):
        self.path.write_text("{")
        self.assertFalse(a.fresh(self.path))
        self.put(ok=False)
        self.assertFalse(a.fresh(self.path))
    def test_concurrent_publication(self):
        self.put(180)
        def runner(_):
            self.put()
            return {"items":[{"id":"T-0001"}]}
        self.assertEqual(a.publish(self.root,runner),"FRESH_SKIP_AFTER_COLLECT")
        self.assertEqual(json.loads(self.path.read_text())["items"],[])
    def test_failed_collection_preserves_previous(self):
        self.put(180)
        old=self.path.read_bytes()
        def runner(_):raise ValueError("failure")
        with self.assertRaises(ValueError):a.publish(self.root,runner)
        self.assertEqual(old,self.path.read_bytes())
if __name__=="__main__":unittest.main()
