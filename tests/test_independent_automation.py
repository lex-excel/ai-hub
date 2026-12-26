"""Проверка переносимой привязки независимого исполнителя и квитанций."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"tools"))
import agents
import automation_cycle

class IndependentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"hub"
        (self.root/"config").mkdir(parents=True)
        (self.root/"config/autotasks.yaml").write_text("- id: model-watch\n  source_kind: dsh\n  weekly: MO 09:00\n  state: model-watch\n",encoding="utf-8")
        self.local=Path(self.tmp.name)/"profile"
        self.registry=self.local/"AI-Hub/automations/autotasks.yaml"
        self.registry.parent.mkdir(parents=True)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ,{"LOCALAPPDATA":str(self.local)}).start()
    def bind(self,extra=""):
        self.registry.write_text(f"hub: {self.root}\n- id: model-watch\n  source_kind: dot\n  cycle_runner: true\n  automation_id: example\n"+extra,encoding="utf-8")
    def test_binding_and_completed(self):
        self.bind()
        job=agents.load_autotasks(self.root)[0]
        self.assertEqual(job["source_kind"],"dot")
        now=datetime(2026,12,28,10,tzinfo=automation_cycle.MSK)
        due=automation_cycle.due("model-watch",now)
        claimed, run = automation_cycle.claim(self.root,"model-watch",due,"dot",now)
        self.assertTrue(claimed)
        automation_cycle.finish(self.root,"model-watch",due,"completed","synthetic",now,
                                attempt=run["attempt"])
        result=agents.autotask_status(job,self.root,now.astimezone().replace(tzinfo=None))
        self.assertEqual(result["status"],"ok")
        self.assertEqual(result["source"]["kind"],"dot")
    def test_wrong_hub_ignored(self):
        self.bind()
        self.registry.write_text(self.registry.read_text(encoding="utf-8").replace(str(self.root),str(self.local)),encoding="utf-8")
        self.assertEqual(agents.load_autotasks(self.root)[0]["source_kind"],"dsh")
    def test_unapproved_fields_rejected(self):
        self.bind("  state: release-state\n")
        with self.assertRaises(ValueError): agents.load_autotasks(self.root)
    def test_missing_receipt_attention(self):
        self.bind()
        job=agents.load_autotasks(self.root)[0]
        now=datetime(2026,12,28,10,tzinfo=automation_cycle.MSK)
        self.assertEqual(agents.autotask_status(job,self.root,now.astimezone().replace(tzinfo=None))["status"],"attention")
