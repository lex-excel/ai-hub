"""Regression checks for doc links and documentation auditing."""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location("doc_links", ROOT / "scripts/check-doc-links.py")
doc_links = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doc_links)


class DocumentationChecks(unittest.TestCase):
    def test_relative_links_exclude_web_targets_and_fenced_examples(self):
        md = "[instructions](one.md#part)\n![figure](fig.png)\n[x](https://example.org)\n~~~ts\n[example](ignore.md)\n~~~\n[ref]: <other%20page.md>\n"
        self.assertEqual(list(doc_links.destinations(md)), [(1, "one.md"), (2, "fig.png"), (7, "other page.md")])

    def test_source_without_related_docs_requests_review(self):
        spec = importlib.util.spec_from_file_location("doc_audit", ROOT / "scripts/doc-audit.py")
        audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(audit)
        changed = {"tools/dispatch.py", "docs/INSTALL.md"}
        self.assertIn("tools/dispatch.py", list(audit.drift(changed))[0])
        self.assertFalse(list(audit.drift(changed | {"docs/WORKFLOW.md"})))
        self.assertTrue(list(audit.drift({"integrations/habblaud/app/client/src/example.ts"})))
        self.assertFalse(list(audit.drift({"tools/dispatch.py.example"})))

    def test_panel_surfaces_findings_and_stale_result(self):
        import json
        import tempfile
        from datetime import datetime, timedelta
        import agents

        now = datetime(2026, 1, 4, 12)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "storage").mkdir()
            job = {"state": "doc-audit", "daily_at": "11:00"}
            self.assertEqual(agents.autotask_status(job, root, now)["status"], "unknown")
            for hours, findings, expected in [
                (1, ["Test discrepancy"], "attention"),
                (1, [], "ok"),
                (41, [], "stale"),
            ]:
                (root / "storage/doc-audit.json").write_text(json.dumps({
                    "checked_at": (now - timedelta(hours=hours)).isoformat(), "findings": findings,
                }), encoding="utf-8")
                status = agents.autotask_status(job, root, now)
                self.assertEqual(status["status"], expected)
                if findings:
                    self.assertIn(findings[0], status["detail"])


class AuditRoutingTests(unittest.TestCase):
    def test_confirmed_failure_creates_one_task_and_notes_repeat(self):
        import importlib.util
        import tempfile
        from types import SimpleNamespace

        specification = importlib.util.spec_from_file_location("doc_audit_routing", ROOT / "scripts/doc-audit.py")
        audit = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(audit)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cards = root / "tasks"
            cards.mkdir()
            card = cards / "T-0001-fixture.md"
            invoked = []

            def fake(*args):
                verb = args[4]
                invoked.append(verb)
                if verb == "new":
                    reason = args[args.index("--rationale") + 1]
                    card.write_text("---\nid: T-0001\nstatus: PLANNING\n---\n" + reason, encoding="utf-8")
                    return SimpleNamespace(returncode=0, stdout="Создана задача T-0001: fixture")
                if verb == "show":
                    return SimpleNamespace(returncode=0, stdout="T-0001:fixture")
                if verb == "note":
                    with card.open("a", encoding="utf-8") as f:
                        f.write("\n" + args[6])
                    return SimpleNamespace(returncode=0, stdout="")
                raise AssertionError(args)

            day1, day2 = "2026-12-16T11:00:00", "2026-12-17T11:00:00"
            self.assertEqual(audit.audit_tasks(root, {"Markdown": None, "Навыки": 0}, day1, "python", fake), [])
            one = audit.audit_tasks(root, {"Markdown": 1}, day1, "python", fake)
            two = audit.audit_tasks(root, {"Markdown": 1}, day1, "python", fake)
            three = audit.audit_tasks(root, {"Markdown": 1}, day2, "python", fake)
            four = audit.audit_tasks(root, {"Markdown": 1}, day2, "python", fake)
            self.assertEqual([one[0]["status"], two[0]["status"]], ["created", "existing"])
            self.assertEqual([three[0]["task"], four[0]["task"]], ["T-0001", "T-0001"])
            self.assertEqual(invoked, ["new", "show", "note"])
