"""Проверка прогона Codex при закрытии задачи через CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
CLI = TOOLS / "hub.py"
sys.path.insert(0, str(TOOLS))
import hubio  # noqa: E402
import hubtest  # noqa: E402,F401 — изоляция временных каталогов (I-0035)


class DelegationGateTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def cli(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, str(CLI), "task", *args],
            env={**os.environ, "AI_HUB_ROOT": str(self.root), "PYTHONIOENCODING": "utf-8"},
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def task_ref(self):
        return self.cli("show", "T-0001", "--ref-only").stdout.strip()

    def make_task(self, task_type="code-change", level="L1", weight=None):
        self.cli("new", "Проверка закрытия", "--level", level, "--type", task_type,
                 *(["--weight", weight] if weight else []),
                 "--goal", "Цель", "--rationale", "Основание", "--criteria", "Критерий")
        self.cli("approve", "T-0001", "--ref", self.task_ref(), "--note", "согласовано")
        self.cli("status", "T-0001", "RUNNING", "--ref", self.task_ref())
        self.card = next((self.root / "tasks").glob("T-0001-*.md"))
        text = self.card.read_text(encoding="utf-8").replace("- [ ]", "- [x]")
        self.card.write_text(text, encoding="utf-8")
        self.scope = hubio.parse_frontmatter(text)[0]["approved_scope"]
        self.assertTrue(self.scope)

    def write_run(self, name="run", **fields):
        run = {"ok": True, "worker": "codex", "route": "standard",
               "task": "T-0001", "scope": self.scope}
        run.update(fields)
        directory = self.root / "artifacts" / "T-0001" / name
        directory.mkdir(parents=True)
        (directory / "run.json").write_text(json.dumps(run), encoding="utf-8")

    def complete(self, *extra, ok=True):
        return self.cli("complete", "T-0001", "--ref", self.task_ref(), "--criteria-checked",
                        "--result", "готово", "--no-commit", *extra, ok=ok)

    def assert_blocked(self, task_type="code-change"):
        error = self.complete(ok=False).stderr
        self.assertIn("нужен успешный прогон Codex", error)
        self.assertIn(f"delegate.py run T-0001 --route standard --type {task_type} --execute", error)
        self.assertIn("status: RUNNING", self.card.read_text(encoding="utf-8"))

    def test_changed_evidence_blocks_completion(self):
        import hashlib
        self.make_task(task_type="plan")
        folder = self.root / "artifacts" / "T-0001"
        folder.mkdir(parents=True, exist_ok=True)
        proof = folder / f"step-{self.scope}-main.json"
        output = self.root / "report.md"
        output.write_bytes(b"1")
        self.cli("note", "T-0001", f"[steps:{self.scope}:main:verify]", "--ref", self.task_ref())
        self.assertIn("Приёмка этапов", self.complete(ok=False).stderr)
        evidence = {"path": "report.md", "sha256": hashlib.sha256(b"2").hexdigest()}
        proof.write_text(json.dumps({"proof": {"1": evidence}}), encoding="utf-8")
        self.assertIn("Приёмка этапов", self.complete(ok=False).stderr)
        output.write_bytes(b"2")
        self.complete()

    def test_requires_codex_run(self):
        self.make_task()
        self.assert_blocked()

    def test_heavy_code_change_still_requires_run(self):
        self.make_task(weight="heavy")
        self.assert_blocked()

    def test_light_code_change_closes_without_run(self):
        self.make_task(weight="light")
        self.complete()
        self.assertIn("status: COMPLETED", self.card.read_text(encoding="utf-8"))

    def test_infra_light_still_requires_run(self):
        self.make_task("infra", "L1", weight="light")
        self.assert_blocked("infra")

    def test_accepts_current_codex_run(self):
        self.make_task()
        self.write_run()
        self.complete()
        self.assertIn("status: COMPLETED", self.card.read_text(encoding="utf-8"))

    def test_rejects_stale_scope(self):
        self.make_task()
        self.write_run(scope="устаревшая постановка")
        self.assert_blocked()

    def test_rejects_unsuccessful_foreign_and_malformed_runs(self):
        self.make_task("infra", "L0")
        for name, fields in (
            ("failed", {"ok": False}), ("nonboolean", {"ok": 1}),
            ("foreign", {"task": "T-0002"}), ("worker", {"worker": "opencode"}),
            ("route", {"route": "fast"}),
        ):
            self.write_run(name, **fields)
        for name, payload in (("broken", "{"), ("array", "[]")):
            directory = self.root / "artifacts" / "T-0001" / name
            directory.mkdir()
            (directory / "run.json").write_text(payload, encoding="utf-8")
        self.assert_blocked("infra")
        self.write_run("nested/valid")
        self.complete()

    def test_force_records_missing_run_in_history(self):
        self.make_task()
        self.complete("--force")
        text = self.card.read_text(encoding="utf-8")
        self.assertIn("status: COMPLETED", text)
        self.assertIn("закрыто без прогона Codex (--force)", text.split("## История", 1)[1])

    def test_summary_completes_without_codex_run(self):
        self.make_task("summary")
        self.complete()
        self.assertIn("status: COMPLETED", self.card.read_text(encoding="utf-8"))
