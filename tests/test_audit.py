"""Тесты самоаудита хаба (tools/audit.py).

Запуск: py -3 -B tests/test_audit.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

import audit  # noqa: E402


class ScalarTest(unittest.TestCase):
    def test_quoted_value_is_unquoted(self):
        self.assertEqual(audit.parse_scalar('"AI-Hub full backup"'), "AI-Hub full backup")
        self.assertEqual(audit.parse_scalar(r'"D:\\ExampleArchive\\AIAssistant"'), r"D:\ExampleArchive\AIAssistant")

    def test_types(self):
        self.assertIs(audit.parse_scalar("true"), True)
        self.assertEqual(audit.parse_scalar("08:15"), "08:15")
        self.assertEqual(audit.parse_scalar(" 12 "), 12)

    def test_comment_inside_quotes_survives(self):
        self.assertEqual(audit.strip_comment('a: "b # c" # хвост').strip(), 'a: "b # c"')
        self.assertEqual(audit.strip_comment("a: b # c").strip(), "a: b")


class YamlTest(unittest.TestCase):
    def test_list_of_dicts(self):
        items = audit.parse_simple_yaml(
            "# шапка\n"
            "- id: one\n"
            "  name: \"Первый\"\n"
            "  every_minutes: 2\n"
            "- id: two\n"
            "  weekly: \"MO 09:00\"\n"
        )
        self.assertEqual([item["id"] for item in items], ["one", "two"])
        self.assertEqual(items[0]["every_minutes"], 2)
        self.assertEqual(items[1]["weekly"], "MO 09:00")


class TokensTest(unittest.TestCase):
    def test_backticks_and_links(self):
        tokens = list(audit.iter_tokens("см. `tools/hub.py` и [реестр](agents/office.json)"))
        self.assertIn(("tools/hub.py", False), tokens)
        self.assertIn(("agents/office.json", True), tokens)

    def test_urls_are_skipped(self):
        tokens = list(audit.iter_tokens("[сайт](https://example.com/x.md)"))
        self.assertEqual(tokens, [])


class RefsTest(unittest.TestCase):
    """Ссылки в документах: что считается ссылкой, а что упоминанием."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "hub"
        (self.root / "docs").mkdir(parents=True)
        (self.root / "tools").mkdir()
        (self.root / "tools" / "audit.py").write_text("", encoding="utf-8")
        (self.base / "start").mkdir()
        (self.base / "start" / "AGENTS.md").write_text("", encoding="utf-8")
        self.config = {"ref_files": ["docs/*.md"]}

    def check(self, line, name="page.md"):
        (self.root / "docs" / name).write_text(line + "\n", encoding="utf-8")
        report = audit.Report(root=str(self.root))
        audit.check_refs(self.root, report, self.config)
        return [finding for finding in report.findings if finding.subject == f"docs/{name}"]

    def test_bare_name_in_backticks_is_prose(self):
        self.assertEqual(self.check("у проекта свой `STATE.md` и `hub.py`"), [])

    def test_broken_link_is_reported(self):
        findings = self.check("ссылка [файл](tools/missing.py)")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "error")

    def test_broken_backticked_path_is_reported(self):
        findings = self.check("файл `tools/missing.py`")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "error")

    def test_sibling_project_resolves(self):
        self.assertEqual(self.check("см. [проект](start/AGENTS.md)"), [])

    def test_runtime_paths_are_not_repo_links(self):
        self.assertEqual(self.check("данные лежат в `storage/budget.json`"), [])

    def test_mask_is_not_a_path(self):
        self.assertEqual(self.check("запись `knowledge/facts/T-XXXX.md`"), [])

    def test_history_document_is_skipped(self):
        self.assertEqual(self.check("см. `agents/manager.md`", name="DECISIONS.md"), [])


class ResolveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "ok.ps1").write_text("", encoding="utf-8")

    def test_relative_resolves(self):
        self.assertTrue(audit.resolves(self.root, "scripts/ok.ps1"))
        self.assertTrue(audit.resolves(self.root, "scripts\\ok.ps1"))
        self.assertFalse(audit.resolves(self.root, "scripts/missing.ps1"))

    def test_masked_tokens_are_trusted(self):
        self.assertTrue(audit.resolves(self.root, "scripts/<имя>.ps1"))
        self.assertTrue(audit.resolves(self.root, "{дата}.md"))

    def test_foreign_absolute_is_not_checked(self):
        self.assertTrue(audit.resolves(self.root, "Z:/нет/такого.md"))
        self.assertTrue(audit.resolves(self.root, "//example-server/api/нет.md"))

    def test_local_absolute_is_checked(self):
        missing = "C:/AI-Hub-audit-definitely-missing/x.md"
        self.assertFalse(audit.resolves(self.root, missing))


class AgentsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "agents").mkdir()
        self.report = audit.Report(root=str(self.root))

    def write(self, payload):
        (self.root / "agents" / "office.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_missing_profile_is_error(self):
        self.write([{"id": "backup", "name": "Бэкапы", "profile": "backup.md",
                     "room": "control", "role": "копии"}])
        audit.check_agents(self.root, self.report)
        self.assertTrue(any(f.severity == "error" and "backup.md" in f.message
                            for f in self.report.findings))

    def test_registered_agent_is_clean(self):
        (self.root / "agents" / "backup.md").write_text("# Роль\n", encoding="utf-8")
        self.write([{"id": "backup", "name": "Бэкапы", "profile": "backup.md",
                     "room": "control", "role": "копии"}])
        audit.check_agents(self.root, self.report)
        self.assertEqual(self.report.findings, [])

    def test_orphan_profile_is_informed(self):
        self.write([])
        (self.root / "agents" / "extra.md").write_text("# Роль\n", encoding="utf-8")
        audit.check_agents(self.root, self.report)
        self.assertTrue(any(f.severity == "info" and "extra.md" in f.subject
                            for f in self.report.findings))


    def test_orchestrator_is_expected_non_office_profile(self):
        self.write([])
        (self.root / "agents" / "orchestrator.md").write_text("# Роль\n", encoding="utf-8")
        (self.root / "agents" / "new_profile.md").write_text("# Роль\n", encoding="utf-8")
        audit.check_agents(self.root, self.report)
        self.assertEqual([(f.severity, f.subject) for f in self.report.findings],
                         [("info", "agents/new_profile.md")])

    def test_registered_orchestrator_missing_profile_is_error(self):
        self.write([{"id": "orchestrator", "name": "Оркестратор",
                     "profile": "orchestrator.md", "room": "management", "role": "роль"}])
        audit.check_agents(self.root, self.report)
        self.assertTrue(any(f.severity == "error" and "orchestrator.md" in f.message
                            for f in self.report.findings))


class IdsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ("agents", "docs", "tasks", "plans"):
            (self.root / name).mkdir()
        (self.root / "tasks" / "T-0200-current.md").write_text("", encoding="utf-8")
        (self.root / "plans" / "P-0200-current.md").write_text("", encoding="utf-8")
        self.report = audit.Report(root=str(self.root))

    def write(self, name, text):
        (self.root / name).write_text(text + "\n", encoding="utf-8")

    def test_public_audit_has_no_instance_exclusions(self):
        self.assertEqual(audit.HISTORICAL_ID_REFERENCES, {})
        self.write("docs/other.md", "Synthetic reference T-9001")
        audit.check_ids(self.root, self.report)
        self.assertTrue(any(f.check == "ids" for f in self.report.findings))

    def test_exact_synthetic_exception_does_not_hide_new_reference(self):
        fixture = {("agents/conductor.md", "T-9001"): "Synthetic historical T-9001"}
        self.write("agents/conductor.md", "Synthetic historical T-9001\nNew reference T-9001 and T-9002")
        with patch.dict(audit.HISTORICAL_ID_REFERENCES, fixture):
            audit.check_ids(self.root, self.report)
        actual = [(f.subject, f.line, f.message.split()[2].rstrip(",")) for f in self.report.findings]
        self.assertCountEqual(actual, [("agents/conductor.md", 2, "T-9001"), ("agents/conductor.md", 2, "T-9002")])


class AutotasksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "config").mkdir()
        (self.root / "agents").mkdir()
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "ok.ps1").write_text("", encoding="utf-8")
        (self.root / "agents" / "office.json").write_text(
            json.dumps([{"id": "backup", "name": "Бэкапы", "profile": "backup.md",
                         "room": "control", "role": "копии"}]), encoding="utf-8")
        (self.root / "agents" / "backup.md").write_text("# Роль\n", encoding="utf-8")
        self.report = audit.Report(root=str(self.root))

    def write(self, body):
        (self.root / "config" / "autotasks.yaml").write_text(body, encoding="utf-8")

    def test_clean_registry(self):
        self.write(
            "- id: backup\n"
            "  agent: backup\n"
            "  source_kind: windows\n"
            "  source_script: \"scripts/ok.ps1\"\n"
            "  state: backup-status\n"
        )
        audit.check_autotasks(self.root, self.report)
        self.assertEqual(self.report.findings, [])

    def test_missing_script_is_error(self):
        self.write(
            "- id: backup\n"
            "  agent: backup\n"
            "  source_kind: windows\n"
            "  source_script: \"scripts/missing.ps1\"\n"
        )
        audit.check_autotasks(self.root, self.report)
        self.assertTrue(any(f.severity == "error" and "missing.ps1" in f.message
                            for f in self.report.findings))

    def test_dsh_without_schedule_id_is_warning(self):
        self.write(
            "- id: docs\n"
            "  agent: backup\n"
            "  source_kind: dsh\n"
            "  source_script: \"расписание DSH\"\n"
        )
        audit.check_autotasks(self.root, self.report)
        self.assertTrue(any(f.severity == "warn" and "не привязано" in f.message
                            for f in self.report.findings))
        self.assertFalse(any(f.severity == "error" for f in self.report.findings))

    def test_duplicate_schedule_id_is_error(self):
        self.write(
            "- id: one\n  source_kind: dsh\n  schedule_id: s1\n"
            "- id: two\n  source_kind: dsh\n  schedule_id: s1\n"
        )
        audit.check_autotasks(self.root, self.report)
        self.assertTrue(any("совпадает" in f.message for f in self.report.findings))

    def test_merged_autotasks_allow_only_exact_local_legacy_aliases(self):
        from unittest.mock import patch
        import agents
        self.write("synthetic")
        office=self.root/"agents/office.json"
        profile={"id":"technician","source":"role","legacy_roles":["model-watch","backup"],
                 "capabilities":["technician","model-watch","backup"]}
        office.write_text(json.dumps([profile]),encoding="utf-8")
        for scope, owner, allowed in (
            ("local","backup",True),("local","model-watch",True),
            ("common","backup",False),("common","model-watch",False),
            ("local","unknown",False),("local","Backup",False),
            ("common","technician",True),("local","technician",True),
            (None,"backup",False),
        ):
            with self.subTest(scope=scope,owner=owner):
                job={"id":"synthetic","agent":owner,"scope":scope,
                     "source_kind":"windows","state":"backup-status"}
                before=dict(job)
                report=audit.Report(root=str(self.root))
                with patch.object(agents,"load_autotasks",return_value=[job]):
                    audit.check_autotasks(self.root,report)
                self.assertEqual(not report.findings,allowed)
                self.assertEqual(job,before)
        # Old or malformed declarations must not grant retired aliases.
        for bad in (
            {"id":"technician","source":"role"},
            {**profile,"legacy_roles":["model-watch","ghost"]},
        ):
            office.write_text(json.dumps([bad]),encoding="utf-8")
            report=audit.Report(root=str(self.root))
            with patch.object(agents,"load_autotasks",return_value=[
                {"id":"synthetic","agent":"backup","scope":"local",
                 "source_kind":"windows","state":"backup-status"}]):
                audit.check_autotasks(self.root,report)
            self.assertTrue(any(f.severity=="error" for f in report.findings))

    def test_unknown_agent_is_error(self):
        self.write(
            "- id: one\n  agent: ghost\n  source_kind: dsh\n  schedule_id: s1\n"
        )
        audit.check_autotasks(self.root, self.report)
        self.assertTrue(any("ghost" in f.message for f in self.report.findings))


class LocalPreferenceAuditTest(unittest.TestCase):
    def test_only_exact_private_ledger_is_not_indexed(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            facts=root/"knowledge/facts";facts.mkdir(parents=True)
            (root/"knowledge/INDEX.md").write_text("# index",encoding="utf-8")
            (facts/"owner-format.md").write_text("synthetic private",encoding="utf-8")
            (facts/"other.md").write_text("synthetic ordinary",encoding="utf-8")
            report=audit.Report(root=str(root));audit.check_knowledge(root,report,{})
            self.assertFalse(any("owner-format.md" in f.subject for f in report.findings))
            self.assertTrue(any("other.md" in f.subject for f in report.findings))

class HygieneTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.report = audit.Report(root=str(self.root))

    def test_finds_and_skips(self):
        (self.root / "tool.py.prev").write_text("x", encoding="utf-8")
        (self.root / "storage").mkdir()
        (self.root / "storage" / "keep.json.bak").write_text("x", encoding="utf-8")
        (self.root / "tmp").mkdir()
        (self.root / "tmp" / "work.tmp").write_text("x", encoding="utf-8")
        stale = audit.check_hygiene(self.root, self.report)
        self.assertEqual([p.name for p in stale], ["tool.py.prev"])

    def test_fix_safe_deletes_only_stale(self):
        stale_file = self.root / "old.bak"
        stale_file.write_text("x", encoding="utf-8")
        keep = self.root / "tool.py"
        keep.write_text("x", encoding="utf-8")
        stale = audit.check_hygiene(self.root, self.report)
        audit.fix_safe(self.root, self.report, stale)
        self.assertFalse(stale_file.exists())
        self.assertTrue(keep.exists())
        self.assertEqual(self.report.fixed, ["old.bak"])


class MarkdownTest(unittest.TestCase):
    def test_counts_and_rows(self):
        report = audit.Report(root="hub")
        report.checks.append("refs")
        report.add(audit.Finding("refs", "error", "docs/a.md", "нет файла `x`", line=7))
        text = audit.to_markdown(report)
        self.assertIn("ошибок 1", text)
        self.assertIn("docs/a.md:7", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
