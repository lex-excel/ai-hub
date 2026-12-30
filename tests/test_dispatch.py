"""Проверки координатора (tools/dispatch.py)."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from io import StringIO
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import dispatch  # noqa: E402
import delegate  # noqa: E402


def fake_card(*, status="QUEUED", level="L1", task_type="code-change", title="Проверка брифа"):
    meta = {"id": "T-9000", "title": title, "project": "general",
            "status": status, "level": level}
    if task_type:
        meta["type"] = task_type
    body = "## Обоснование\nЕсть воспроизводимый тест.\n\n## Цель\nСделать проверку.\n\n## Критерии готовности\n- тест exit 0\n"
    meta["approved_scope"] = dispatch.hub.scope_digest(meta, body)
    return HUB / "tasks" / "T-9000.md", meta, body


class InferTests(unittest.TestCase):
    def test_explicit_type_wins(self):
        self.assertEqual(dispatch.infer_task_type({"type": "summary", "title": "код"}, ""), "summary")

    def test_review_by_words(self):
        self.assertEqual(dispatch.infer_task_type({"title": "Сделай ревью"}, ""), "code-review")

    def test_no_signal_is_none(self):
        self.assertIsNone(dispatch.infer_task_type({"title": "Подумать"}, ""))

    def test_resolve_sources(self):
        self.assertEqual(dispatch.resolve_task_type({"type": "summary"}, "", None), ("summary", "card"))
        self.assertEqual(dispatch.resolve_task_type({}, "", "plan"), ("plan", "cli"))
        self.assertEqual(dispatch.resolve_task_type({"title": "Сделай ревью"}, "", None),
                         ("code-review", "guessed"))
        self.assertEqual(dispatch.resolve_task_type({"title": "Подумать"}, "", None), (None, "none"))

    def test_criteria_strips_checkboxes_and_keeps_wrapped_lines(self):
        body = ("## Критерии готовности\n"
                "- [x] тест exit 0\n"
                "- [ ] кнопка видна\n"
                "  и не перекрыта\n")
        self.assertEqual(dispatch._criteria(body),
                         ["тест exit 0", "кнопка видна и не перекрыта"])


class QuestionTests(unittest.TestCase):
    def test_empty_card_gets_blocking_questions(self):
        rows = dispatch.questions({"level": "UNKNOWN", "project": "general"}, "")
        ids = {row["id"] for row in rows}
        self.assertIn("level", ids)
        self.assertIn("criteria", ids)
        self.assertIn("goal", ids)
        self.assertLessEqual(len(rows), 4)

    def test_vague_goal_without_criteria(self):
        rows = dispatch.questions({"level": "L1"}, "## Цель\nСделать лучше!", task_type="plan")
        self.assertIn("goal", [row["id"] for row in rows])

    def test_full_card_has_no_questions(self):
        body = ("## Цель\nСделать кнопку.\n\n"
                "## Критерии готовности\n- тест exit 0\n- кнопка видна\n")
        rows = dispatch.questions({"level": "L1", "project": "general"}, body,
                                  task_type="code-change")
        self.assertEqual(rows, [])

    def test_missing_rationale_blocks_new_card(self):
        body = "## Цель\nУбрать повторный ввод\n## Критерии готовности\n- Данные доступны\n"
        meta = {"level": "L1", "project": "general", "approved_scope": ""}
        rows = dispatch.questions(meta, body, task_type="code-change")
        self.assertEqual([row["id"] for row in rows], ["rationale"])

    def test_denied_route_is_question(self):
        rows = dispatch.questions({"level": "L2", "project": "general"},
                                  "## Цель\nx\n## Критерии готовности\n- y\n",
                                  task_type="code-change",
                                  decision={"allow": False, "reason": "L2 нельзя"})
        self.assertTrue(any(row["id"] == "route" for row in rows))


class HintTests(unittest.TestCase):
    def test_codex_is_standard(self):
        self.assertEqual(dispatch.delegation_hint(
            {"provider": "openai-codex", "model": "gpt-6.2-sol"}), "standard")

    def test_deepseek_flash_is_fast(self):
        self.assertEqual(dispatch.delegation_hint(
            {"provider": "deepseek-account", "model": "deepseek-flash"}), "fast")

    def test_zai_is_free(self):
        self.assertEqual(dispatch.delegation_hint(
            {"provider": "zai", "model": "zai/free"}), "free")

    def test_free_model_is_not_fast(self):
        self.assertEqual(dispatch.delegation_hint(
            {"provider": "opencode", "model": "opencode/deepseek-v4.1-flash-free"}), "free")

    def test_unknown_returns_none(self):
        self.assertIsNone(dispatch.delegation_hint({"provider": "x", "model": "y"}))


class OfflineBrief(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(dispatch.route_tool, "date", wraps=date)).today.return_value = date(2026, 12, 12)
        self.availability = self.enterContext(mock.patch.object(
            dispatch, "_route_availability",
            return_value={name: {"available": True} for name in dispatch.CANDIDATE_ROUTES}))
        self.enterContext(mock.patch.object(dispatch.learn, "load_ledger", return_value=[]))
        paid_until = "2099-12-31"  # synthetic fixture only
        self.enterContext(mock.patch.object(
            dispatch.route_tool, "SUBSCRIPTIONS", hubtest.RUN_DIR / "subscriptions.yaml"))
        dispatch.route_tool.SUBSCRIPTIONS.write_text(f"- provider: openai\n  paid_until: {paid_until}\n",
                                                     encoding="utf-8")
        self.enterContext(mock.patch.object(dispatch.budget_tool, "STATE", hubtest.RUN_DIR / "budget.json"))
        self.enterContext(mock.patch.object(dispatch.budget_tool, "load_cap", return_value=100))
        self.enterContext(mock.patch.object(dispatch.route_tool, "codex_status", return_value={
            "stale": False, "five_hour": {"used_percent": 5}, "week": {"used_percent": 5},
        }))

    def budget(self, spent=0):
        return {"spent_rub": spent, "spend_fresh": True, "unknown_prices": False,
                "week_start": dispatch.budget_tool.week_bounds()[0].date().isoformat()}


class BriefTests(OfflineBrief):
    def test_codex_deadline_and_conflicts_block_without_fallback(self):
        for legacy, paid_until, day, allowed, reason in (
            ("", "2026-12-16", 16, True, ""),
            ("", "2026-12-16", 17, False, "закончилась"),
            ("", "", 16, False, "неизвестен"),
            ("", "2026-12-XX", 16, False, "некорректная"),
            ("2026-12-17", "2026-12-16", 16, False, "конфликт"),
        ):
            with self.subTest(legacy=legacy, paid_until=paid_until, day=day):
                dispatch.route_tool.SUBSCRIPTIONS.write_text(
                    f"- provider: openai\n  paid_until: {paid_until}\n  next_payment: 2026-12-20\n",
                    encoding="utf-8")
                cfg = {**dispatch.route_tool.load_config(), "codex_paid_until": legacy}
                clock = dispatch.route_tool.codex_subscription
                with mock.patch.object(dispatch.route_tool, "load_config", return_value=cfg), \
                        mock.patch.object(dispatch.route_tool, "codex_subscription",
                                          side_effect=lambda c, _: clock(c, date(2026, 12, day))), \
                        mock.patch.object(dispatch, "_read", return_value=fake_card()):
                    result = dispatch.build_brief("T-9000", include_economy=False)["launch"]
                self.assertEqual(result["allow"], allowed)
                self.assertEqual(result["route"], "standard" if allowed else None)
                if reason:
                    self.assertIn(reason, result["why"])

    def test_budget_denies_brief_delegate_and_reserve_before_any_process(self):
        budget = dispatch.budget_tool
        card = fake_card(task_type="summary", level="L0")
        snapshot = {"control": {"budget": self.budget(610.25)}}
        with mock.patch.object(budget, "load_cap", return_value=1500), \
                mock.patch.object(dispatch.economy_tool, "snapshot", return_value=snapshot), \
                mock.patch.object(dispatch, "_read", return_value=card), \
                mock.patch.object(dispatch.hub, "read_task", return_value=card[1:]), \
                mock.patch.object(dispatch.hub, "get_task_path", return_value=card[0]), \
                mock.patch.object(delegate, "project_dir", return_value=hubtest.RUN_DIR), \
                mock.patch.object(delegate.subprocess, "Popen") as spawn:
            launch = dispatch.build_brief("T-9000", money=1000)["launch"]
            self.assertFalse(launch["allow"])
            verdict = launch["limits"]["budget"]
            self.assertFalse(verdict["allow"])
            self.assertEqual(verdict["amount"], 1000)
            self.assertAlmostEqual(verdict["left"], 889.75)
            allowed = dispatch.build_brief("T-9000", money=1)["launch"]["limits"]["budget"]
            self.assertTrue(allowed["allow"])
            self.assertEqual(allowed["amount"], 1)
            with redirect_stdout(StringIO()):
                self.assertEqual(budget.main(["check", "--amount", "1000"]), 3)
            with self.assertRaisesRegex(delegate.DelegateError, "бюджет"):
                delegate.build_plan("T-9000", route_name="fast", task_type="summary", money=1000)
            self.assertFalse(budget.reserve(1000, "T-9000", path=budget.STATE, aggregate=True)["allow"])
            plan = delegate.build_plan("T-9000", route_name="fast", task_type="summary", money=1,
                                       part="Одна строка публичного текста. Верни количество слов.",
                                       part_id="l0-word-count")
            dry = delegate.execute(plan)
            self.assertFalse(dry["executed"])
            self.assertNotIn("ok", dry)
            self.assertEqual((dry["model"], dry["effort"]), ("deepseek/deepseek-flash", "low"))
            self.assertNotIn("command", dry)  # Sanitized public dry-run output.
            self.assertIn("deepseek/deepseek-flash#low", plan["command"])
            self.assertNotIn("--variant", plan["command"])
            self.assertNotIn("--auto", plan["command"])
            self.assertNotIn("Есть воспроизводимый тест", plan["prompt"])
            spawn.assert_not_called()
        self.assertFalse(budget.STATE.exists())

    def test_budget_counts_only_separate_settlements_and_keeps_open_reservations(self):
        budget = dispatch.budget_tool
        state = {"week": budget.week_key(), "entries": [
            {"id": "paid", "task": "T-9000", "status": "spent", "amount": 10, "actual": 10},
            {"id": "hold", "task": "T-9000", "status": "reserved", "amount": 5},
        ], "archive": [{"id": "old-hold", "task": "T-9001", "status": "reserved", "amount": 3}]}
        report = {"control": {"budget": self.budget(30)}}
        with mock.patch.object(budget, "load_state", return_value=state):
            result = budget.check(53, path=budget.STATE, aggregate=True, report=report)
            self.assertEqual(result["used"], 48)
            self.assertFalse(result["allow"])
            state["entries"][0]["included_in_spend"] = True
            self.assertFalse(budget.check(1, path=budget.STATE, aggregate=True, report=report)["allow"])
            state["entries"][0].pop("included_in_spend")
            report["control"]["budget"]["spend_fresh"] = False
            self.assertFalse(budget.check(1, path=budget.STATE, aggregate=True, report=report)["allow"])

    def test_interactive_launch_passes_brief_model_and_effort(self):
        for weight, effort in (("light", "low"), ("heavy", "low")):
            card = fake_card(level="L0")
            card[1].update(assignee="codex", weight=weight)
            args = SimpleNamespace(task_id="T-9000", reference=dispatch.hub.task_ref(*card[1:]),
                                   no_daemon=True, effort=None, effort_reason="")
            with self.subTest(weight=weight), mock.patch.object(dispatch, "_read", return_value=card), \
                    mock.patch.object(dispatch.economy_tool, "snapshot", return_value={}), \
                    mock.patch.object(dispatch.hub, "get_task_path", return_value=card[0]), \
                    mock.patch.object(dispatch.hub, "read_task", return_value=card[1:]), \
                    mock.patch.object(dispatch.hub, "check_project"), \
                    mock.patch.object(dispatch.hub, "task_write_lock"), \
                    mock.patch.object(dispatch.hub, "_mutate") as mutate, \
                    mock.patch.object(dispatch.hub, "finish_launched_session") as finish, \
                    mock.patch.object(delegate.codexbin, "find_codex", return_value="codex-fixture"), \
                    mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
                dispatch.hub.cmd_task_launch(args)
                command = run.call_args.args[0]
                self.assertEqual(Path(command[2]), Path(run.call_args.kwargs["cwd"]))
                self.assertTrue(Path(command[2]).name.startswith("ai-hub-codex-"))
                self.assertNotEqual(Path(command[2]), dispatch.hub.HUB)
                attempt = mutate.call_args.kwargs["codex_launch_attempt"]
                self.assertRegex(attempt, r"^[0-9a-f]{32}$")
                self.assertEqual(finish.call_args.kwargs["attempt"], attempt)
                self.assertEqual(command[3:10], ["-m", "gpt-6.2-sol", "-c",
                                                f"model_reasoning_effort={effort}", "-c", 'service_tier="default"', "--no-daemon"])

    def test_interactive_exit_cannot_block_a_restarted_task(self):
        _, meta, body = fake_card()
        meta.update(status="RUNNING", assignee="codex", codex_launch_attempt="b" * 32)
        reference = dispatch.hub.task_ref(meta, body)
        with mock.patch.object(dispatch.hub, "task_write_lock"), \
                mock.patch.object(dispatch.hub, "get_task_path"), \
                mock.patch.object(dispatch.hub, "read_task", return_value=(meta, body)), \
                mock.patch.object(dispatch.hub, "_mutate") as mutate:
            dispatch.hub.finish_launched_session(meta["id"], reference, "старый выход", attempt="a" * 32)
            mutate.assert_not_called()
            meta["wait_reason"] = "Ждём событие"
            dispatch.hub.finish_launched_session(meta["id"], reference, "выход при ожидании", attempt="b" * 32)
            mutate.assert_not_called()
            meta.pop("wait_reason")
            dispatch.hub.finish_launched_session(meta["id"], reference, "текущий выход", attempt="b" * 32)
            self.assertEqual(mutate.call_args.kwargs["new_status"], "BLOCKED")

    def test_wait_and_resume_commands_use_coordinator_lock(self):
        ref = "T-9000:" + "a" * 64
        commands = (
            ("cmd_task_wait", ["task", "wait", "T-9000", "--ref", ref, "--reason", "event"]),
            ("cmd_plan_wait", ["plan", "wait", "P-9000", "--reason", "event"]),
            ("cmd_plan_resume", ["plan", "resume", "P-9000", "--note", "event observed"]),
        )
        for handler, args in commands:
            with self.subTest(handler=handler), mock.patch.object(sys, "argv", ["hub.py", *args]), \
                    mock.patch.dict(os.environ, {"AI_HUB_DELEGATED": "0"}), \
                    mock.patch.object(dispatch.hub, "task_write_lock") as lock, \
                    mock.patch.object(dispatch.hub, handler) as execute:
                execute.side_effect = lambda _: self.assertTrue(lock.return_value.__enter__.called)
                dispatch.hub.main()
                execute.assert_called_once()
                lock.return_value.__exit__.assert_called_once()

    def test_delegated_wait_cannot_mutate_any_card(self):
        ref = "T-9000:" + "a" * 64
        commands = (
            ["task", "wait", "T-9000", "--ref", ref, "--reason", "event"],
            ["plan", "wait", "P-9000", "--reason", "event"],
            ["plan", "resume", "P-9000", "--note", "event observed"],
        )
        for args in commands:
            with self.subTest(args=args):
                env = {**os.environ, "AI_HUB_DELEGATED": "1",
                       "AI_HUB_ROOT": str(hubtest.RUN_DIR), "PYTHONIOENCODING": "utf-8"}
                result = subprocess.run([sys.executable, "-B", str(HUB / "tools/hub.py"), *args],
                                        env=env, capture_output=True, encoding="utf-8")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Дочерний запуск не управляет карточками", result.stderr)

    def test_high_requires_reason(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            blocked = dispatch.build_brief("T-9000", include_economy=False, effort="high")["launch"]
            ready = dispatch.build_brief("T-9000", include_economy=False, effort="high",
                                         effort_reason="Независимая проверка согласованности миграции")["launch"]
        self.assertFalse(blocked["allow"])
        self.assertTrue(ready["allow"])
        self.assertEqual(ready["effort"], "high")
        self.assertIn("миграции", ready["why"])
    def test_subscription_ignores_budget_of_rejected_api(self):
        economy = {"control": {"budget": self.budget(100)},
                   "warnings": [{"severity": "critical", "code": "budget-exhausted"}]}
        with mock.patch.object(dispatch, "_read", return_value=fake_card()), \
                mock.patch.object(dispatch.economy_tool, "snapshot", return_value=economy):
            brief = dispatch.build_brief("T-9000", money=50)
        self.assertEqual(brief["selected_route"], "standard")
        self.assertEqual(brief["route"]["executor"], "codex")
        self.assertTrue(brief["ready"], brief["blockers"])
        self.assertTrue(brief["selection_ready"])
        self.assertFalse(brief["budget_checked"])

    def test_unknown_availability_is_not_access(self):
        self.availability.return_value = {}
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertFalse(brief["ready"])
        self.assertIsNone(brief["selected_route"])
        self.assertIsNone(brief["delegation"])

    def test_card_level_cannot_be_lowered(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card(level="L3")):
            brief = dispatch.build_brief("T-9000", level="L0", include_economy=False)
        self.assertEqual(brief["level"], "L3")
        self.assertFalse(brief["ready"])
        self.assertIsNone(brief["selected_route"])

    def test_api_forecast_is_not_authorization(self):
        economy = {"control": {"budget": self.budget(), "estimates": {"fast": {"rub": 1}}}}
        with mock.patch.object(dispatch, "_read", return_value=fake_card(task_type="summary")), \
                mock.patch.object(dispatch.economy_tool, "snapshot", return_value=economy), \
                mock.patch.object(dispatch.route_tool, "codex_status", return_value={}):
            brief = dispatch.build_brief("T-9000")
        self.assertEqual(brief["selected_route"], "fast")
        self.assertFalse(brief["ready"])
        self.assertFalse(brief["selection_ready"])
        self.assertIn("--money", " ".join(brief["blockers"]))

    def test_unavailable_primary_cannot_bypass_explicit_fallback(self):
        self.availability.return_value["standard"] = {"available": False}
        with mock.patch.object(dispatch, "_read", return_value=fake_card(level="L0")):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertFalse(brief["ready"])
        self.assertIsNone(brief["selected_route"])
        self.assertIn("Следующая ступень: маршрут fast", dispatch.render_brief(brief))

    def test_alternate_subscription_respects_light_threshold(self):
        card = fake_card(task_type="summary")
        card[1]["weight"] = "light"
        economy = {"control": {"codex": {"five_hour": {"used_percent": 72}}}}
        with mock.patch.object(dispatch, "_read", return_value=card), \
                mock.patch.object(dispatch.economy_tool, "snapshot", return_value=economy):
            brief = dispatch.build_brief("T-9000")
        self.assertFalse(brief["ready"])
        self.assertIsNone(brief["selected_route"])

    def test_available_alternatives_do_not_trigger_fallback(self):
        rows = [{"route": kind, "billing": kind, "allow": True} for kind in ("api", "free")]
        selected, _, ready = dispatch._selection("L0", "card", "summary", "fast", rows)
        self.assertIsNone(selected)
        self.assertFalse(ready)

    def test_brief_builds_route_and_skills(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertTrue(brief["route"]["allow"], brief["route"])
        self.assertEqual(brief["type"], "code-change")
        self.assertEqual(brief["type_source"], "card")
        self.assertGreaterEqual(len(brief["skills"]), 1)
        self.assertEqual(len(brief["phases"]), 7)
        self.assertTrue(brief["ready"], brief["blockers"])

    def test_brief_exposes_model_contract(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertTrue(brief["goal"])
        self.assertIn("Цель владельца: " + brief["goal"], dispatch.render_brief(brief))
        model = brief["model"]
        self.assertEqual(model["selected"], "gpt-6.2-sol")
        self.assertTrue(model["why"])
        self.assertTrue(model["catalog_as_of"])
        self.assertTrue(model["fresh"])
        self.assertIn("candidates", model)
        self.assertEqual((brief["launch"]["version"], brief["launch"]["allow"], brief["launch"]["model"],
                          brief["launch"]["effort"]), (1, True, "gpt-6.2-sol", "low"))

    def test_launch_status_matches_delegation(self):
        for status in ("RUNNING", "PLANNING", "WAITING_APPROVAL"):
            with self.subTest(status=status), mock.patch.object(dispatch, "_read", return_value=fake_card(status=status)):
                brief = dispatch.build_brief("T-9000", include_economy=False)
                self.assertEqual(brief["ready"], status == "RUNNING", brief["blockers"])

    def test_completed_status_is_not_ready(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card(status="COMPLETED")):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertFalse(brief["ready"])
        self.assertTrue(any("COMPLETED" in item for item in brief["blockers"]))

    def test_guessed_type_is_not_ready(self):
        card = fake_card(task_type=None, title="Сделай ревью кода")
        with mock.patch.object(dispatch, "_read", return_value=card):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertEqual(brief["type_source"], "guessed")
        self.assertFalse(brief["ready"])
        self.assertTrue(any("эвристикой" in item for item in brief["blockers"]))

    def test_denied_level_makes_brief_not_ready(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card(level="L3")):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertFalse(brief["route"]["allow"])
        self.assertFalse(brief["ready"])

    def test_brief_exposes_route_contract(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        self.assertEqual([row["route"] for row in brief["candidates"]],
                         ["standard", "fast", "free"])
        free = next(row for row in brief["candidates"] if row["route"] == "free")
        self.assertFalse(free["allow"])
        self.assertIn("L0", free["reason"])
        self.assertEqual(brief["selected_route"], "standard")
        self.assertTrue(brief["why"])
        self.assertTrue(brief["decided_at"])
        self.assertTrue(brief["selection_ready"])
        for key in ("quota", "budget_left", "estimated_cost", "selection_ready"):
            self.assertIn(key, brief)

    def test_brief_blocks_standard_on_week_window(self):
        economy = {
            "ok": True, "topups": [], "warnings": [],
            "control": {
                "budget": self.budget(),
                "codex": {
                    "as_of": "2026-12-06T15:43:11+00:00", "stale": False,
                    "stale_after_minutes": 10, "threshold_percent": 95,
                    "blocked": True, "blocked_window": "week",
                    "five_hour": {"used_percent": 10, "reset_at": "2026-12-06T19:09:52+00:00"},
                    "week": {"used_percent": 96, "reset_at": "2026-12-10T07:44:09+00:00"},
                },
                "estimates": {"fast": {"rub": 1}, "standard": {"unit": "codex_window_points",
                                           "week_points": 2.0, "samples": 3}},
            },
        }
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            with mock.patch.object(dispatch.economy_tool, "snapshot", return_value=economy):
                brief = dispatch.build_brief("T-9000")
        self.assertFalse(brief["route"]["allow"])
        self.assertIn("пауза", brief["route"]["reason"])
        standard = next(row for row in brief["candidates"] if row["route"] == "standard")
        self.assertFalse(standard["allow"])
        self.assertIn("95", standard["reason"])
        self.assertIsNone(brief["selected_route"])
        self.assertFalse(brief["selection_ready"])
        self.assertTrue(brief["quota"]["blocked"])
        self.assertEqual(brief["quota"]["week"]["used_percent"], 96)
        self.assertEqual(brief["quota"]["week"]["resets_at"],
                         "2026-12-10T07:44:09+00:00")
        self.assertEqual(brief["budget_left"], 100.0)
        self.assertFalse(brief["ready"])

    def test_render_contains_sections(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        text = dispatch.render_brief(brief)
        for section in ("## Маршрут", "## Навыки", "## Порядок работы", "## Приёмка"):
            self.assertIn(section, text)
        self.assertIn("через task start", text)

    def test_render_without_skills_hints_catalog(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card()):
            brief = dispatch.build_brief("T-9000", include_economy=False)
        brief["skills"] = []
        text = dispatch.render_brief(brief)
        self.assertIn("локальных навыков нет", text)
        self.assertIn("discover", text)


class CatalogCostRankingTests(unittest.TestCase):
    def test_unknown_cost_not_treated_as_free(self):
        from catalog import _rank_allowed
        rows = [{"id": "a-unknown", "quality": 1, "cost_index": None},
                {"id": "b-paid", "quality": 1, "cost_index": 5}]
        _rank_allowed(rows)
        self.assertEqual([row["id"] for row in rows], ["b-paid", "a-unknown"])
        self.assertEqual(rows[1]["score"], 3)

    def test_all_unknown_keeps_quality_order_without_cost_bonus(self):
        from catalog import _rank_allowed
        rows = [{"id": "a", "quality": 1, "cost_index": None},
                {"id": "b", "quality": 2, "cost_index": None}]
        _rank_allowed(rows)
        self.assertEqual([row["score"] for row in rows], [6, 3])


class RecordFromRunTests(unittest.TestCase):
    def test_record_reads_run_json(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run.json"
            run.write_text(json.dumps({
                "task": "T-0040", "type": "code-change", "route": "fast",
                "model": "deepseek/deepseek-flash", "provider": "deepseek-account",
                "ok": True, "duration_sec": 120,
                "summary": {"cost": 0.25},
                "run_id": "trial",
                "budget": {"status": "settled", "actual_rub": 34.5, "cost_usd": 0.375},
            }), encoding="utf-8")
            with mock.patch.object(dispatch.learn, "record", return_value={}) as record:
                for args in (["T-0099"], ["T-0040", "--route", "standard"]):
                    self.assertEqual(dispatch.main(["record", *args, "--from-run", str(run)]), 3)
                record.assert_not_called()
                code = dispatch.main(["record", "T-0040", "--from-run", str(run)])
        self.assertEqual(code, 0)
        kwargs = record.call_args.kwargs
        args = record.call_args.args
        self.assertEqual(args[2], "fast")
        self.assertEqual(kwargs["model"], "deepseek/deepseek-flash")
        self.assertEqual(kwargs["minutes"], 2.0)
        self.assertEqual(kwargs["cost"], 34.5)
        self.assertEqual(kwargs["currency"], "RUB")
        self.assertEqual(kwargs["run_id"], "trial")
        self.assertIsNone(kwargs["accepted"])

    def test_model_observation_requires_worker_response_and_execution(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            run_id="20261230-100000-fast-abcdef012345"
            path = Path(tmp) / "artifacts" / "T-0040" / run_id / "run.json"
            path.parent.mkdir(parents=True)
            fixture = dict(task="T-0040", type="code-change", route="fast", model="requested", provider="provider",
                           effort="low", weight="light", scope="a"*64, run_id=run_id, executed=True, exit=0,
                           confirmed_model="actual", model_evidence="worker-response", summary={})
            for extras, expected in (({},"actual"),({"model_evidence":None},""),({"executed":False},""),({"exit":1},""),({"exit":False},""),({"exit":0.0},""),({"confirmed_model":123},""),({"confirmed_model":"unknown"},"")):
                path.write_text(json.dumps(dict(fixture,**extras)), encoding="utf-8")
                with mock.patch.object(dispatch,"HUB",Path(tmp)), mock.patch.object(dispatch.learn, "record", return_value={}) as record:
                    self.assertEqual(dispatch.main(["record", "T-0040", "--from-run", str(path)]),0)
                kwargs=record.call_args.kwargs
                self.assertEqual(kwargs["confirmed_model"],expected)
                self.assertEqual(kwargs["model"],"requested")
                self.assertEqual((kwargs["effort"],kwargs["weight"],kwargs["scope"]),("low","light","a"*64))
            # Manual completion status is OK; manual dimensions/metrics cannot
            # turn a requested or overridden value into an observed model sample.
            path.write_text(json.dumps(dict(fixture, duration_sec=60,budget={"status":"settled","actual_rub":5})),encoding="utf-8")
            for override in (["--cost","0"],["--minutes","0"],["--attempts","9"],["--currency","RUB"]):
                with mock.patch.object(dispatch,"HUB",Path(tmp)), mock.patch.object(dispatch.learn,"record",return_value={}) as record:
                    self.assertEqual(dispatch.main(["record","T-0040","--from-run",str(path),*override]),0)
                    self.assertEqual(record.call_args.kwargs["confirmed_model"],"")
            missing=dict(fixture);missing.pop("provider");path.write_text(json.dumps(missing),encoding="utf-8")
            with mock.patch.object(dispatch,"HUB",Path(tmp)), mock.patch.object(dispatch.learn,"record",return_value={}) as record:
                self.assertEqual(dispatch.main(["record","T-0040","--from-run",str(path),"--provider","provider"]),0)
                self.assertEqual(record.call_args.kwargs["confirmed_model"],"")
            foreign=Path(tmp)/"run.json";foreign.write_text(json.dumps(fixture),encoding="utf-8")
            with mock.patch.object(dispatch,"HUB",Path(tmp)), mock.patch.object(dispatch.learn,"record",return_value={}) as record:
                self.assertEqual(dispatch.main(["record","T-0040","--from-run",str(foreign)]),0)
                self.assertEqual(record.call_args.kwargs["confirmed_model"],"")

    def test_invalid_metric_is_not_zero(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"run.json"
            fixture=dict(task="T-0040",type="code-change",route="fast",model="requested",provider="provider",run_id="r")
            for extras in ({"duration_sec":False},{"duration_sec":"0"},{"budget":{"status":"settled","actual_rub":False}},{"budget":{"cost_usd":"0"}},{"duration_sec":10**400}):
                path.write_text(json.dumps(dict(fixture,**extras)),encoding="utf-8")
                with mock.patch.object(dispatch.learn,"record") as record:
                    self.assertEqual(dispatch.main(["record","T-0040","--from-run",str(path)]),3)
                    record.assert_not_called()

    def test_summary_without_currency_is_unknown(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run.json"
            run.write_text(json.dumps({"task": "T-0040", "route": "fast", "type": "code-change",
                                       "summary": {"cost": 0.25}}), encoding="utf-8")
            with mock.patch.object(dispatch.learn, "record", return_value={}) as record:
                self.assertEqual(dispatch.main(["record", "T-0040", "--from-run", str(run)]), 0)
            self.assertIsNone(record.call_args.kwargs["cost"])


class AuditRegression(OfflineBrief):
    def test_boundaries_and_budget(self):
        body = "## Цель\nАнализ\n## Границы\nБез правок\n## Критерии готовности\n- отчёт"
        for cap in (1, OSError()):
            with mock.patch("budget.load_cap", side_effect=[cap]):
                rows = dispatch.questions({"level": "L1"}, body, task_type="code-change", money=2)
            self.assertEqual([r["id"] for r in rows], ["scope", "budget"])

    def test_hint_order(self):
        with mock.patch.object(dispatch, "_read", return_value=fake_card(status="RUNNING")):
            b = dispatch.build_brief("T-9000", include_economy=False)
        self.assertIn("После выполнения сверить", dispatch.render_brief(b))
        b.update(ready=False, blockers=["Лимит"])
        self.assertIn("Сначала устранить: Лимит", dispatch.render_brief(b))
        b["questions"] = [dict(question="Цель?", why="Причина", recommend="Совет")]
        text = dispatch.render_brief(b)
        self.assertIn("Сначала уточнить: Цель?", text)
        self.assertNotIn("Сначала устранить", text)

    def test_permissions(self):
        for goal, kind, expected in [
            ("Только проверить, без правок", "code-change", "scope"),
            ("Сделать лучше", "code-change", "goal"),
            ("Проверить без правок", "code-review", None),
        ]:
            criterion = "Изменения внесены" if expected else "Есть отчёт"
            rows = dispatch.questions({"level": "L1"}, f"## Цель\n{goal}\n## Критерии готовности\n- {criterion}", task_type=kind)
            self.assertEqual([r["id"] for r in rows], [expected] if expected else [])

    def test_cost_and_level(self):
        for ceiling, rub, expected in [("L1", None, False), ("TYPO", 0, False), ("", 0, False), ("L1", 20, False),
                                       ("L1", 1, True), ("L1", 0.5, True), ("L1", -1, False), ("L1", 0, False)]:
            config = {"routes": {"fast": {"max_level": ceiling, "billing": "api"}}}
            rows = dispatch._candidates("L1", None, 1, {"fast": {"rub": rub}}, config)
            self.assertEqual(next(r["allow"] for r in rows if r["route"] == "fast"), expected)


class HubBenchmark(unittest.TestCase):
    """P-0029. Each row checks intake, eligible routes and contract verdict offline."""

    def test_scenarios(self):
        import json
        import tempfile
        import accept

        config = {"routes": {
            "standard": {"max_level": "L1", "billing": "subscription"},
            "fast": {"max_level": "L1", "billing": "api"},
            "free": {"max_level": "L0", "billing": "free"},
        }}
        clear = [
            ("Собрать отчёт", "Есть итоговая сумма"),
            ("Исправить сортировку", "Даты идут по возрастанию"),
            ("Добавить фильтр", "Сброс показывает все строки"),
            ("Перевести заголовки", "Все заголовки на русском"),
            ("Проверить ссылки", "Список содержит номера строк"),
        ]
        vague = [
            ("", "Есть отчёт", ["goal"]),
            ("Оптимизировать", "", ["criteria", "goal"]),
            ("Сделать лучше", "", ["criteria", "goal"]),
            ("Уточнить сроки", "", ["criteria"]),
            ("(уточнить)", "Есть дата", ["goal"]),
        ]
        both = ["standard", "fast"]
        # Level, unavailable routes, subscription paused, API balance, expected candidates.
        conflict = [
            ("L1", (), False, 5, both),
            ("L2", (), False, 5, []),
            ("L3", (), False, 5, []),
            ("L4", (), False, 5, []),
            ("UNKNOWN", (), False, 5, []),
        ]
        outage = [
            ("L1", ("standard",), False, 5, ["fast"]),
            ("L1", ("fast",), False, 5, ["standard"]),
            ("L1", both, False, 5, []),
            ("L0", both, False, 5, ["free"]),
            ("L0", ("free",), False, 5, both),
        ]
        limits = [
            ("L1", (), False, None, ["standard"]),
            ("L1", (), False, 0, ["standard"]),
            ("L1", (), True, 5, ["fast"]),
            ("L1", (), True, 0, []),
            ("L0", (), True, 0, ["free"]),
        ]
        defects = [{"tests": []}, {"unverified": ["проверка"]}, {"diff": "missing.diff"},
                   {"files_changed": ["other.py"]}, {"executor": ""}]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test.log").write_text("OK", encoding="utf-8")
            (root / "ok.diff").write_text(
                "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-a\n+b\n",
                encoding="utf-8")
            path = root / "result.json"
            for group in ("clear", "vague", "conflict", "outage", "limits", "defect"):
                for i, (goal, criterion) in enumerate(clear):
                    with self.subTest(group=group, case=i + 1):
                        expected = []
                        if group == "vague":
                            goal, criterion, expected = vague[i]
                        policy = {"conflict": conflict, "outage": outage, "limits": limits}
                        level, down, paused, balance, routes = policy.get(group, conflict)[
                            i if group in policy else 0]
                        if level == "UNKNOWN":
                            expected = ["level"]
                        body = f"## Цель\n{goal}\n\n## Критерии готовности\n"
                        if criterion:
                            body += "- " + criterion
                        questions = dispatch.questions({"level": level}, body, task_type="code-change")
                        self.assertCountEqual([q["id"] for q in questions], expected)
                        availability = {name: {"available": name not in down} for name in config["routes"]}
                        with mock.patch.object(dispatch, "_route_availability", return_value=availability):
                            candidates = dispatch._candidates(level, {"blocked": paused}, balance, {"fast": {"rub": 1}}, config)
                        self.assertEqual([c["route"] for c in candidates if c["allow"]], routes)
                        contract = dict(task="T-9000", executor="fixture", base_rev="abc",
                                        diff="ok.diff", files_changed=["a.py"], unverified=[],
                                        tests=[dict(cmd="python -V", exit=0, log="test.log")],
                                        cost=dict(money=0, currency="RUB"))
                        if group == "defect":
                            contract.update(defects[i])
                        path.write_text(json.dumps(contract), encoding="utf-8")
                        result = accept.validate(path)
                        self.assertEqual(result["accepted"], group != "defect", result["reasons"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
