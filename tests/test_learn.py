"""Проверки журнала исходов и советов по маршруту (tools/learn.py)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import learn  # noqa: E402


def entry(task: str, task_type: str, route: str, accepted: bool = True,
          cost: float = 1.0, currency: str = "USD") -> dict:
    return {
        "ts": "2026-12-04T10:00:00+00:00",
        "task": task,
        "type": task_type,
        "route": route,
        "model": "model",
        "provider": "provider",
        "cost": cost,
        "currency": currency,
        "accepted": accepted,
        "attempts": 1,
    }


class ConfigTests(unittest.TestCase):
    def test_route_for_model(self):
        cfg = {"routes": [{"name": "fast", "models": ["deepseek-flash"]},
                         {"name": "standard", "models": ["gpt-6.2-sol"]}]}
        self.assertEqual(learn.route_for_model("deepseek-flash", cfg), "fast")
        self.assertEqual(learn.route_for_model("openai/gpt-6.2-sol", cfg), "standard")
        self.assertEqual(learn.route_for_model("unknown-model", cfg), "unknown")
        self.assertEqual(learn.route_for_model("", cfg), "unknown")

    def test_infer_type(self):
        self.assertEqual(learn.infer_type({"title": "Сделай ревью кода"}, ""), "code-review")
        self.assertEqual(learn.infer_type({"title": "План миграции"}, ""), "plan")
        self.assertEqual(learn.infer_type({"title": "Сводка по звонку"}, ""), "summary")
        self.assertEqual(learn.infer_type({"title": "SQL по складу"}, ""), "data-query")
        self.assertEqual(learn.infer_type({"title": "Поправить кнопку"}, ""), "code-change")
        self.assertEqual(learn.infer_type({"type": "summary"}, ""), "summary")

    def test_free_model_is_not_fast(self):
        self.assertEqual(learn.route_for_model("opencode/deepseek-v4.1-flash-free"), "free")
        self.assertEqual(learn.route_for_model("deepseek/deepseek-v4.1-flash"), "fast")
        self.assertEqual(learn.route_for_model("openai/gpt-5-mini"), "standard")
        self.assertEqual(learn.route_for_model("claude-sonnet-5"), "unknown")


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Path(self.tmp.name) / "learning.jsonl"

    def test_same_run_updates_verdict_without_double_cost(self):
        details = dict(model="fixture", cost=1.25, currency="USD", run_id="run-x", ledger=self.ledger)
        learn.record("T-0001", "code-change", "fast", **details)
        learn.record("T-0001", "code-change", "fast", accepted=True, **details)
        learn.record("T-0001", "code-change", "fast", **details)
        rows = learn.load_ledger(self.ledger)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["accepted"])
        self.assertEqual(learn.aggregate(rows)[0]["cost_per_success"], 1.25)

    def test_rewriting_first_run_preserves_attempt_order(self):
        a = dict(run_id="a", cost=5, currency="USD", ledger=self.ledger)
        b = dict(run_id="b", cost=3, currency="USD", ledger=self.ledger)
        learn.record("T-0001", "plan", "fast", accepted=False, **a)
        learn.record("T-0001", "plan", "fast", accepted=True, **b)
        learn.record("T-0001", "plan", "fast", accepted=False, **a)
        rows = learn.load_ledger(self.ledger)
        self.assertEqual([r["run_id"] for r in rows], ["a", "b"])
        scored = learn.aggregate(rows)[0]
        self.assertEqual((scored["cost_per_success"], scored["first_pass_rate"], scored["avg_attempts"]), (8, 0, 2))

    def test_accepting_existing_run_retains_previous_attempt_count(self):
        opts = dict(run_id="run", cost=5, currency="USD", ledger=self.ledger)
        learn.record("T-0001", "plan", "fast", attempts=3, **opts)
        learn.record("T-0001", "plan", "fast", accepted=True, **opts)
        row = learn.aggregate(learn.load_ledger(self.ledger))[0]
        self.assertEqual((row["avg_attempts"], row["first_pass_rate"]), (3, 0))

    def test_record_and_load(self):
        learn.record("T-0001", "code-change", "fast", model="deepseek-flash",
                     cost=0.5, currency="USD", accepted=True, ledger=self.ledger)
        entries = learn.load_ledger(self.ledger)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["route"], "fast")
        self.assertTrue(entries[0]["accepted"])

    def test_known_cost_of_unreviewed_run_is_not_dropped_before_final_verdict(self):
        unknown = dict(entry("T-1", "plan", "fast", accepted=None, cost=5), run_id="attempt-1")
        ok = dict(entry("T-1", "plan", "fast", accepted=True, cost=3), run_id="attempt-2")
        comparable = learn.aggregate([unknown, ok])[0]
        self.assertEqual(comparable["first_pass_rate"], 0)
        self.assertEqual(comparable["avg_attempts"], 2)
        self.assertEqual(comparable["cost_per_success"], 8)
        self.assertEqual(learn.aggregate([ok, unknown]), [])

    def test_retry(self):
        failed = entry("T-1", "plan", "fast", False, 2)
        failed["minutes"] = 2
        ok = dict(failed, accepted=True, cost=3, minutes=3)
        result = learn.aggregate([failed, ok, ok])[0]
        self.assertEqual((result["first_pass_rate"], result["median_minutes"]), (0, 5))
        self.assertEqual((result["n"], result["avg_attempts"], result["cost_per_success"]), (1, 2, 5))

    def test_pending_and_unknown(self):
        pending = learn.record("T-0001", "plan", "fast", ledger=self.ledger)
        self.assertIsNone(pending["cost"])
        self.assertEqual(learn.aggregate([pending]), [])
        row = dict(pending, accepted=True)
        self.assertEqual(learn.aggregate([row, row])[0]["n"], 1)
        self.assertIsNone(learn.aggregate([row])[0]["cost_per_success"])
        free = dict(row, cost=0, currency="RUB")
        self.assertEqual(learn.aggregate([free])[0]["cost_per_success"], 0)
        mixed = [free, dict(row, task="T-0002", cost=1, currency="USD")]
        self.assertIsNone(learn.aggregate(mixed)[0]["cost_per_success"])

    def test_record_rejects_bad_task(self):
        with self.assertRaises(learn.LearnError):
            learn.record("task", "code-change", "fast", ledger=self.ledger)

    def test_record_rejects_empty_route(self):
        with self.assertRaises(learn.LearnError):
            learn.record("T-0001", "code-change", "", ledger=self.ledger)


class AggregateTests(unittest.TestCase):
    def test_wilson_range(self):
        self.assertGreaterEqual(learn.wilson_lower(0, 1), 0.0)
        self.assertLessEqual(learn.wilson_lower(1, 1), 1.0)
        self.assertGreater(learn.wilson_lower(4, 4), learn.wilson_lower(3, 4))

    def test_aggregate(self):
        rows = learn.aggregate([entry("T-1", "code-change", "fast", True, 1),
                                entry("T-2", "code-change", "fast", False, 1)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["n"], 2)
        self.assertEqual(rows[0]["accepted"], 1)
        self.assertEqual(rows[0]["success_rate"], 0.5)
        self.assertEqual(rows[0]["cost_per_success"], 2.0)

    def test_zero_cost_has_no_cost_per_success(self):
        rows = learn.aggregate([entry("T-1", "code-change", "standard", True, 0, "")])
        self.assertIsNone(rows[0]["cost_per_success"])


class AdviseTests(unittest.TestCase):
    def test_advise_recommends_more_reliable(self):
        entries = [entry(f"T-{i}", "code-change", "fast", i < 3, 0.1) for i in range(4)]
        entries += [entry(f"T-{i}", "code-change", "standard", True, 0.5) for i in range(4, 8)]
        result = learn.advise("code-change", entries, min_samples=3,
                              config={"min_samples": 3})
        self.assertEqual(result["recommended"], "standard")
        self.assertIn(result["confidence"], ("medium", "high"))

    def test_mixed_is_not_a_route_recommendation(self):
        rows = [entry(f"T-{i}", "summary", "mixed") for i in range(4)]
        self.assertIsNone(learn.advise("summary", rows, config={"min_samples": 3})["recommended"])

    def test_too_few_samples(self):
        result = learn.advise("code-change", [entry("T-1", "code-change", "fast")],
                              min_samples=3, config={"min_samples": 3})
        self.assertIsNone(result["recommended"])

    def test_advice_excludes_denied_unknown_and_never_accepted_routes(self):
        rows = [entry(f"T-{i}", "summary", route, route != "broken")
                for route in ("blocked", "unknown", "broken", "fast") for i in range(4)]
        for allowed, expected in [({"fast", "broken", "unknown"}, "fast"), (set(), None),
                                  ({"broken", "unknown"}, None)]:
            result = learn.advise("summary", rows, config={"min_samples": 3}, allowed_routes=allowed)
            self.assertEqual(result["recommended"], expected)
            self.assertEqual(result["alternatives"], [])

    def test_unknown_type(self):
        result = learn.advise("unknown", [], config={"min_samples": 3})
        self.assertIsNone(result["recommended"])


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tasks = self.root / "tasks"
        self.tasks.mkdir()
        (self.tasks / "T-0001-test.md").write_text(
            "---\nid: T-0001\ntitle: Ревью кода\nstatus: COMPLETED\ntype: code-review\n---\n",
            encoding="utf-8")
        (self.tasks / "T-0002-test.md").write_text(
            "---\nid: T-0002\ntitle: Правка\nstatus: FAILED\ntype: code-change\n---\n",
            encoding="utf-8")
        (self.tasks / "T-0004-test.md").write_text(
            "---\nid: T-0004\ntitle: Старая карточка без типа\nstatus: COMPLETED\n---\n",
            encoding="utf-8")
        self.spend = self.root / "spend.json"
        self.spend.write_text(json.dumps({"tasks": {
            "T-0001": {"status": "COMPLETED", "money": {"USD": 0.4},
                       "by_api": [{"api": "deepseek-account", "model": "deepseek-flash"}]},
            "T-0002": {"status": "FAILED", "money": {"USD": 0.2},
                       "by_api": [{"api": "openai-codex", "model": "gpt-6.2-sol"}]},
            "T-0003": {"status": "RUNNING", "money": {"USD": 9},
                       "by_api": [{"api": "x", "model": "y"}]},
            "T-0004": {"status": "COMPLETED", "money": {"USD": 0.1},
                       "by_api": [{"api": "deepseek-account", "model": "deepseek-flash"}]},
        }}), encoding="utf-8")
        self.ledger = self.root / "learning.jsonl"

    def test_sync(self):
        result = learn.sync(spend_path=self.spend, tasks_dir=self.tasks, ledger=self.ledger,
                            config={"min_samples": 3, "routes": [
                                {"name": "fast", "models": ["deepseek-flash"]},
                                {"name": "standard", "models": ["gpt-"]},
                            ]})
        self.assertEqual(result["added"], 2)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["skipped_no_type"], 1)
        rows = learn.load_ledger(self.ledger)
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["task"] for row in rows}, {"T-0001", "T-0002"})
        routes = {row["task"]: row["route"] for row in rows}
        confirmed = next(row for row in rows if row["task"] == "T-0001")
        self.assertIsNone(confirmed["attempts"])
        self.assertIsNone(learn.aggregate([confirmed])[0]["first_pass_rate"])
        self.assertEqual(routes["T-0001"], "fast")
        self.assertEqual(routes["T-0002"], "standard")
        self.assertFalse(next(row for row in rows if row["task"] == "T-0002")["accepted"])

    def test_sync_does_not_assign_multi_model_work_to_first_model(self):
        report = json.loads(self.spend.read_text(encoding="utf-8"))
        report["tasks"]["T-0001"]["list"] = [{"model": "gpt-6.2-sol"}]
        report["tasks"]["T-0001"]["sessions"] = 2
        self.spend.write_text(json.dumps(report), encoding="utf-8")
        learn.sync(spend_path=self.spend, tasks_dir=self.tasks, ledger=self.ledger,
                   config={"min_samples": 3, "routes": []})
        row = next(r for r in learn.load_ledger(self.ledger) if r["task"] == "T-0001")
        self.assertEqual((row["route"], row["model"], row["sessions_observed"]), ("mixed", "", 2))
        self.assertIsNone(row["attempts"])

    def test_sync_does_not_guess_type(self):
        result = learn.sync(spend_path=self.spend, tasks_dir=self.tasks, ledger=self.ledger,
                            config={"min_samples": 3, "routes": []})
        self.assertEqual(result["skipped_no_type"], 1)
        rows = learn.load_ledger(self.ledger)
        self.assertNotIn("T-0004", {row["task"] for row in rows})

    def test_sync_current_card_status_is_authoritative(self):
        path = self.tasks / "T-0001-test.md"
        path.write_text(path.read_text(encoding="utf-8").replace("status: COMPLETED", "status: FAILED"), encoding="utf-8")
        learn.sync(spend_path=self.spend, tasks_dir=self.tasks, ledger=self.ledger)
        row = next(r for r in learn.load_ledger(self.ledger) if r["task"] == "T-0001")
        self.assertFalse(row["accepted"])

    def test_sync_reopen_reclose_retains_manual_and_run_evidence(self):
        kwargs = dict(spend_path=self.spend, tasks_dir=self.tasks, ledger=self.ledger)
        path = self.tasks / "T-0001-test.md"
        closed = path.read_text(encoding="utf-8")
        manual = learn.record("T-0001", "code-review", "standard", accepted=True, ledger=self.ledger)
        run = learn.record("T-0001", "code-review", "fast", run_id="fixture-run", ledger=self.ledger)
        learn.sync(**kwargs)
        path.write_text(closed.replace("status: COMPLETED", "status: RUNNING"), encoding="utf-8")
        learn.sync(**kwargs)  # Spend still claims COMPLETED.
        rows = learn.load_ledger(self.ledger)
        self.assertIn(manual, rows)
        self.assertIn(run, rows)
        self.assertFalse(any(r["task"] == "T-0001" and r.get("source") == "spend-sync" for r in rows))
        path.write_text(closed, encoding="utf-8")
        learn.sync(**kwargs)
        rows = learn.load_ledger(self.ledger)
        self.assertEqual([r["accepted"] for r in rows if r["task"] == "T-0001" and r.get("source") == "spend-sync"], [True])
        learn.sync(**kwargs)
        self.assertEqual(learn.load_ledger(self.ledger), rows)

    def test_sync_missing_spend_or_card_invalidates_derived_verdict(self):
        kwargs = dict(spend_path=self.spend, tasks_dir=self.tasks, ledger=self.ledger)
        learn.sync(**kwargs)
        report = json.loads(self.spend.read_text(encoding="utf-8"))
        del report["tasks"]["T-0001"]
        self.spend.write_text(json.dumps(report), encoding="utf-8")
        (self.tasks / "T-0002-test.md").unlink()
        learn.sync(**kwargs)
        self.assertEqual(learn.load_ledger(self.ledger), [])

    def test_sync_is_idempotent(self):
        kwargs = dict(spend_path=self.spend, tasks_dir=self.tasks, ledger=self.ledger,
                      config={"min_samples": 3, "routes": []})
        learn.sync(**kwargs)
        learn.sync(**kwargs)
        self.assertEqual(len(learn.load_ledger(self.ledger)), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
