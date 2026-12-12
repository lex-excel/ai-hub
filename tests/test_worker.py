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
            "selected_route": "standard", "route": {"allow": True},
            "quota": {"available": True, "blocked": False, "stale": True},
            "preflight": {"allow": True},
        }
        self.brief_exit = 0
        self.delegate_results = [{"ok": True, "exit": 0, "run_dir": "artifacts/Codex run"}]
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
            task_id, status, ref_flag, reference, note_flag, _ = args[2:]
            self.assertEqual((ref_flag, note_flag), ("--ref", "--note"))
            path = self.tasks / f"{task_id}-test.md"
            meta, body = worker.hubio.read_card(path)
            self.assertEqual(reference, worker.hub.task_ref(meta, body))
            self.assertIn(status, worker.hub.TRANSITIONS[meta["status"]])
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
        self.assertEqual(self.commands[2], ("delegate.py", [
            "run", "T-0008", "--route", "standard", "--type", "infra",
            "--execute", "--json", "--note-card",
        ]))
        self.assertEqual(len(self.commands), 4)
        self.assertEqual([task["id"] for task in self.saved()["waiting"]], ["T-0007"])

    def test_preflight_refusal_keeps_card_queued(self):
        path = self.card(1)
        original = path.read_bytes()
        self.brief_exit = 3
        variants = (
            ("selected_route", "fast", "маршрут fast"),
            ("route", {"allow": False}, "Маршрут standard запрещён"),
            ("quota", {"available": True, "blocked": True}, "95%"),
            ("quota", {"available": False}, "недоступны"),
            ("preflight", {"allow": False, "reasons": ["Лимит"]}, "Лимит"),
        )
        for key, replacement, reason in variants:
            with self.subTest(key=key, replacement=replacement), patch.dict(self.brief, {key: replacement}):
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
        self.assertIn(str(Path("artifacts/Codex run") / "run.json"), self.commands[-1][1][-1])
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
        for result in ({"ok": False, "exit": 7}, {"ok": False, "error": "Маршрут запрещён"}):
            with self.subTest(result=result):
                path = self.card(1)
                self.commands.clear()
                self.delegate_results = [result]
                self.assertEqual(self.invoke("once")[0], 2)
                self.assertEqual(worker.hubio.read_card(path)[0]["status"], "BLOCKED")
                self.assertEqual(self.saved()["last"]["status"], "BLOCKED")
                self.assertIn(result.get("error", "exit=7"), self.commands[-1][1][-1])
                self.assertEqual([script for script, _ in self.commands].count("delegate.py"), 1)

    def test_retries_infrastructure_error_once(self):
        for failure in (subprocess.TimeoutExpired("delegate.py", 1), OSError("недоступно"),
                        {"ok": False, "exit": None, "error": "таймаут"}):
            with self.subTest(failure=failure):
                self.card(1)
                self.commands.clear()
                self.delegate_results = [failure, {"ok": True, "exit": 0, "run_dir": "artifacts/run"}]
                self.assertEqual(self.invoke("once")[0], 0)
                self.assertEqual(self.saved()["last"]["status"], "REVIEW")
                self.assertEqual([script for script, _ in self.commands].count("delegate.py"), 2)

    def test_second_timeout_blocks(self):
        self.card(1)
        self.delegate_results = [{"ok": False, "exit": None, "error": "таймаут"}] * 2
        self.assertEqual(self.invoke("once")[0], 2)
        self.assertEqual(self.saved()["last"]["error"], "таймаут")
        self.assertEqual([script for script, _ in self.commands].count("delegate.py"), 2)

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
        self.assertEqual(set(data), {"version", "updated_at", "waiting", "last", "lock"})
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
