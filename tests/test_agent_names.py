"""Canonical role names, profile labels and documentation are kept in sync."""
import json
import importlib.util
import tempfile
import shutil
from unittest.mock import patch
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import agents  # noqa: E402


class AgentNamingTests(unittest.TestCase):
    def test_all_active_names_match_profiles_and_workflow(self):
        office = json.loads((ROOT / "agents/office.json").read_text(encoding="utf8"))
        names = {row["name"] for row in office}
        self.assertEqual(len(office), len(names))
        self.assertEqual(len(office), len({row["id"] for row in office}))
        docs = (ROOT / "docs/WORKFLOW.md").read_text(encoding="utf8")
        roles = dict(re.findall(r"^\| \*\*(.+?)\*\* \| .*?\| `(agents/[a-z-]+[.]md)` \|$", docs, re.MULTILINE))
        self.assertEqual(roles, {row["name"]: f"agents/{row['profile']}" for row in office})
        for row in agents.load_agents(ROOT):
            self.assertEqual(row["title"], row["name"], row["id"])

    def test_skill_role_refs_use_live_registry_ids(self):
        valid = {item["id"] for item in agents.load_agents(ROOT)}
        for entry in agents.load_skill_docs(ROOT):
            self.assertFalse(set(entry["agents"]) - valid, entry["name"])

class SyncAgentProfilesTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location("sync_agents",ROOT/"scripts/sync-agents.py")
        self.sync=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.sync)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.hub=Path(tmp.name)
        shutil.copytree(ROOT/"agents",self.hub/"agents")
        self._patch=patch.object(self.sync,"HUB",self.hub)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_orchestrator_is_exact_nonoffice_exception(self):
        rows=self.sync.load_registry()
        self.assertEqual(len(rows),6)
        self.assertFalse({"backup","model-watch"} & {row["id"] for row in rows})
        self.assertNotIn("orchestrator",{row["id"] for row in rows})
        self.assertEqual(self.sync.NON_OFFICE_PROFILES,{"orchestrator.md"})
        path=self.hub/"agents/unknown.md"
        path.write_text("synthetic",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"unknown.md"):
            self.sync.load_registry()
        path.unlink()
        registry=self.hub/"agents/office.json"
        rows[0]["profile"]="orchestrator.md"
        registry.write_text(json.dumps(rows),encoding="utf-8")
        with self.assertRaises(ValueError):
            self.sync.load_registry()

    def test_publish_only_registered_and_preserve_unmanaged(self):
        rows=self.sync.load_registry()
        for c,ext in self.sync.CLIENTS.items():
            d=self.hub/("."+c)/"agents"
            d.mkdir(parents=True)
            (d/("orchestrator"+ext)).write_text(self.sync.MARKER,encoding="utf-8")
            (d/("model-watch"+ext)).write_text(self.sync.MARKER,encoding="utf-8")
            (d/("user-local"+ext)).write_text("synthetic unmanaged",encoding="utf-8")
        self.assertFalse(self.sync.publish(rows,self.hub,self.sync.CLIENTS,False))
        self.assertTrue(self.sync.publish(rows,self.hub,self.sync.CLIENTS,True))
        self.assertTrue(self.sync.publish(rows,self.hub,self.sync.CLIENTS,False))
        for c,ext in self.sync.CLIENTS.items():
            d=self.hub/("."+c)/"agents"
            self.assertEqual({p.stem for p in d.glob("*"+ext)},
                {r["id"] for r in rows if r["activation"]!="scheduled"}|{"user-local"})
            self.assertEqual((d/("user-local"+ext)).read_text(encoding="utf-8"),
                             "synthetic unmanaged")
