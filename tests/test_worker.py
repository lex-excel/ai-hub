"""Очередь Codex на временном хабе без запуска внешнего исполнителя."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import hubtest  # noqa: E402,F401
import worker  # noqa: E402


class WorkerTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.tasks = self.root / "tasks"
        self.storage = self.root / "storage"
        self.tasks.mkdir()
        self.queue = self.storage / "queue.json"
        self.lock = self.storage / "worker.lock"
        self.log = self.storage / "worker.log"
        stack.enter_context(patch.dict(os.environ, {"AI_HUB_ROOT": str(self.root)}))
        stack.enter_context(patch.multiple(worker.hub, HUB=self.root, TASKS_DIR=self.tasks,
                                           STORAGE_DIR=self.storage))
        self.brief = {
            "launch": {"version": 1, "allow": True, "route": "standard",
                       "model": "gpt-6.2-sol", "effort": "medium"},
        }
        self.brief_exit = 0
        self.delegate_results = [{"ok": True, "executed": True, "exit": 0,
                                  "run_dir": "artifacts/Codex run"}]
        self.commands = []
        self.cli = stack.enter_context(patch.object(worker.subprocess, "run", side_effect=self.run_cli))

    def card(self, number, *, approved=True, created="2026-12-07T12:00:00Z", **overrides):
        task_id = f"T-{number:04d}"
        meta = {"id": task_id, "title": "Тестовая задача", "status": "QUEUED",
                "assignee": "codex", "type": "code-change", "level": "L1", "created": created}
        meta.update(overrides)
        body = "## Цель\n\nПроверить запуск.\n"
        meta["approved_scope"] = worker.hub.scope_digest(meta, body) if approved else ""
        path = self.tasks / f"{task_id}-test.md"
        worker.hubio.write_card(path, meta, body)
        return path

    def run_cli(self, command, **kwargs):
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(kwargs["cwd"], self.root)
        self.assertEqual(kwargs["env"]["AI_HUB_ROOT"], str(self.root))
        script, *args = command[1:]
        script = Path(script).name
        self.commands.append((script, args))
        if script == "dispatch.py":
            return subprocess.CompletedProcess(command, self.brief_exit, json.dumps(self.brief), "")
        if script == "hub.py":
            self.assertEqual(args[:2], ["task", "status"])
            task_id, status, ref_flag, reference, note_flag, _, expect_flag, expected, attempt_flag, attempt = args[2:]
            self.assertEqual((ref_flag, note_flag, expect_flag, attempt_flag),
                             ("--ref", "--note", "--expect-status", "--worker-attempt"))
            path = self.tasks / f"{task_id}-test.md"
            meta, body = worker.hubio.read_card(path)
            self.assertEqual(reference, worker.hub.task_ref(meta, body))
            self.assertEqual(meta["status"], expected)
            self.assertIn(status, worker.hub.TRANSITIONS[meta["status"]])
            if status == "RUNNING":
                meta["worker_attempt"] = attempt
            else:
                self.assertEqual(meta.pop("worker_attempt"), attempt)
            meta["status"] = status
            worker.hubio.write_card(path, meta, body)
            return subprocess.CompletedProcess(command, 0, "", "")
        self.assertEqual(script, "delegate.py")
        result = self.delegate_results.pop(0)
        if isinstance(result, Exception):
            raise result
        prefix = "Заметка добавлена.\n"
        return subprocess.CompletedProcess(command, 0 if result["ok"] else 3,
                                           prefix + json.dumps(result), "")

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            code = worker.main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def saved(self):
        return worker.hubio.read_json(self.queue)

    def test_selects_oldest_eligible_and_runs_only_one(self):
        self.card(1, status="REVIEW")
        self.card(2, assignee="claude")
        self.card(3, type="plan")
        self.card(4, level="L2")
        self.card(5, approved=False)
        changed = self.card(6)
        meta, body = worker.hubio.read_card(changed)
        worker.hubio.write_card(changed, meta, body + "Другая постановка.\n")
        self.card(7, created="2026-12-07T12:00:00Z")
        self.card(8, created="2026-12-07T11:00:00Z", type="infra", level="L0")

        self.assertEqual(self.invoke("once")[0], 0)
        self.assertEqual(self.commands[0], ("dispatch.py", ["brief", "T-0008", "--type", "infra", "--json"]))
        script, args = self.commands[2]
        self.assertEqual(script, "delegate.py")
        self.assertEqual(args[:11], ["run", "T-0008", "--route", "standard", "--type", "infra",
                                     "--model", "gpt-6.2-sol", "--effort", "medium", "--worker-attempt"])
        self.assertRegex(args[11], r"^[0-9a-f]{32}$")
        self.assertEqual(args[12], "--worker-scope")
        self.assertRegex(args[13], r"^[0-9a-f]{64}$")
        self.assertEqual(args[14:], ["--execute", "--json", "--note-card"])
        self.assertEqual(len(self.commands), 4)
        self.assertEqual([task["id"] for task in self.saved()["waiting"]], ["T-0007"])

    def test_card_conflict_keeps_owner_pause_and_does_not_restart(self):
        path = self.card(1)

        def pause(task, launch, active):
            meta, body = worker.hubio.read_card(path)
            meta["status"] = "WAITING_APPROVAL"
            worker.hubio.write_card(path, meta, body + "Owner pause.\n")
            return {"ok": False, "card_conflict": True, "error": "Conflict"}

        with patch.object(worker, "delegate_once", side_effect=pause) as launch:
            self.assertEqual(self.invoke("once")[0], 2)
            self.assertEqual(self.saved()["last"]["status"], "CONFLICT")
            self.assertEqual(self.invoke("once")[0], 0)
            launch.assert_called_once()
        meta, body = worker.hubio.read_card(path)
        self.assertEqual(meta["status"], "WAITING_APPROVAL")
        self.assertIn("Owner pause.", body)

    def test_failed_claim_does_not_recover_another_sessions_run(self):
        path = self.card(1)

        def race(*args, **kwargs):
            meta, body = worker.hubio.read_card(path)
            meta["status"] = "RUNNING"
            worker.hubio.write_card(path, meta, body + "Started by owner.\n")
            raise worker.WorkerError("expected QUEUED")

        with patch.object(worker, "set_status", side_effect=race):
            self.assertEqual(self.invoke("once")[0], 1)
        self.assertIsNotNone(self.saved()["active"])
        with patch.object(worker, "set_status") as transition, patch.object(worker, "delegate_once") as launch:
            self.assertEqual(self.invoke("once")[0], 0)
            transition.assert_not_called()
            launch.assert_not_called()
        meta, body = worker.hubio.read_card(path)
        self.assertEqual(meta["status"], "RUNNING")
        self.assertIn("Started by owner.", body)
        self.assertIsNone(self.saved()["active"])

    def test_individual_refusal_does_not_delay_next_ready_card(self):
        first = self.card(1, created="2026-12-07T11:00:00Z")
        second = self.card(2)
        with patch.object(worker, "preflight", side_effect=[
                (None, "Нет допуска только у A"), (self.brief["launch"], "")]) as check:
            self.assertEqual(self.invoke("once")[0], 0)
            self.assertEqual([call.args[0]["id"] for call in check.call_args_list], ["T-0001", "T-0002"])
        self.assertEqual(worker.hubio.read_card(first)[0]["status"], "QUEUED")
        self.assertEqual(worker.hubio.read_card(second)[0]["status"], "REVIEW")
        self.assertEqual(self.saved()["last"]["task"], "T-0002")
        self.assertEqual(self.saved()["waiting"][0]["reason"], "Нет допуска только у A")
        self.assertIn("Нет допуска только у A", self.invoke("status")[1])

    def test_saved_refusal_does_not_survive_scope_change(self):
        path = self.card(1)
        with patch.object(worker, "preflight", return_value=(None, "Old refusal")):
            self.assertEqual(self.invoke("once")[0], 0)
        self.assertIn("Причина ожидания: Old refusal", self.invoke("status")[1])
        meta, body = worker.hubio.read_card(path)
        body += "Changed scope.\n"
        meta["approved_scope"] = worker.hub.scope_digest(meta, body)
        worker.hubio.write_card(path, meta, body)
        data = json.loads(self.invoke("status", "--json")[1])
        self.assertNotIn("reason", data["waiting"][0])

    def test_global_refusal_does_not_launch_any_card(self):
        self.card(1)
        self.card(2)
        with patch.object(worker, "preflight", return_value=(None, "Нет свежей квоты")), \
                patch.object(worker, "delegate_once") as launch:
            self.assertEqual(self.invoke("once")[0], 0)
            launch.assert_not_called()
        self.assertEqual([row["reason"] for row in self.saved()["waiting"]], ["Нет свежей квоты"] * 2)
        self.assertEqual(self.saved()["last"]["status"], "QUEUED")

    def test_graph_is_not_sent_as_whole_card(self):
        path = self.card(1, created="2026-12-07T11:00:00Z")
        self.card(2)
        meta, body = worker.hubio.read_card(path)
        body += "\n## Подзадачи\n[]\n"
        meta["approved_scope"] = worker.hub.scope_digest(meta, body)
        worker.hubio.write_card(path, meta, body)
        self.assertEqual(self.invoke("once")[0], 0)
        self.assertEqual(self.saved()["last"]["task"], "T-0002")
        self.assertIn("Многоэтапная задача", self.saved()["waiting"][0]["reason"])
        self.assertEqual(self.commands[0][1][1], "T-0002")
        self.assertEqual(worker.hubio.read_card(path)[0]["status"], "QUEUED")

    def test_preflight_refusal_keeps_card_queued(self):
        path = self.card(1)
        original = path.read_bytes()
        self.brief_exit = 3
        variants = ("Срок неизвестен", "Окно 95%", "Нужны свежие окна", "Лимит")
        for reason in variants:
            with self.subTest(reason=reason), patch.dict(self.brief["launch"], {
                "allow": False, "blockers": [reason],
            }):
                code, stdout, _ = self.invoke("once")
                self.assertEqual(code, 0)
                self.assertIn(reason, stdout)
                self.assertIn(reason, self.saved()["last"]["error"])
                self.assertEqual(self.saved()["last"]["status"], "QUEUED")
                self.assertEqual(path.read_bytes(), original)
        self.assertEqual([script for script, _ in self.commands], ["dispatch.py"] * len(variants))

    def test_success_moves_to_review_and_keeps_last_after_empty_pass(self):
        path = self.card(1)
        self.assertEqual(self.invoke("once")[0], 0)
        self.assertEqual(worker.hubio.read_card(path)[0]["status"], "REVIEW")
        self.assertEqual(self.commands[-1][1][3], "REVIEW")
        self.assertIn(str(Path("artifacts/Codex run") / "run.json"), self.commands[-1][1][7])
        last = self.saved()["last"]
        self.assertEqual(last["run_dir"], "artifacts/Codex run")
        self.assertEqual(self.invoke("once")[0], 0)
        self.assertEqual(self.saved()["last"], last)
        lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        stamp = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{6})?\+00:00 "
        self.assertRegex(lines[0], stamp + r"status=REVIEW task=T-0001 error=-$")
        self.assertRegex(lines[1], stamp + r"status=EMPTY task=- error=-$")

    def test_empty_pass_succeeds_when_log_is_unwritable(self):
        self.log.mkdir(parents=True)
        self.assertEqual(self.invoke("once")[0], 0)
        self.assertEqual(self.saved()["waiting"], [])

    def test_delegate_refusal_blocks_without_retry(self):
        for result in ({"ok": False, "exit": 7}, {"ok": False, "error": "Маршрут запрещён"},
                       {"ok": True, "executed": False, "exit": 0}):
            with self.subTest(result=result):
                path = self.card(1)
                self.commands.clear()
                self.delegate_results = [result]
                self.assertEqual(self.invoke("once")[0], 2)
                self.assertEqual(worker.hubio.read_card(path)[0]["status"], "BLOCKED")
                self.assertEqual(self.saved()["last"]["status"], "BLOCKED")
                self.assertIn(result.get("error", f"exit={result.get('exit')}"), self.commands[-1][1][7])
                self.assertEqual([script for script, _ in self.commands].count("delegate.py"), 1)

    def test_infrastructure_error_blocks_without_retry(self):
        for failure in (subprocess.TimeoutExpired("delegate.py", 1), OSError("недоступно"),
                        {"ok": False, "exit": None, "error": "таймаут"}):
            with self.subTest(failure=failure):
                self.card(1)
                self.commands.clear()
                self.delegate_results = [failure, {"ok": True, "exit": 0, "run_dir": "artifacts/run"}]
                self.assertEqual(self.invoke("once")[0], 2)
                self.assertEqual(self.saved()["last"]["status"], "BLOCKED")
                self.assertEqual([script for script, _ in self.commands].count("delegate.py"), 1)

    def test_interrupted_worker_does_not_repeat_a_launch(self):
        for records_result in (True, False):
            with self.subTest(records_result=records_result):
                card = self.card(1)
                self.card(2)

                def interrupt(command, **kwargs):
                    if Path(command[1]).name != "delegate.py":
                        return self.run_cli(command, **kwargs)
                    active = self.saved()["active"]
                    meta, body = worker.hubio.read_card(card)
                    run = self.root / "artifacts" / "T-0001" / "fixture" / "run.json"
                    run.parent.mkdir(parents=True, exist_ok=True)
                    worker.hubio.write_json_atomic(run, {
                        "worker_attempt": active["attempt"] if records_result else "older-attempt",
                        "task": "T-0001", "worker": "codex", "route": "standard",
                        "executed": True, "ok": True, "exit": 0, "scope": worker.hub.scope_digest(meta, body),
                    })
                    raise KeyboardInterrupt

                self.cli.side_effect = interrupt
                with self.assertRaises(KeyboardInterrupt):
                    self.invoke("once")
                self.assertEqual(worker.hubio.read_card(card)[0]["status"], "RUNNING")
                self.lock.touch()
                stale = time.time() - worker.LOCK_MAX_AGE - 1
                os.utime(self.lock, (stale, stale))
                self.commands.clear()
                self.cli.side_effect = self.run_cli
                self.assertEqual(self.invoke("once")[0], 0 if records_result else 2)
                status = "REVIEW" if records_result else "BLOCKED"
                self.assertEqual(worker.hubio.read_card(card)[0]["status"], status)
                self.assertEqual(self.saved()["last"]["status"], status)
                self.assertEqual([script for script, _ in self.commands], ["hub.py"])
                self.assertEqual(self.saved()["waiting"][0]["id"], "T-0002")

    def test_fresh_lock_excludes_second_worker(self):
        self.card(1)
        with worker.worker_lock(self.lock) as acquired:
            self.assertTrue(acquired)
            self.assertEqual(self.invoke("once")[0], 0)
            self.assertTrue(self.lock.exists())
            self.assertFalse(self.queue.exists())
            self.assertTrue(self.log.read_text(encoding="utf-8").endswith(
                " status=LOCKED task=- error=-\n"))
            self.cli.assert_not_called()
        self.assertFalse(self.lock.exists())

    def test_stale_lock_is_reclaimed(self):
        self.storage.mkdir()
        self.lock.touch()
        stale_time = time.time() - worker.LOCK_MAX_AGE - 10
        os.utime(self.lock, (stale_time, stale_time))
        self.card(1)
        self.assertEqual(self.invoke("once")[0], 0)
        self.assertEqual(self.saved()["last"]["status"], "REVIEW")
        self.assertFalse(self.lock.exists())

    def test_status_json_and_table(self):
        self.card(1)
        self.card(2)
        self.assertEqual(self.invoke("once")[0], 0)
        code, stdout, _ = self.invoke("status", "--json")
        self.assertEqual(code, 0)
        data = json.loads(stdout)
        self.assertEqual(data, self.saved())
        self.assertEqual(set(data), {"version", "updated_at", "waiting", "last", "lock", "active"})
        self.assertEqual(data["version"], 1)
        self.assertFalse(data["lock"])
        self.assertEqual(data["waiting"][0], {
            "id": "T-0002", "title": "Тестовая задача", "type": "code-change",
            "level": "L1", "created": "2026-12-07T12:00:00Z",
        })
        table = self.invoke("status")[1]
        self.assertIn("Тестовая задача", table)
        self.assertIn("T-0001 REVIEW", table)

    def test_dispatch_error_returns_worker_failure(self):
        self.card(1)
        self.brief = {"ok": False, "error": "Бриф недоступен\nпричина"}
        self.brief_exit = 3
        code, _, stderr = self.invoke("once")
        self.assertEqual(code, 1)
        self.assertIn("Бриф недоступен", stderr)
        self.assertEqual(self.saved()["last"]["status"], "ERROR")
        self.assertTrue(self.log.read_text(encoding="utf-8").endswith(
            " status=ERROR task=T-0001 error=dispatch brief: Бриф недоступен причина\n"))
        self.assertFalse(self.lock.exists())


if __name__ == "__main__":
    unittest.main()
