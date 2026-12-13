"""Проверка приёмки по доказательствам через CLI, без вызова моделей."""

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

    def make_task(self, task_type="code-change", level="L1", weight=None, acceptance=None):
        self.cli("new", "Проверка закрытия", "--level", level, "--type", task_type,
                 *(["--weight", weight] if weight else []),
                 *(["--acceptance", acceptance] if acceptance else []),
                 "--goal", "Цель", "--rationale", "Основание", "--criteria", "Критерий")
        self.cli("approve", "T-0001", "--ref", self.task_ref(), "--note", "согласовано")
        self.cli("status", "T-0001", "RUNNING", "--ref", self.task_ref())
        self.card = next((self.root / "tasks").glob("T-0001-*.md"))
        text = self.card.read_text(encoding="utf-8").replace("- [ ]", "- [x]")
        self.card.write_text(text, encoding="utf-8")
        self.scope = hubio.parse_frontmatter(text)[0]["approved_scope"]
        self.assertTrue(self.scope)

    def artifact(self, name, contents):
        folder = self.root / "artifacts" / "T-0001"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_text(contents, encoding="utf-8")
        return path

    def verify(self, *extra, ok=True):
        return self.cli("verify", "T-0001", "--ref", self.task_ref(),
                        "--checked", "Проверены хеш и результат", "--artifact", "checks.log", *extra, ok=ok)

    def complete(self, *extra, ok=True):
        return self.cli("complete", "T-0001", "--ref", self.task_ref(), "--criteria-checked",
                        "--result", "готово", "--no-commit", *extra, ok=ok)

    def assert_blocked(self, reason, *extra):
        self.assertIn(reason, self.complete(*extra, ok=False).stderr)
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

    def test_default_infra_closes_on_local_evidence_without_model(self):
        self.make_task("infra", "L1", weight="light")
        self.assert_blocked("Нет протокола")
        self.artifact("checks.log", "Archive CRC and SHA verified")
        self.verify()
        self.complete()
        card = self.card.read_text(encoding="utf-8")
        self.assertIn("status: COMPLETED", card)
        self.assertIn("acceptance.json SHA-256", card)

    def test_light_code_change_closes_without_proof_or_model(self):
        self.make_task(weight="light")
        self.complete()
        self.assertIn("status: COMPLETED", self.card.read_text(encoding="utf-8"))

    def test_codex_run_is_not_evidence_even_with_force(self):
        self.make_task("infra")
        self.artifact("run.json", json.dumps({"ok": True, "worker": "codex", "route": "standard",
                                             "task": "T-0001", "scope": self.scope}))
        self.assert_blocked("Нет протокола", "--force")
        self.artifact("checks.log", "Archive integrity passed")
        self.assertIn("отдельный файл отчёта", self.verify("--artifact", "run.json", ok=False).stderr)

    def test_changed_or_outside_artifact_is_rejected(self):
        self.make_task("infra", "L3")
        checks = self.artifact("checks.log", "original")
        self.verify()
        checks.write_text("changed", encoding="utf-8")
        self.assert_blocked("контрольная сумма")
        (self.root / "artifacts" / "other.log").write_text("foreign", encoding="utf-8")
        self.assertIn("относительным внутри", self.verify("--artifact", "../other.log", ok=False).stderr)

    def test_foreign_and_stale_scope_and_malformed_protocol_are_rejected(self):
        self.make_task("infra")
        proof = self.artifact("acceptance.json", "[]")
        self.assert_blocked("другой задаче")
        self.artifact("checks.log", "valid")
        self.verify()
        saved = json.loads(proof.read_text(encoding="utf-8"))
        for name, fields in (("foreign", {"task": "T-0002"}), ("stale", {"scope": "other"}),
                             ("mode", {"mode": "checklist"})):
            with self.subTest(name=name):
                proof.write_text(json.dumps({**saved, **fields}), encoding="utf-8")
                self.assert_blocked("другой задаче")
        proof.write_text(json.dumps({**saved, "artifacts": [None]}), encoding="utf-8")
        self.assert_blocked("контрольная сумма")
        self.verify()
        self.complete()

    def test_risky_infra_needs_separate_review(self):
        self.make_task("infra", "L2", weight="light", acceptance="independent")
        self.artifact("checks.log", "tests")
        self.artifact("review.md", "tests")
        self.assertIn("требует исполнителя", self.verify(ok=False).stderr)
        opts = ("--executor", "developer", "--review-artifact", "review.md")
        self.assertIn("не может быть независимым",
                      self.verify(*opts, "--reviewer", "Developer", ok=False).stderr)
        self.assertIn("отличаться", self.verify(*opts, "--reviewer", "auditor", ok=False).stderr)
        self.artifact("review.md", "Auditor reproduced checks against accepted scope.")
        self.verify(*opts, "--reviewer", "auditor")
        self.complete()
        self.assertIn("независимое ревью: auditor", self.card.read_text(encoding="utf-8"))

    def test_heavy_code_and_legacy_unweighted_code_require_review(self):
        self.make_task()
        self.assert_blocked("Нет протокола")
        self.artifact("checks.log", "tests")
        self.assertIn("Независимая приёмка", self.verify(ok=False).stderr)

    def test_cannot_downgrade_required_mode_at_creation(self):
        result = self.cli("new", "test", "--level", "L1", "--type", "code-change", "--weight", "heavy",
                          "--acceptance", "evidence", ok=False)
        self.assertIn("минимум independent", result.stderr)

    def test_acceptance_mode_is_in_approved_scope(self):
        self.make_task("infra", acceptance="independent")
        previous = self.task_ref()
        self.card.write_text(self.card.read_text(encoding="utf-8").replace(
            "acceptance: independent", "acceptance: evidence"), encoding="utf-8")
        self.assertNotEqual(previous, self.task_ref())
        self.assert_blocked("требует согласования")

    def test_summary_completes_without_codex_run(self):
        self.make_task("summary")
        self.complete()
        self.assertIn("status: COMPLETED", self.card.read_text(encoding="utf-8"))
