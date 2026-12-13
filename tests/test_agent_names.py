"""Canonical role names, profile labels and documentation are kept in sync."""
import json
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
