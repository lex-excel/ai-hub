"""Offline crash drill: a consistent snapshot preserves ambiguous launches and reserves."""
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
import io
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hubtest  # noqa: F401,E402
import backup  # noqa: E402
import budget  # noqa: E402
import hub  # noqa: E402
import hubio  # noqa: E402
import steps  # noqa: E402
import worker  # noqa: E402


BODY = "## Цель\n\nУчебная проверка\n\n## Критерии готовности\n\n- Вход\n- Результат\n"
STAGED = BODY + "\n## Подзадачи\n\n" + json.dumps([
    {"id": "prepare", "goal": "Первый этап", "type": "summary", "after": [], "checks": [1], "files": []},
    {"id": "deliver", "goal": "Второй этап", "type": "summary", "after": ["prepare"],
     "checks": [2], "files": [], "rub": 2},
])
LAUNCH = {"ready": True, "selected_route": "fast"}


class RecoveryDrill(unittest.TestCase):
    def card(self, root, task_id, *, status="RUNNING", attempt=None, body=STAGED):
        meta = dict(id=task_id, title="Синтетика", level="L1", type="code-change",
                    weight="light", scope_version="2", created="2026-12-13T02:00:00Z",
                    project="general", assignee="codex", status=status)
        if attempt:
            meta["worker_attempt"] = attempt
        scope = hub.scope_digest(meta, body)
        meta["approved_scope"] = scope
        path = root / "tasks" / (task_id + "-drill.md")
        hubio.write_card(path, meta, body)
        return path, scope

    def bind(self, root):
        return patch.multiple(hub, HUB=root, TASKS_DIR=root / "tasks",
                              STORAGE_DIR=root / "storage", JOURNAL_FILE=root / "storage/journal.jsonl")

    def runtime_config(self, base, source):
        config = base / "drill.json"
        config.write_text(json.dumps({
            "destination": str(base / "snapshots"), "min_free_gb": 0, "retention": 10,
            "projects": [{"name": "fixture", "source": str(source), "mode": "tree"}],
            "exclude_dirs": ["sessions", "backups"], "exclude_files": [".env", "*.lock"],
        }), encoding="utf8")
        return backup.load_config(config)

    def test_restore_after_interrupted_stage_and_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source, restored = base / "source", base / "restored"
            (source / "tasks").mkdir(parents=True)
            storage = source / "storage"
            storage.mkdir()
            paid = storage / "budget.json"
            launch_attempt = "a" * 32
            stage_card, scope = self.card(source, "T-9101")
            worker_card, _ = self.card(source, "T-9102", attempt=launch_attempt, body=BODY)
            self.card(source, "T-9103", status="QUEUED")
            run_dir = source / "artifacts/T-9101"
            run_dir.mkdir(parents=True)
            proof_path = source / "prepared.txt"
            proof_path.write_text("synthetic evidence\n", encoding="utf8")
            hubio.write_json_atomic(run_dir / ("step-" + scope + "-prepare.json"), {"proof": {
                "1": {"path": "prepared.txt", "sha256": steps.digest(source, "prepared.txt")},
                "_version": "version-1", "_parents": {},
            }})
            meta, body = hub.read_task(worker_card)
            ref = hub.task_ref(meta, body)
            active = {"task": "T-9102", "attempt": launch_attempt, "ref": ref}
            hubio.write_json_atomic(storage / "queue.json", worker.snapshot([], None, True, active))
            args = Namespace(task="T-9101", run="deliver", verify=None, retry=None, reason="")
            reserve_ids = []

            def interrupted(plan, execute):
                self.assertTrue(execute)
                decision = budget.reserve(2, "T-9101", path=paid, cap=10,
                                          part_id="deliver", run_id="fixture-run")
                self.assertTrue(decision["allow"])
                reserve_ids.append(decision["entry"]["id"])
                raise KeyboardInterrupt

            with (self.bind(source), patch.object(steps.delegate, "ARTIFACTS", source / "artifacts"),
                  patch.object(steps.delegate, "project_dir", return_value=source),
                  patch.object(steps.dispatch, "build_brief", return_value=LAUNCH),
                  patch.object(steps.delegate, "build_plan", return_value={"scope": scope}),
                  patch.object(steps.delegate, "execute", side_effect=interrupted) as launch,
                  redirect_stdout(io.StringIO())):
                with self.assertRaises(KeyboardInterrupt):
                    steps.process(args)
                launch.assert_called_once()

            self.assertTrue((run_dir / ("started-" + scope + "-deliver")).is_file())
            self.assertIn("[steps:" + scope + ":deliver:run]", hub.read_task(stage_card)[1])
            journal = storage / "journal.jsonl"
            self.assertTrue(journal.is_file())
            state_before = paid.read_bytes()
            config = self.runtime_config(base, source)
            with patch.object(backup, "HUB", base / "unrelated"), redirect_stdout(io.StringIO()):
                self.assertEqual(backup.run_backup(config, quiet=True), 0)
                self.assertEqual(backup.command_restore(config, "fixture", restored), 0)

            recovered_pay = restored / "storage/budget.json"
            recovered_journal = restored / "storage/journal.jsonl"
            self.assertEqual(recovered_pay.read_bytes(), state_before)
            self.assertEqual(recovered_journal.read_bytes(), journal.read_bytes())
            queue = restored / "storage/queue.json"
            self.assertEqual(hubio.read_json(queue)["active"], active)
            self.assertFalse((restored / "storage/worker.lock").exists())
            with (self.bind(restored), patch.object(steps.delegate, "ARTIFACTS", restored / "artifacts"),
                  patch.object(steps.delegate, "project_dir", return_value=restored),
                  patch.object(steps.dispatch, "build_brief", return_value=LAUNCH),
                  patch.object(steps.delegate, "execute", side_effect=AssertionError("double launch")) as execute,
                  patch.object(worker, "delegate_once", side_effect=AssertionError("double dispatch")) as launch,
                  redirect_stdout(io.StringIO())):
                args.run = None
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(steps.process(args), 0)
                self.assertIn("prepare принято", output.getvalue())
                self.assertIn("deliver проверить запуск", output.getvalue())
                args.run = "deliver"
                with self.assertRaisesRegex(ValueError, "повтор не разрешён"):
                    steps.process(args)
                self.assertEqual(worker.main(["once"]), 2)
                self.assertEqual(hub.read_task(hub.get_task_path("T-9102"))[0]["status"], "BLOCKED")
                self.assertIsNone(hubio.read_json(queue)["active"])
                self.assertIn(worker.graph_blocker(*worker.eligible_tasks()[0]), ("Многоэтапная задача: следующий шаг выбирает Координатор через tools/steps.py",))
                self.assertEqual(worker.main(["once"]), 0)
                execute.assert_not_called()
                launch.assert_not_called()

            # Neither recovery path touches the unknown reserve. The fixture's verified
            # synthetic bill is booked only explicitly; a second settlement is refused.
            self.assertEqual(recovered_pay.read_bytes(), state_before)
            totals = budget.totals(budget.load_state(recovered_pay))
            self.assertEqual((totals["reserved"], totals["spent"]), (2, 0))
            self.assertEqual(len(reserve_ids), 1)
            reserve_id, = reserve_ids
            self.assertTrue(budget.settle(reserve_id, 1.25, path=recovered_pay)["allow"])
            settled = recovered_pay.read_bytes()
            self.assertFalse(budget.settle(reserve_id, 0, path=recovered_pay)["allow"])
            self.assertEqual(recovered_pay.read_bytes(), settled)
            totals = budget.totals(budget.load_state(recovered_pay))
            self.assertEqual((totals["reserved"], totals["spent"]), (0, 1.25))
            self.assertEqual(paid.read_bytes(), state_before)


if __name__ == "__main__":
    unittest.main()
