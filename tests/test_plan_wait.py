import os, subprocess, sys, tempfile, unittest
from pathlib import Path
from datetime import datetime, timedelta
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hubtest
import balances

CLI = Path(__file__).resolve().parents[1] / "tools" / "hub.py"

class PlanWaitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.call("plan", "add", "synthetic plan")
        self.card = next((self.root/"plans").glob("P-0001-*.md"))

    def call(self,*args,ok=True):
        r=subprocess.run([sys.executable,str(CLI),*args],env={**os.environ,"AI_HUB_ROOT":str(self.root)},capture_output=True,encoding="utf-8")
        self.assertEqual(r.returncode==0,ok,r.stdout+r.stderr)
        return r.stdout

    def snap(self, task_status=None):
        return balances.open_plans(self.root/"plans",task_status=task_status)["recent"]["items"][0]

    def activate(self):
        self.call("plan","status","P-0001","ACTIVE")

    def test_explicit_lifecycle_and_dates(self):
        self.call("plan","wait","P-0001","--reason","night",ok=False)
        self.activate()
        self.assertNotIn("wait",self.snap())
        self.assertNotIn("P-0001",self.call("plan","list","--waiting"))
        for due in ("2026-02-30 09:00","bad","2000-01-01 09:00","2099-1-01 09:00"):
            self.call("plan","wait","P-0001","--reason","night","--due",due,ok=False)
        due=(datetime.now()+timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
        self.call("plan","wait","P-0001","--reason","night","--due",due)
        snap=self.snap()
        self.assertEqual(snap["status"],"ACTIVE")
        self.assertEqual(snap["effective"],"WAITING")
        self.assertEqual(snap["wait"]["until"],due)
        self.assertEqual(snap["waiting"]["on"],"event")
        self.assertIn("WAITING",self.call("plan","list","--waiting"))
        self.call("plan","wait","P-0001","--reason","duplicate",ok=False)
        self.call("plan","resume","P-0001","--note","   ",ok=False)
        self.call("plan","resume","P-0001","--note","night confirmed")
        self.assertNotIn("wait",self.snap())
        self.assertEqual(self.snap()["effective"],"ACTIVE")
        self.call("plan","resume","P-0001","--note","again",ok=False)

    def test_pause_clears_and_no_due_event(self):
        self.activate()
        self.call("plan","wait","P-0001","--reason","event")
        self.assertEqual(self.snap()["wait"]["until"],"")
        self.call("plan","status","P-0001","PAUSED","--note","deferred")
        self.assertNotIn("wait",self.snap())
        self.call("plan","status","P-0001","ACTIVE")
        self.assertNotIn("wait",self.snap())

    def test_owner_wait_not_replaced_by_event(self):
        self.activate()
        text=self.card.read_text(encoding="utf-8")
        self.card.write_text(text.replace("## Нужно от владельца\n", "## Нужно от владельца\nНужно решение.\n"),encoding="utf-8")
        self.call("plan","wait","P-0001","--reason","night",ok=False)
        self.assertEqual(self.snap()["waiting"]["on"],"owner")
        self.assertNotIn("wait",self.snap())

    def test_owner_section_after_event_keeps_metadata_but_changes_display(self):
        self.activate()
        self.call("plan","wait","P-0001","--reason","night")
        text=self.card.read_text(encoding="utf-8")
        self.card.write_text(text.replace("## Нужно от владельца\n", "## Нужно от владельца\nНужно решение.\n"),encoding="utf-8")
        self.assertEqual(self.snap()["waiting"]["on"],"owner")
        self.assertNotIn("wait",self.snap())
        self.assertNotIn("P-0001",self.call("plan","list","--waiting"))
        self.assertNotIn("WAITING",self.call("plan","list"))
        self.assertIn("wait_reason: night",self.card.read_text(encoding="utf-8"))
        self.card.write_text(text,encoding="utf-8")
        self.assertEqual(self.snap()["effective"],"WAITING")
        self.assertIn("P-0001",self.call("plan","list","--waiting"))

    def test_stale_due_remains_waiting_until_explicit_resume(self):
        self.activate()
        self.call("plan","wait","P-0001","--reason","event","--due","2099-01-08 09:00")
        text=self.card.read_text(encoding="utf-8").replace("2099-01-08 09:00","2000-01-08 09:00")
        self.card.write_text(text,encoding="utf-8")
        self.assertEqual(self.snap()["effective"],"WAITING")
        self.assertEqual(self.snap()["wait"]["until"],"2000-01-08 09:00")

    def test_api_scrub_preserves_wait_only_metadata(self):
        import importlib.util
        base=CLI.parent.parent/"integrations"/"web-panel"
        sys.path.append(str(base))
        try:
            spec=importlib.util.spec_from_file_location("panel_server_test",base/"server.py")
            mod=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.activate()
            self.call("plan","wait","P-0001","--reason","night")
            fixture={"plans":{"items":[{**self.snap(),"password":"fake"}]}}
            item=mod.scrub(fixture)["plans"]["items"][0]
            self.assertEqual(item["wait"]["reason"],"night")
            self.assertNotIn("password",item)
            self.assertTrue(mod.allowed("storage/tasks.json",[]))
            self.assertFalse(mod.allowed("storage/journal.jsonl",[]))
        finally:
            sys.path.remove(str(base))

    def test_linked_task_wait_is_not_running(self):
        result=balances.plan_work({"T-0001":"WAITING_EVENT","T-0002":"RUNNING","T-0003":"REVIEW"},["T-0001","T-0002","T-0003"])
        self.assertEqual(result["state"],"running")
        self.assertEqual(result["waiting"],["T-0001"])
        self.assertEqual(result["running"],["T-0002"])
        self.assertEqual(result["review"],["T-0003"])
