"""Проверки запуска подзадачи (tools/delegate.py)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import delegate  # noqa: E402


class DelegateFixture(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        task = self.root / "tasks" / "T-0040-проверка.md"
        self.task = task
        task.parent.mkdir()
        task.write_text(
            "---\nid: T-0040\nproject: general\nlevel: L1\n"
            "title: Проверка\n---\n## Цель\nПроверить делегирование\n",
            encoding="utf-8",
        )
        for obj, name, value in (
            (delegate, "HUB", self.root),
            (delegate, "ARTIFACTS", self.root / "artifacts"),
            (delegate, "BALANCES", self.root / "balances.json"),
            (delegate.hub, "TASKS_DIR", task.parent),
            (delegate.budget_tool, "STATE", self.root / "budget.json"),
        ):
            self.enterContext(patch.object(obj, name, value))
        paid_until = "2099-12-31"  # synthetic fixture only
        self.enterContext(patch.object(delegate.route_tool, "SUBSCRIPTIONS", self.root / "subscriptions.yaml"))
        delegate.route_tool.SUBSCRIPTIONS.write_text(
            f"- provider: openai\n  paid_until: {paid_until}\n", encoding="utf-8")
        self.enterContext(patch.object(delegate.economy, "snapshot", side_effect=lambda **kw: {
            "control": {"budget": {"spent_rub": 0, "spend_fresh": True, "unknown_prices": False,
                                   "week_start": delegate.budget_tool.week_bounds(kw.get("now"))[0].date().isoformat()}}
        }))
        self.enterContext(patch.object(delegate.budget_tool, "load_cap", return_value=100))
        self.enterContext(patch.object(delegate.codexbin, "find_codex", return_value=sys.executable))
        self.quota = self.enterContext(patch.object(delegate.route_tool, "codex_status", return_value={
            "stale": False, "five_hour": {"used_percent": 10}, "week": {"used_percent": 80},
        }))
        self.enterContext(patch.object(delegate.route_tool, "date", wraps=date)).today.return_value = date(2026, 12, 12)


class PlanTests(DelegateFixture):
    def test_fast_plan(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary", budget_cap=100, money=1)
        self.assertEqual(plan["worker"], "opencode")
        self.assertEqual(plan["model"], "deepseek/deepseek-flash")
        self.assertEqual(plan["level"], "L1")
        self.assertIn("artifacts/T-0040", plan["prompt"])
        self.assertIn("Критерии готовности", plan["prompt"])
        self.assertIn(str(self.root / "AGENTS.md"), plan["prompt"])
        self.assertEqual(plan["command"][0], delegate.shutil.which("opencode") or "opencode")

    def test_external_project_prompt_references_both_instruction_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rules = root / "projects" / "video" / "AGENTS.md"
            rules.parent.mkdir(parents=True)
            rules.write_text("# Правила проекта", encoding="utf-8")
            with patch.object(delegate, "HUB", root), patch.object(
                delegate.hub, "resolve_project", return_value="video"
            ):
                prompt = delegate.prompt_for(
                    "T-0100", {"project": "Video"}, "", route_name="standard",
                    task_type="code-change", level="L1", target=root.parent / "video",
                )
            self.assertIn(str(root / "AGENTS.md"), prompt)
            self.assertIn(str(rules), prompt)

    def test_standard_uses_codex(self):
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change")
        self.assertEqual(plan["worker"], "codex")
        self.assertEqual(plan["model"], "gpt-6.2-sol")
        exec_index = plan["command"].index("exec")
        self.assertEqual(plan["command"][exec_index + 1:exec_index + 3], ["-m", "gpt-6.2-sol"])

    def test_standard_passes_reasoning_effort(self):
        """Усилие reasoning передаётся явно, а не берётся из настроек CLI (P-0026)."""
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change")
        self.assertEqual(plan["effort"], "low")
        self.assertEqual(plan["weight"], "heavy")
        self.assertIn("model_reasoning_effort=low", plan["command"])

    def test_complex_edit_can_request_medium(self):
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change", effort="medium")
        self.assertEqual(plan["effort"], "medium")
        self.assertIn("model_reasoning_effort=medium", plan["command"])
        self.assertIn('service_tier="default"', plan["command"])

    def test_light_weight_lowers_effort(self):
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change",
                                   weight="light")
        self.assertEqual(plan["effort"], "low")
        self.assertIn("model_reasoning_effort=low", plan["command"])

    def test_catalog_model_may_be_requested_explicitly(self):
        """Дешёвая plan-модель доступна явным --model, но не выбирается сама."""
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change",
                                   model="gpt-6-luna", effort="low")
        self.assertEqual(plan["model"], "gpt-6-luna")
        self.assertEqual(plan["effort"], "low")

    def test_model_of_another_route_is_rejected(self):
        with self.assertRaises(delegate.DelegateError):
            delegate.build_plan("T-0040", route_name="standard", task_type="code-change",
                                model="gpt-6.2-astra")

    def test_free_rejects_level_above_l0(self):
        with self.assertRaises(delegate.DelegateError):
            delegate.build_plan("T-0040", route_name="free", task_type="code-change",
                                level="L1")

    def test_level_above_l1_rejected(self):
        with self.assertRaises(delegate.DelegateError):
            delegate.build_plan("T-0040", route_name="fast", task_type="summary",
                                level="L2")

    def test_part_is_in_prompt_and_meta(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary",
                                   budget_cap=100, money=1, part="Придумай 5 идей", part_id="ideas")
        self.assertIn("Придумай 5 идей", plan["prompt"])
        self.assertEqual(plan["part_id"], "ideas")

    def test_missing_type_rejected(self):
        with self.assertRaises(delegate.DelegateError):
            delegate.build_plan("T-0040", route_name="fast")

    def test_dry_run_does_not_execute(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary", budget_cap=100, money=1)
        result = delegate.execute(plan, execute=False)
        self.assertFalse(result["executed"])
        self.assertFalse(delegate.budget_tool.STATE.exists())
        self.assertEqual(result["task"], "T-0040")

    def test_route_and_level_overrides_are_rejected(self):
        for override in ({"level": "L0"}, {"worker": "opencode"}, {"model": "other"}):
            with self.subTest(override=override), self.assertRaises(delegate.DelegateError):
                delegate.build_plan("T-0040", route_name="standard", task_type="code-change", **override)

    def test_directory_used_in_command_and_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            target = base / "tools"
            target.mkdir()
            with patch.object(delegate, "project_dir", return_value=base):
                plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change", cwd=target)
                self.assertEqual(plan["cwd"], str(target))
                self.assertIn(str(target), plan["command"])
                self.assertIn(str(target), plan["prompt"])
                with self.assertRaisesRegex(delegate.DelegateError, "вне границ"):
                    delegate.build_plan("T-0040", route_name="standard", task_type="code-change", cwd=base.parent)

    def test_paid_plan_requires_positive_estimate(self):
        for money in (None, 0):
            with self.subTest(money=money), self.assertRaisesRegex(delegate.DelegateError, "--money"):
                delegate.build_plan("T-0040", route_name="fast", task_type="summary",
                                    budget_cap=100, money=money)


class PaidRunTests(DelegateFixture):
    def setUp(self):
        super().setUp()
        meta, body = delegate.hub.read_task(self.task)
        meta["status"] = "QUEUED"
        meta["approved_scope"] = delegate.hub.scope_digest(meta, body)
        delegate.hub.write_task(self.task, meta, body)
        self.enterContext(patch.object(delegate.budget_tool, "load_cap", return_value=100))
        self.enterContext(patch.object(delegate.rates, "load_cache", return_value={}))
        self.enterContext(patch.object(delegate.economy, "load_config", return_value={
            "balance_stale_minutes": 10, "rates": {"USD": 80},
        }))
        self.write_balance()
        self.plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary",
                                        money=50, part_id="part-1")
        self.plan["command"] = [sys.executable, "-c", "print('ok')"]

    def write_balance(self, age=0, available=True):
        stamp = datetime.now(timezone.utc) - timedelta(seconds=age)
        delegate.BALANCES.write_text(json.dumps({
            "generated_at": stamp.isoformat(),
            "sources": [{"source": "deepseek", "status": "ok",
                         "balance": 10, "currency": "USD", "is_available": available}],
        }), encoding="utf-8")

    @staticmethod
    def cost_event(step, cost, reason):
        return {"type": "step_finish", "sessionID": "session",
                "part": {"type": "step-finish", "id": step, "cost": cost, "reason": reason}}

    def set_events(self, *events):
        data = "\n".join(json.dumps(event) for event in events)
        self.plan["command"] = [sys.executable, "-c", "print(" + repr(data) + ")"]

    def test_settles_each_finished_step_once_and_links_run(self):
        first = self.cost_event("first", 0.125, "tool-calls")
        self.set_events(first, first, self.cost_event("last", 0.25, "stop"))
        result = delegate.execute(self.plan, execute=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["budget"]["actual_rub"], 30)
        state = delegate.budget_tool.load_state(delegate.budget_tool.STATE)
        entry, = state["entries"]
        self.assertEqual(entry["status"], "spent")
        self.assertEqual(entry["id"], result["budget"]["id"])
        self.assertEqual(entry["run_id"], result["run_id"])
        self.assertEqual(entry["task"], "T-0040")
        self.assertEqual(entry["part_id"], "part-1")
        self.assertFalse(delegate.budget_tool.settle(
            entry["id"], 30, path=delegate.budget_tool.STATE)["allow"])

    def test_stale_or_unavailable_balance_blocks_launch(self):
        for age, available in [(660, True), (0, False)]:
            with self.subTest(age=age), patch.object(delegate.subprocess, "Popen") as spawn:
                self.write_balance(age, available)
                with self.assertRaises(delegate.DelegateError):
                    delegate.execute(self.plan, execute=True)
                spawn.assert_not_called()
        self.assertFalse(delegate.budget_tool.STATE.exists())

    def test_stale_unknown_or_wrong_period_spend_blocks_launch(self):
        valid = {"spent_rub": 0, "spend_fresh": True, "unknown_prices": False,
                 "week_start": delegate.budget_tool.week_bounds()[0].date().isoformat()}
        cases = [valid | {"spend_fresh": False}, valid | {"unknown_prices": True},
                 valid | {"week_start": "2000-01-03"},
                 {k: v for k, v in valid.items() if k != "unknown_prices"}]
        for index, observed in enumerate(cases):
            with self.subTest(case=index), patch.object(delegate.economy, "snapshot", return_value={"control": {"budget": observed}}), \
                    patch.object(delegate.subprocess, "Popen") as spawn:
                with self.assertRaises(delegate.DelegateError):
                    delegate.execute(self.plan, execute=True)
                spawn.assert_not_called()
        self.assertFalse(delegate.budget_tool.STATE.exists())

    def test_changed_cap_blocks_launch_at_preflight(self):
        with patch.object(delegate.budget_tool, "load_cap", return_value=49), \
                patch.object(delegate.subprocess, "Popen") as spawn:
            with self.assertRaisesRegex(delegate.DelegateError, "preflight"):
                delegate.execute(self.plan, execute=True)
        spawn.assert_not_called()
        self.assertFalse(delegate.budget_tool.STATE.exists())

    def test_subscription_launch_does_not_open_budget(self):
        with patch.object(delegate.codexbin, "find_codex", return_value=sys.executable):
            plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change")
        plan["command"] = [sys.executable, "-c", "print('ok')"]
        result = delegate.execute(plan, execute=True)
        self.assertTrue(result["ok"])
        self.assertFalse(delegate.budget_tool.STATE.exists())

    def test_card_weight_wins_and_step_type_survives(self):
        meta, body = delegate.hub.read_task(self.task)
        meta.update(weight="light", type="code-change")
        meta["approved_scope"] = delegate.hub.scope_digest(meta, body)
        delegate.hub.write_task(self.task, meta, body)
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="infra",
                                   weight="heavy", part_id="review")
        self.assertEqual(plan["weight"], "light")
        self.assertEqual(plan["type"], "infra")
        self.assertEqual(plan["card_route"]["type"], "code-change")
        plan["weight"] = "heavy"
        with patch.object(delegate, "_execute") as launch:
            with self.assertRaisesRegex(delegate.DelegateError, "вес карточки"):
                delegate.execute(plan, execute=True)
            launch.assert_not_called()

    def test_light_subscription_uses_both_thresholds_and_rechecks_before_launch(self):
        self.quota.return_value = {"stale": False, "five_hour": {"used_percent": 10}, "week": {"used_percent": 80}}
        with patch.object(delegate.codexbin, "find_codex", return_value=sys.executable):
            plan = delegate.build_plan("T-0040", route_name="standard", task_type="infra", weight="light")
        self.quota.return_value = {"stale": False, "five_hour": {"used_percent": 70}, "week": {"used_percent": 80}}
        with patch.object(delegate, "_execute") as launch:
            with self.assertRaisesRegex(delegate.DelegateError, "пауза"):
                delegate.execute(plan, execute=True)
            launch.assert_not_called()

    def test_reservation_denial_blocks_launch(self):
        with patch.object(delegate.budget_tool, "reserve", return_value={
            "allow": False, "reason": "бюджет занят",
        }), patch.object(delegate.subprocess, "Popen") as spawn:
            result = delegate.execute(self.plan, execute=True)
        self.assertFalse(result["executed"])
        self.assertFalse(result["ok"])
        spawn.assert_not_called()

    def test_spawn_failure_releases_reservation(self):
        with patch.object(delegate.subprocess, "Popen", side_effect=FileNotFoundError):
            result = delegate.execute(self.plan, execute=True)
        self.assertFalse(result["executed"])
        self.assertEqual(result["budget"]["status"], "released")
        self.assertEqual(delegate.budget_tool.load_state(delegate.budget_tool.STATE)
                         ["entries"][0]["actual"], 0)

    def test_incomplete_cost_keeps_reservation(self):
        self.set_events(self.cost_event("step", 0.25, "tool-calls"))
        result = delegate.execute(self.plan, execute=True)
        self.assertEqual(result["budget"]["status"], "pending_reconciliation")

    def test_timeout_keeps_reservation(self):
        self.plan["command"] = [sys.executable, "-c", "import time; time.sleep(3)"]
        self.plan["timeout"] = 1
        result = delegate.execute(self.plan, execute=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["budget"]["status"], "pending_reconciliation")
        state = delegate.budget_tool.load_state(delegate.budget_tool.STATE)
        self.assertEqual(state["entries"][0]["status"], "reserved")


class ProjectDirTests(unittest.TestCase):
    """Рабочая папка проекта из паспорта."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        passport = self.root / "projects" / "self" / "PROJECT.md"
        passport.parent.mkdir(parents=True)
        passport.write_text(f"# Self\n\n- Рабочая папка: `{self.root}`.\n", encoding="utf-8")

    def test_hub_root_is_valid_working_folder(self):
        with patch.object(delegate, "HUB", self.root), patch.object(delegate.hub, "HUB", self.root):
            self.assertEqual(delegate.project_dir({"project": "self"}), self.root.resolve())

    def test_folder_outside_hub_is_used(self):
        with tempfile.TemporaryDirectory() as neighbour:
            outside = Path(neighbour).resolve()
            passport = self.root / "projects" / "self" / "PROJECT.md"
            passport.write_text(f"# Self\n\n- Рабочая папка: `{outside}`.\n", encoding="utf-8")
            with patch.object(delegate, "HUB", self.root), patch.object(delegate.hub, "HUB", self.root):
                self.assertEqual(delegate.project_dir({"project": "self"}), outside.resolve())

    def test_project_inside_hub_is_used(self):
        """Офис integrations/habblaud живёт внутри хаба: это законная рабочая папка."""
        inside = (self.root / "integrations" / "office").resolve()
        inside.mkdir(parents=True)
        passport = self.root / "projects" / "self" / "PROJECT.md"
        passport.write_text(f"# Self\n\n- Рабочая папка: `{inside}`.\n", encoding="utf-8")
        with patch.object(delegate, "HUB", self.root), patch.object(delegate.hub, "HUB", self.root):
            self.assertEqual(delegate.project_dir({"project": "self"}), inside)

    def test_folder_above_hub_is_rejected(self):
        """Папка-предок хаба не может быть рабочей папкой проекта."""
        parent = self.root.resolve().parent
        passport = self.root / "projects" / "self" / "PROJECT.md"
        passport.write_text(f"# Self\n\n- Рабочая папка: `{parent}`.\n", encoding="utf-8")
        with patch.object(delegate, "HUB", self.root), patch.object(delegate.hub, "HUB", self.root):
            with self.assertRaises(delegate.DelegateError):
                delegate.project_dir({"project": "self"})


class ExecuteTests(DelegateFixture):

    def test_execute_writes_logs(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary", budget_cap=100, money=1)
        plan["command"] = [sys.executable, "-c", "print('ok')"]
        plan["timeout"] = 30
        result = delegate._execute(plan)
        self.assertTrue(result["executed"])
        self.assertEqual(result["exit"], 0)
        self.assertTrue(result["ok"])
        self.assertTrue(Path(result["run_dir"], "stdout.log").is_file())
        self.assertIn("Raw worker output not retained", Path(result["stdout"]).read_text(encoding="utf-8"))
        self.assertEqual(result["summary"]["final"], "ok")
        self.assertIn("duration_sec", result)

    def test_execute_summarizes_json_stdout(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary", budget_cap=100, money=1)
        payload = json.dumps({"type": "item.completed",
                              "item": {"type": "agent_message", "text": "готово"},
                              "usage": {"total_tokens": 42}, "cost": 0.5})
        plan["command"] = [sys.executable, "-c", "print(" + repr(payload) + ")"]
        plan["timeout"] = 30
        result = delegate._execute(plan)
        self.assertEqual(result["summary"]["final"], "готово")
        self.assertEqual(result["summary"]["tokens"], 42)
        self.assertEqual(result["summary"]["cost"], 0.5)
        self.assertFalse(result["suspicious"])

    def test_empty_stdout_is_suspicious(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary", budget_cap=100, money=1)
        plan["command"] = [sys.executable, "-c", "pass"]
        plan["timeout"] = 30
        result = delegate._execute(plan)
        self.assertTrue(result["suspicious"])
        self.assertFalse(result["ok"])

    def test_note_card_writes_history(self):
        plan = {"task": "T-0001", "route": "fast"}
        result = {"run_dir": "artifacts/T-0001/run", "exit": 0}
        with patch.object(delegate.hub, "get_task_path"), \
                patch.object(delegate.hub, "read_task", return_value=({"id": "T-0001"}, "")), \
                patch.object(delegate.hub, "task_ref", return_value="T-0001:ref"), \
                patch.object(delegate.hub, "_mutate") as mutate:
            delegate._note_card(plan, result)
        mutate.assert_called_once()
        kwargs = mutate.call_args.kwargs
        self.assertEqual(kwargs["reference"], "T-0001:ref")
        self.assertIn("прогон fast", kwargs["note"])

    def test_execute_records_failure(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary", budget_cap=100, money=1)
        plan["command"] = [sys.executable, "-c", "raise SystemExit(7)"]
        plan["timeout"] = 30
        result = delegate._execute(plan)
        self.assertFalse(result["ok"])
        self.assertEqual(result["exit"], 7)

    def test_execute_timeout(self):
        plan = delegate.build_plan("T-0040", route_name="fast", task_type="summary", budget_cap=100, money=1)
        plan["command"] = [sys.executable, "-c", "import time; time.sleep(3)"]
        plan["timeout"] = 1
        result = delegate._execute(plan)
        self.assertFalse(result["ok"])
        self.assertIn("таймаут", result["error"])

    def test_execute_requires_current_approval_before_launch(self):
        body = "## Цель\nСогласованный объём"
        task = {"title": "Проверка", "status": "QUEUED", "level": "L1"}
        scope = delegate.hub.scope_digest(task, body)
        plan = {"task": "T-0001", "scope": scope, "level": "L1", "prompt": "approved fixture"}
        with patch.object(delegate.hub, "get_task_path"), patch.object(
            delegate.hub, "read_task", return_value=(task, body)
        ), patch.object(delegate, "_execute") as launch:
            with self.assertRaises(delegate.DelegateError):
                delegate.execute(plan, execute=True)
            task["approved_scope"] = scope
            delegate.execute(plan, execute=True)
            with self.assertRaises(delegate.DelegateError):
                delegate.execute({**plan, "scope": "stale"}, execute=True)
            launch.assert_called_once_with(plan)


    def test_direct_execution_obeys_scope_conflict_before_launch(self):
        from dispatch import scope_conflict
        meta = {"title": "Исправление", "status": "RUNNING", "type": "code-change", "level": "L1"}
        body = "## Цель\nПроверить без правок.\n## Критерии готовности\n- Доклад.\n"
        scope = delegate.hub.scope_digest(meta, body)
        meta["approved_scope"] = scope
        plan = {"task": "T-0001", "scope": scope, "type": "code-change", "level": "L1", "prompt": "approved fixture"}
        self.assertTrue(scope_conflict(body, "code-change"))
        self.assertFalse(scope_conflict(body, "code-review"))
        self.assertFalse(scope_conflict("## Цель\nИсправить панель.\n## Требования\nНе менять config.json.\n", "code-change"))
        with patch.object(delegate.hub, "get_task_path"), patch.object(
            delegate.hub, "read_task", return_value=(meta, body)
        ), patch.object(delegate, "_execute") as launch:
            with self.assertRaisesRegex(delegate.DelegateError, "запрет правок"):
                delegate.execute(plan, execute=True)
            launch.assert_not_called()


class CardGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "tasks").mkdir()
        (self.root / "tasks" / "T-0001.md").write_text("original", encoding="utf-8")
        self.old_hub = delegate.HUB
        delegate.HUB = self.root
        self.addCleanup(lambda: setattr(delegate, "HUB", self.old_hub))
        self.old_artifacts = delegate.ARTIFACTS
        delegate.ARTIFACTS = self.root / "artifacts"
        self.addCleanup(lambda: setattr(delegate, "ARTIFACTS", self.old_artifacts))

    def _plan(self, script):
        return {
            "task": "T-0001", "route": "fast", "worker": "opencode", "model": "test",
            "level": "L1", "type": "code-change", "cwd": str(self.root),
            "timeout": 30, "command": [sys.executable, "-c", script],
            "prompt": "", "part": "", "part_id": "", "preflight": {},
            "artifacts": str(self.root / "artifacts"),
        }

    def test_card_detection_does_not_restore_deleted_or_changed_card(self):
        other = self.root / "tasks" / "T-00010.md"
        other.write_text("original", encoding="utf-8")
        current = self.root / "tasks" / "T-0001.md"
        before = delegate.snapshot_cards(self.root)
        current.unlink()
        other.write_text("updated", encoding="utf-8")
        self.assertEqual(delegate.current_card_changes(before, delegate.snapshot_cards(self.root),
                                                       "T-0001"), ["tasks/T-0001.md"])
        self.assertFalse(current.exists())
        self.assertEqual(other.read_text(encoding="utf-8"), "updated")

    def test_execute_stops_at_conflict_and_preserves_card_edits(self):
        script = ("from pathlib import Path;"
                  "Path('tasks/T-0001.md').write_text('hacked', encoding='utf-8');"
                  "Path('tasks/T-0002.md').write_text('new', encoding='utf-8');"
                  "Path('plans').mkdir();"
                  "Path('plans/P-0001.md').write_text('new', encoding='utf-8');"
                  "print('ok')")
        result = delegate._execute(self._plan(script))

        self.assertFalse(result["ok"])
        self.assertFalse(result["suspicious"])
        self.assertEqual(result["card_violation"], ["tasks/T-0001.md"])
        self.assertIn("изменения сохранены", result["error"])
        self.assertTrue(result["card_conflict"])
        self.assertEqual((self.root / "tasks" / "T-0001.md").read_text(encoding="utf-8"),
                         "hacked")
        self.assertEqual((self.root / "tasks" / "T-0002.md").read_text(encoding="utf-8"), "new")
        self.assertEqual((self.root / "plans" / "P-0001.md").read_text(encoding="utf-8"), "new")
        run = json.loads(Path(result["run_dir"], "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["card_violation"], ["tasks/T-0001.md"])
        self.assertEqual(run["card_warnings"], ["plans/P-0001.md", "tasks/T-0002.md"])

    def test_codex_run_keeps_parallel_card_changes(self):
        (self.root / "plans").mkdir()
        other_plan = self.root / "plans" / "P-0001.md"
        other_plan.write_text("original", encoding="utf-8")
        payload = json.dumps({"type": "item.completed",
                              "item": {"type": "agent_message", "text": "ok"}})
        script = ("from pathlib import Path;"
                  "Path('tasks/T-0002.md').write_text('new', encoding='utf-8');"
                  "Path('plans/P-0001.md').write_text('updated', encoding='utf-8');"
                  f"print({payload!r})")
        plan = {**self._plan(script), "route": "standard", "worker": "codex"}
        result = delegate._execute(plan)

        self.assertTrue(result["ok"], result)
        self.assertEqual((self.root / "tasks" / "T-0002.md").read_text(encoding="utf-8"), "new")
        self.assertEqual(other_plan.read_text(encoding="utf-8"), "updated")
        run = json.loads(Path(result["run_dir"], "run.json").read_text(encoding="utf-8"))
        self.assertTrue(run["ok"])
        self.assertNotIn("card_violation", run)
        self.assertEqual(run["card_warnings"], ["plans/P-0001.md", "tasks/T-0002.md"])

    def test_execute_keeps_clean_cards(self):
        result = delegate._execute(self._plan("print('ok')"))

        self.assertTrue(result["ok"])
        self.assertNotIn("card_violation", result)
        self.assertEqual((self.root / "tasks" / "T-0001.md").read_text(encoding="utf-8"),
                         "original")


if __name__ == "__main__":
    unittest.main(verbosity=2)

