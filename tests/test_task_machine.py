"""Машина статусов, чек-лист, журнал и счётчики номеров (I-0021)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "tools" / "hub.py"
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)


class TaskMachineTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(CLI), *args],
                                env={**os.environ, "AI_HUB_ROOT": str(self.root)},
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def task_ref(self, task_id="T-0001"):
        return self.cli("task", "show", task_id, "--ref-only").strip()

    def make_task(self, title="Задача"):
        self.cli("task", "new", title, "--level", "L1", "--type", "summary",
                 "--goal", "Цель", "--rationale", "Основание", "--criteria", "Критерий")
        self.cli("task", "approve", "T-0001", "--ref", self.task_ref(), "--note", "согласовано")

    def test_transition_table_and_force(self):
        self.make_task()
        ref = self.task_ref()
        self.cli("task", "status", "T-0001", "COMPLETED", "--ref", ref, ok=False)
        self.cli("task", "complete", "T-0001", "--ref", ref, "--criteria-checked",
                 "--result", "готово", ok=False)
        self.cli("task", "complete", "T-0001", "--ref", ref, "--criteria-checked",
                 "--force", "--result", "готово")
        self.assertIn("status: COMPLETED", self.cli("task", "show", "T-0001"))
        self.cli("task", "status", "T-0001", "RUNNING", "--ref", ref, ok=False)

    def test_checklist_requires_force(self):
        self.make_task()
        ref = self.task_ref()
        self.cli("task", "status", "T-0001", "RUNNING", "--ref", ref)
        self.cli("task", "complete", "T-0001", "--ref", ref, "--criteria-checked",
                 "--result", "готово", ok=False)
        card = next((self.root / "tasks").glob("T-0001-*.md"))
        text = card.read_text(encoding="utf-8").replace("- [ ]", "- [x]")
        card.write_text(text, encoding="utf-8")
        self.cli("task", "complete", "T-0001", "--ref", self.task_ref(),
                 "--criteria-checked", "--result", "готово")
        self.assertIn("status: COMPLETED", card.read_text(encoding="utf-8"))

    def test_panel_cache_updates_immediately(self):
        """Смена статуса сразу пишет storage/tasks.json, не дожидаясь задания (T-0138)."""
        (self.root / "storage").mkdir()
        self.make_task()
        cache = self.root / "storage" / "tasks.json"
        self.assertTrue(cache.is_file(), "task new должен пересобрать кеш панели")
        self.cli("task", "status", "T-0001", "RUNNING", "--ref", self.task_ref())
        data = json.loads(cache.read_text(encoding="utf-8"))
        items = {item["id"]: item for item in data["open_tasks"]["items"]}
        self.assertEqual(items["T-0001"]["status"], "RUNNING")

    def test_journal_tail_skips_broken_lines(self):
        self.make_task()
        journal = self.root / "storage" / "journal.jsonl"
        journal.parent.mkdir(exist_ok=True)
        journal.write_text(
            '{"ts":"1","user":"u","action":"one","task":"T-0001","detail":"a"}\n'
            '{broken json\n'
            '{"ts":"2","user":"u","action":"two","task":"T-0001","detail":"b"}\n',
            encoding="utf-8")
        output = self.cli("journal", "list", "--tail", "3")
        self.assertIn("two", output)
        self.assertIn("one", output)

    def test_journal_rotates(self):
        (self.root / "storage").mkdir()
        big = self.root / "storage" / "journal.jsonl"
        big.write_text("x" * (5 * 1024 * 1024 + 10), encoding="utf-8")
        self.cli("doctor")
        self.assertTrue((self.root / "storage" / "journal.1.jsonl").exists())

    def test_task_list_json_and_limit(self):
        self.cli("task", "new", "Первая", "--level", "L0", "--type", "infra")
        self.cli("task", "new", "Вторая", "--level", "L0", "--type", "infra")
        data = json.loads(self.cli("task", "list", "--json", "--limit", "1"))
        self.assertEqual(len(data), 1)
        self.assertIn("title", data[0])

    def test_numbers_are_not_reused(self):
        self.cli("task", "new", "Первая", "--level", "L0", "--type", "infra")
        card = next((self.root / "tasks").glob("T-0001-*.md"))
        card.unlink()
        self.cli("task", "new", "Вторая", "--level", "L0", "--type", "infra")
        self.assertEqual(len(list((self.root / "tasks").glob("T-0002-*.md"))), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
