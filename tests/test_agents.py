"""Проверки реестра автодействий и статусов вкладки «Агенты» (tools/agents.py)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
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


class GithubCandidateStatusTests(unittest.TestCase):
    def test_candidate_requires_acceptance_and_legacy_not_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = Path(tmp)
            now = datetime(2026, 12, 11, 22, 0)
            job = {"id":"github-snapshot", "state":"github-snapshot", "max_age_hours":192}
            data = {"schema":2, "created":"2026-12-11T21:30:00+03:00", "candidate_ready":True,
                    "ready":False, "pushed":False, "scan":{"critical":0,"problems":0},
                    "deleted":0, "renamed":0, "candidate_sha256":"a"*64, "published_commit":"b"*40}
            path = hub / "storage/github-release.json"
            write_json(path,data)
            result = agents.autotask_status(job,hub,now)
            self.assertEqual(result["status"], "ok")
            self.assertIn("требуется приёмка", result["last_text"])
            for bad in ({"schema":1,"ready":True},{"scan":{"critical":1,"problems":0}}, {"deleted":1}):
                write_json(path,{**data,**bad})
                self.assertEqual(agents.autotask_status(job,hub,now)["status"], "attention")


class DlpProjectionTests(unittest.TestCase):
    def test_configuration_only_no_terms_or_runtime_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = Path(tmp)
            dictionary = hub / "dictionary.txt"
            with patch.dict(os.environ, {"DLP_DICTIONARY": str(dictionary)}):
                expected = {"dictionary":"unavailable", "runtime_verified":False, "direct_cli_covered":False}
                self.assertEqual(agents.dlp_projection(hub), expected)
                dictionary.write_text("# DLP-PAUSED\n", encoding="utf-8")
                self.assertEqual(agents.dlp_projection(hub), {**expected,"dictionary":"paused"})
                dictionary.write_text("SYNTHETIC-TERM-ONLY\n", encoding="utf-8")
                result = agents.dlp_projection(hub)
                self.assertEqual(result, {**expected,"dictionary":"configured"})
                self.assertNotIn("SYNTHETIC-TERM-ONLY", str(result))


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

    def test_canonical_sysadmin_jobs_and_history(self):
        rows=agents.load_agents(HUB)
        self.assertEqual(len(rows),6)
        merged=next(row for row in rows if row['id']=='technician')
        self.assertEqual(merged['capabilities'],['technician','model-watch','backup'])
        jobs={j['id']:j for j in agents.load_autotasks(HUB)}
        for job in ('backup','model-watch','panel-balances','version-check','habblaud'):
            self.assertEqual(jobs[job]['agent'],'technician')
        now=datetime(2026,12,30,12)
        data=[{'ts':'2026-12-30 11:00','action':'backup.run'},{'ts':'2026-12-30 11:01','action':'watch.check'}]
        rows=agents.build_history(data,[],now,merged=True)
        self.assertEqual(set(rows),{'technician'})
        self.assertEqual({r['source_role'] for r in rows['technician']},{'backup','model-watch'})

    def test_machine_local_retired_sources_project_to_single_sysadmin(self):
        common=agents.load_autotasks(HUB)
        sample=next(j for j in common if j["id"]=="panel-balances")
        extra=[dict(sample,id="synthetic-backup-local",agent="backup",scope="local"),
               dict(sample,id="synthetic-model-local",agent="model-watch",scope="local")]
        with patch.object(agents, "load_autotasks", return_value=common+extra):
            report=agents.build(HUB,datetime(2026,12,30,12))
        projected={j["id"]:j for j in report["autotasks"]}
        owner=next(a for a in report["agents"] if a["id"]=="technician")
        for job in extra:
            row=projected[job["id"]]
            self.assertEqual(row["agent"],"technician")
            self.assertEqual(row["source_role"],job["agent"])
            self.assertEqual(row["agent_name"],owner["name"])
            self.assertIn(job["id"],owner["auto"])
            self.assertNotEqual(job["agent"],"technician")

    def test_scheduler_jobs_are_in_registry(self):
        """Задания, которые реально стоят в Планировщике, не выпадают из реестра."""
        ids = {job["id"] for job in agents.load_autotasks(HUB)}
        for expected in ("panel-balances", "panel-tasks", "backup", "release",
                         "version-check", "worker", "habblaud"):
            self.assertIn(expected, ids)


class WindowsInventoryDisplayTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.hub = self.root / "AI-Hub"
        self.now = datetime(2026, 12, 16, 16, 40)
        self.src = self.hub / "storage/windows-inventory.json"
        self.job = dict(id="local-test", name="Test local", scope="local",
                        source_kind="windows", use_windows_inventory="true", state="manual-check")
        self.row = dict(name="Test local", path=chr(92), state="Ready",
                        lastRun="12/16/2026 16:30:00", nextRun="12/16/2026 16:45:00", lastResult=0)
        patcher = patch.dict(os.environ, {"COMPUTERNAME": "WORKSTATION"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def put(self, age=10, host="workstation", **row_updates):
        row = dict(self.row, **row_updates)
        write_json(self.src, {"hosts": {host: {"ok": True,
            "checkedAt": (self.now - timedelta(minutes=age)).isoformat(), "tasks": [row]}}})

    def get(self, **job_updates):
        return agents.autotask_status(dict(self.job, **job_updates), self.hub, self.now)

    def test_public_inventory_is_explicit_bounded_artifact(self):
        sibling = self.root / "another-project" / "inventory.json"
        write_json(sibling, {"hosts": {"workstation": {"ok": True, "checkedAt": self.now.isoformat(), "tasks": [self.row]}}})
        self.assertEqual(self.get()["status"], "unknown")
        self.src.parent.mkdir(parents=True, exist_ok=True)
        self.src.write_text("malformed", encoding="utf-8")
        self.assertEqual(self.get()["status"], "unknown")

    def test_matches_local_success(self):
        self.put()
        result = self.get()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["last_run"], "2026-12-16T16:30:00")
        self.assertEqual(result["next_run"], "2026-12-16T16:45:00")

    def test_error_and_disabled_are_distinct(self):
        self.put(lastResult=1)
        self.assertEqual(self.get()["status"], "attention")
        self.put(state="Disabled")
        self.assertEqual(self.get()["status"], "disabled")
        self.assertEqual(self.get()["next_run"], "")

    def test_stale_other_host_and_missing_task_do_not_claim_success(self):
        for params in [{"age": 51}, {"host": "other"}, {"name": "Other task"}]:
            with self.subTest(params=params):
                self.put(**params)
                self.assertEqual(self.get()["status"], "unknown")

    def test_running_and_inventory_itself(self):
        self.put(state="Running", lastResult=267009)
        self.assertEqual(self.get()["status"], "unknown")
        self.assertEqual(self.get(id="local-inventory-check")["status"], "unknown")
        self.put()
        self.assertEqual(self.get(scope="common")["status"], "unknown")


class AutomationEvidenceTests(unittest.TestCase):
    def test_future_and_overdue_do_not_share_status(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            now = datetime(2026, 12, 16, 17)
            future = agents.autotask_status({"id": "audit", "state": "audit-log", "since": "2027-01-07 10:00"}, root, now)
            overdue = agents.autotask_status({"id": "model-watch", "state": "model-watch", "since": "2026-12-14 09:00"}, root, now)
            self.assertEqual(future["status"], "planned")
            self.assertEqual(overdue["status"], "attention")

    def test_actual_log_line_not_file_time(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            log = root / "evidence.md"
            now = agents.parse_dt("2026-12-16T17:00:00+03:00")
            job = {"state": "run-log", "log_path": "evidence.md", "max_age_hours": "30"}
            log.write_text("| 2026-12-16 10:10 | обработан 1 объект | факты |\n", encoding="utf-8")
            self.assertEqual(agents.autotask_status(job, root, now)["status"], "ok")
            log.write_text("| 2026-12-16 10:10 | сбой загрузки | диагностика |\n", encoding="utf-8")
            self.assertEqual(agents.autotask_status(job, root, now)["status"], "attention")
            log.write_text("| 2026-12-10 10:10 | обработан 1 объект | старый итог |\n", encoding="utf-8")
            self.assertEqual(agents.autotask_status(job, root, now)["status"], "stale")




class RecheckProjectionTests(unittest.TestCase):
    def test_recovered_partial_cycle_has_distinct_label(self):
        import automation_cycle as cycle
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            now = datetime(2026, 12, 30, 10, 0, tzinfo=cycle.MSK)
            period = cycle.due("docs", now)
            cycle.claim(root, "docs", period, "dot", now)
            cycle.finish(root, "docs", period, "partial", "missing context", now)
            job = {"id": "docs", "cycle_runner": "true", "state": "audit-log"}
            first = agents.autotask_status(job, root, now.replace(tzinfo=None))
            self.assertEqual(first["status"], "attention")
            cycle.record_recheck(root, "docs", period, "dot", "actual verified result", now)
            recovered = agents.autotask_status(job, root, now.replace(tzinfo=None))
            self.assertEqual(recovered["status"], "ok")
            self.assertEqual(recovered["last_text"], "повторная проверка подтверждена")
            self.assertEqual(recovered["detail"], "actual verified result")


if __name__ == "__main__":
    unittest.main()
