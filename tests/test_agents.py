"""Проверки реестра автодействий и статусов вкладки «Агенты» (tools/agents.py)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import agents  # noqa: E402


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class VersionCheckStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hub = Path(self.tmp.name)
        self.now = datetime(2026, 12, 11, 22, 0)
        self.job = {"id": "version-check", "state": "version-check", "max_age_hours": "18"}

    def tearDown(self):
        self.tmp.cleanup()

    def status(self, payload: dict | None = None) -> dict:
        if payload is not None:
            write_json(self.hub / "storage" / "version.json", payload)
        return agents.autotask_status(self.job, self.hub, self.now)

    def test_missing_state_is_unknown(self):
        result = self.status()
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["last_text"], "нет storage/version.json")

    def test_fresh_check_without_update_is_ok(self):
        result = self.status({"current": "0.1.2", "checked_at": "2026-12-11T21:30:00+03:00",
                              "update_available": False, "error": ""})
        self.assertEqual(result["status"], "ok")
        self.assertIn("обновлений нет", result["last_text"])

    def test_available_update_is_attention(self):
        result = self.status({"current": "0.1.2", "latest": "0.2.0",
                              "checked_at": "2026-12-11T21:30:00+03:00",
                              "update_available": True, "error": ""})
        self.assertEqual(result["status"], "attention")
        self.assertIn("0.2.0", result["last_text"])

    def test_failed_check_is_attention_with_detail(self):
        result = self.status({"current": "0.1.2", "checked_at": "2026-12-11T21:30:00+03:00",
                              "update_available": False,
                              "error": "не удалось проверить обновления"})
        self.assertEqual(result["status"], "attention")
        self.assertIn("не удалось", result["detail"])

    def test_old_check_is_stale(self):
        result = self.status({"current": "0.1.2", "checked_at": "2026-12-09T10:00:00+03:00",
                              "update_available": False, "error": ""})
        self.assertEqual(result["status"], "stale")


class LogMtimeStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hub = Path(self.tmp.name)
        self.now = datetime(2026, 12, 11, 22, 0)
        self.log = self.hub / "storage" / "worker.log"
        self.job = {"id": "worker", "state": "log-mtime", "log_path": "storage/worker.log",
                    "log_label": "очередь проверена", "stale_minutes": "5"}

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, minutes_ago: int) -> None:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.write_text("2026-12-11T21:59:00 status=EMPTY task=- error=-\n", encoding="utf-8")
        stamp = (self.now - timedelta(minutes=minutes_ago)).timestamp()
        os.utime(self.log, (stamp, stamp))

    def test_missing_log_is_unknown(self):
        result = agents.autotask_status(self.job, self.hub, self.now)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["last_text"], "нет журнала запуска")

    def test_fresh_log_uses_job_label(self):
        self.touch(1)
        result = agents.autotask_status(self.job, self.hub, self.now)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["last_text"], "очередь проверена")

    def test_old_log_is_stale(self):
        self.touch(10)
        result = agents.autotask_status(self.job, self.hub, self.now)
        self.assertEqual(result["status"], "stale")


class RegistryTests(unittest.TestCase):
    def test_rows_have_required_fields_and_one_schedule(self):
        jobs = agents.load_autotasks(HUB)
        self.assertTrue(jobs)
        ids = [job["id"] for job in jobs]
        self.assertEqual(len(ids), len(set(ids)), "id автодействий повторяются")
        for job in jobs:
            for key in ("id", "name", "agent", "what", "when_text", "state",
                        "source_kind", "source_note", "check"):
                self.assertTrue(str(job.get(key) or "").strip(), f"{job['id']}: пустое поле {key}")
            schedules = [key for key in ("every_minutes", "daily_at", "weekly", "monthly")
                         if job.get(key)]
            self.assertLessEqual(len(schedules), 1, f"{job['id']}: несколько расписаний")

    def test_scheduler_jobs_are_in_registry(self):
        """Задания, которые реально стоят в Планировщике, не выпадают из реестра."""
        ids = {job["id"] for job in agents.load_autotasks(HUB)}
        for expected in ("panel-balances", "panel-tasks", "backup", "release",
                         "version-check", "worker", "habblaud"):
            self.assertIn(expected, ids)


if __name__ == "__main__":
    unittest.main()
