"""Regression checks for doc links and the shipped Harness rules catalog."""
import importlib.util
import shutil
import subprocess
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

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional")
    def test_rules_sources_exist_and_match_book(self):
        r = subprocess.run(["node", "plugins/balances-panel/docs/rules-check.mjs"], cwd=ROOT,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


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
