"""Проверки кондуктора (tools/dispatch.py)."""

from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import dispatch  # noqa: E402


def fake_card(*, status="QUEUED", level="L1", task_type="code-change", title="Проверка брифа"):
    meta = {"id": "T-9000", "title": title, "project": "general",
            "status": status, "level": level}
    if task_type:
        meta["type"] = task_type
    body = "## Цель\nСделать проверку.\n\n## Критерии готовности\n- тест exit 0\n"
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
            return_value={name: {"available": True} for name in (*dispatch.CANDIDATE_ROUTES, "polza-sol")}))
        self.enterContext(mock.patch.object(dispatch.learn, "load_ledger", return_value=[]))


class BriefTests(OfflineBrief):
    def test_subscription_ignores_budget_of_rejected_api(self):
        economy = {"control": {"budget": {"left_rub": 0}, "codex": {"week": {"used_percent": 5}}},
                   "warnings": [{"severity": "critical", "code": "budget-exhausted"}]}
        with mock.patch.object(dispatch, "_read", return_value=fake_card(task_type="summary")), \
                mock.patch.object(dispatch.economy_tool, "snapshot", return_value=economy), \
                mock.patch("budget.load_cap", side_effect=AssertionError("API budget accessed")):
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
        economy = {"control": {"budget": {"left_rub": 100}, "estimates": {"fast": {"rub": 1}}}}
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
        self.assertIn("polza-sol", dispatch.render_brief(brief))

    def test_alternate_subscription_respects_light_threshold(self):
        card = fake_card(task_type="summary")
        card[1]["weight"] = "light"
        economy = {"control": {"codex": {"five_hour": {"used_percent": 72}}}}
        with mock.patch.object(dispatch, "_read", return_value=card), \
                mock.patch.object(dispatch.economy_tool, "snapshot", return_value=economy):
            brief = dispatch.build_brief("T-9000")
        self.assertFalse(brief["ready"])
        self.assertIsNone(brief["selected_route"])

    def test_fallback_order_uses_billing_priority(self):
        rows = [{"route": kind, "billing": kind, "allow": True} for kind in ("api", "free")]
        for priority in (["free", "api"], ["api", "free"]):
            selected, _, _ = dispatch._selection("L0", "card", "summary", None, rows, priority=priority)
            self.assertEqual(selected, priority[0])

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
                         ["standard", "fast", "free", "polza-sol"])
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
                "budget": {"left_rub": 100.0},
                "codex": {
                    "as_of": "2026-12-06T15:43:11+00:00", "stale": True,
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
        self.assertEqual(kwargs["cost"], 0.25)
        self.assertIsNone(kwargs["accepted"])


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
