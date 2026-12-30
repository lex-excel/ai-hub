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
                              config={"min_samples": 3}, allowed_routes={"fast", "standard"})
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

    def test_advice_without_verified_eligibility_or_unknown_route(self):
        rows = [entry(f"T-{i}", "summary", route) for route in ("fast", "invented") for i in range(4)]
        self.assertIsNone(learn.advise("summary", rows, config={"min_samples": 3})["recommended"])
        result = learn.advise("summary", rows, config={"min_samples": 3}, allowed_routes={"invented"})
        self.assertIsNone(result["recommended"])
        result = learn.advise("summary", rows, config={"min_samples": 3}, allowed_routes={"fast", "invented"})
        self.assertEqual(result["recommended"], "fast")
        self.assertEqual(result["alternatives"], [])

    def test_standalone_cli_never_recommends_without_task_eligibility(self):
        import contextlib, io, json
        from unittest.mock import patch
        import dispatch
        rows = [entry(f"T-{i}", "summary", "fast") for i in range(4)]
        for main in (learn.main, dispatch.main):
            buf = io.StringIO()
            with patch.object(learn, "load_ledger", return_value=rows), contextlib.redirect_stdout(buf):
                self.assertEqual(main(["advise", "--type", "summary", "--json"]), 0)
            self.assertIsNone(json.loads(buf.getvalue())["recommended"])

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



class ModelEvidenceTests(unittest.TestCase):
    def sample(self, task, model="m1", effort="low", weight="light", accepted=True, run=None):
        return dict(entry(task, "code-change", "standard", accepted, 1), source="delegate-run",
                    run_id=run or task+"-run", confirmed_model=model, requested_effort=effort,
                    weight=weight, scope="a"*64, minutes=5)

    def card(self, weight="light", status="COMPLETED", scope="a"*64):
        return dict(status=status, type="code-change", weight=weight, approved_scope=scope)

    def test_comparable_requires_distinct_variants_and_weight(self):
        rows = [self.sample(f"T-{i:04}", model="m1" if i < 4 else "m2") for i in range(8)]
        cards = {r["task"]: self.card() for r in rows}
        out = learn.model_statistics(rows, cards)
        self.assertEqual(len(out["rows"]), 2)
        self.assertTrue(all(r["comparison_ready"] and r["n"] == 4 and r["median_minutes"] == 5 for r in out["rows"]))
        self.assertFalse(learn.model_statistics(rows[:4], cards)["rows"][0]["comparison_ready"])
        rows[-1]["weight"] = "heavy"; cards[rows[-1]["task"]] = self.card("heavy")
        self.assertFalse(any(r["comparison_ready"] for r in learn.model_statistics(rows, cards)["rows"]))
        self.assertTrue(out["advisory_only"])

    def test_no_requested_model_as_confirmed_and_no_mixed_handoff(self):
        a = self.sample("T-1000"); b = self.sample("T-1001"); b.pop("confirmed_model")
        c = self.sample("T-1002"); d = self.sample("T-1002", "m2", run="next")
        cards = {r["task"]: self.card() for r in (a,b,c,d)}
        out=learn.model_statistics([a,b,c,d], cards)
        self.assertEqual([r["n"] for r in out["rows"]],[1]);self.assertEqual(out["excluded_tasks"],{"unconfirmed_model_effort_or_scope":1,"mixed_run":1})
        self.assertFalse(out["rows"][0]["comparison_ready"])

    def test_reopen_scope_and_spend_mixed_and_duplicate_never_count(self):
        rows=[self.sample(f"T-{i:04}") for i in range(5)]
        cards={r["task"]:self.card() for r in rows}
        cards[rows[0]["task"]]=self.card(status="RUNNING")
        cards[rows[1]["task"]]=self.card(scope="b"*64)
        rows.append(dict(rows[2], source="spend-sync", route="mixed", run_id=None))
        rows.append(dict(rows[3]))
        self.assertEqual(learn.model_statistics(rows,cards)["rows"][0]["n"],1)

    def test_pending_last_run_and_bad_metrics_are_unknown(self):
        a=self.sample("T-1000"); b=self.sample("T-1000",accepted=None,run="next")
        c=self.sample("T-1001"); c.update(cost=-1,minutes=float("nan"),attempts=None)
        cards={"T-1000":self.card(),"T-1001":self.card()}
        out=learn.model_statistics([a,b,c],cards)
        self.assertEqual(out["rows"][0]["n"],1)
        self.assertIsNone(out["rows"][0]["cost_per_success"])
        self.assertIsNone(out["rows"][0]["median_minutes"])
        self.assertIsNone(out["rows"][0]["first_pass_rate"])
        with self.assertRaises(learn.LearnError):learn.model_statistics([c],cards,min_samples=2)

    def test_current_cards_require_exact_approved_scope_and_unique_identity(self):
        import hub
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"T-1000-demo.md"
            body="## Цель\nДемонстрация\n"
            meta={"id":"T-1000","status":"COMPLETED","type":"code-change","weight":"light","scope_version":"2","title":"Demo","project":"demo","level":"L0"}
            meta["approved_scope"]=hub.scope_digest(meta,body)
            raw="---\n"+"\n".join(f"{k}: {v}" for k,v in meta.items())+"\n---\n"+body
            p.write_text(raw,encoding="utf-8")
            self.assertIn("T-1000",learn.current_model_cards(Path(t)))
            p.write_text(raw.replace("Демонстрация","Изменённая цель"),encoding="utf-8")
            self.assertNotIn("T-1000",learn.current_model_cards(Path(t)))
            p.write_text(raw,encoding="utf-8")
            (Path(t)/"T-1000-other.md").write_text(raw,encoding="utf-8")
            self.assertNotIn("T-1000",learn.current_model_cards(Path(t)))

    def test_unknown_literals_and_numeric_overflow_are_not_evidence(self):
        a=self.sample("T-1000",model="unknown"); b=self.sample("T-1001"); b["provider"]="unknown"
        c=self.sample("T-1002"); c.update(cost=10**400,minutes=10**400)
        cards={r["task"]:self.card() for r in (a,b,c)}
        rows=learn.model_statistics([a,b,c],cards)["rows"]
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]["n"],1)
        self.assertIsNone(rows[0]["cost_per_success"]);self.assertIsNone(rows[0]["median_minutes"])
        self.assertIsNone(learn.aggregate([dict(c,model="model")])[0]["cost_per_success"])

    def test_large_attempt_count_and_median_are_finite(self):
        a=self.sample("T-1000"); b=self.sample("T-1001")
        a.update(attempts=10**400,minutes=1e308); b.update(attempts=1,minutes=1e308)
        result=learn.model_statistics([a,b],{r["task"]:self.card() for r in (a,b)})
        row=result["rows"][0]
        self.assertEqual(row["median_minutes"],1e308)
        self.assertEqual(row["known_attempt_count_tasks"],1)
        self.assertEqual(row["avg_attempts"],1)
        json.dumps(result,allow_nan=False)

    def test_confirmed_run_provider_route_and_requested_model_are_immutable(self):
        with tempfile.TemporaryDirectory() as t:
            ledger=Path(t)/"ledger.jsonl"
            opts=dict(run_id="r",ledger=ledger,source="delegate-run",model="requested",provider="provider1",confirmed_model="actual",effort="low",weight="light",scope="a"*64,evidence_checked=True,minutes=4)
            learn.record("T-1000","code-change","standard",**opts)
            for changes in ({"provider":"provider2"},{"model":"other"},{"minutes":5}):
                with self.assertRaises(learn.LearnError):learn.record("T-1000","code-change","standard",accepted=True,**dict(opts,**changes))
            with self.assertRaises(learn.LearnError):learn.record("T-1000","code-change","fast",accepted=True,**opts)
            with self.assertRaises(learn.LearnError):learn.record("T-1000","summary","standard",accepted=True,**opts)
            row=learn.record("T-1000","code-change","standard",accepted=True,**opts)
            self.assertTrue(row["accepted"]);self.assertEqual(row["provider"],"provider1")

    def test_no_credential_shaped_model_metadata(self):
        synthetic="sk-"+"Z9"*20
        self.assertFalse(learn.known_identifier(synthetic))
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(learn.LearnError):learn.record("T-1000","code-change","standard",model=synthetic,ledger=Path(t)/"ledger.jsonl")

    def test_record_attestation_metadata_survives_reacceptance(self):
        with tempfile.TemporaryDirectory() as t:
            ledger=Path(t)/"ledger.jsonl"; opts=dict(run_id="r",ledger=ledger,source="delegate-run")
            learn.record("T-1000","code-change","standard",confirmed_model="actual",effort="low",weight="light",scope="a"*64,minutes=3,**opts)
            row=learn.record("T-1000","code-change","standard",accepted=True,**opts)
            self.assertEqual((row["confirmed_model"],row["requested_effort"],row["minutes"]),("actual","low",3))
            with self.assertRaises(learn.LearnError):learn.record("T-1000","code-change","standard",confirmed_model="different",**opts)
            with self.assertRaises(learn.LearnError):learn.record("T-1000","code-change","standard",accepted=True,evidence_checked=True,**opts)
            with self.assertRaises(learn.LearnError):learn.record("T-1000","code-change","standard",cost=False,**opts)
            with self.assertRaises(learn.LearnError):learn.record("T-1000","code-change","standard",confirmed_model="fake",ledger=ledger)

class WeeklyScorecardTests(unittest.TestCase):
    def setUp(self):
        from datetime import datetime, timedelta
        from budget import MSK
        self.now = datetime(2026, 12, 30, 12, tzinfo=MSK)
        self.scope = "a" * 64
        self.cards = {f"T-{i:04}": {"status": ("COMPLETED" if i <= 5 else "FAILED"),
                                    "ended_at": self.now - timedelta(hours=1),
                                    "agreed_at": self.now - timedelta(hours=3),
                                    "scope": self.scope} for i in range(1, 11)}
        self.run = {"task": "T-0001", "source": "delegate-run", "run_id": "run-one",
                    "ts": (self.now - timedelta(hours=2)).isoformat(),
                    "scope": self.scope, "accepted": True, "cost": 2.5,
                    "currency": "USD", "attempts": 1, "minutes": 12}

    def test_five_of_ten_current_only(self):
        from datetime import timedelta
        self.cards["T-0011"] = {"status": "RUNNING", "ended_at": self.now, "scope": self.scope}
        self.cards["T-0012"] = {"status": "COMPLETED", "ended_at": self.now - timedelta(days=7), "scope": self.scope}
        self.cards["T-0013"] = {"status": "COMPLETED", "ended_at": self.now + timedelta(hours=1), "scope": self.scope}
        result = learn.weekly_scorecard([self.run, dict(self.run)], self.cards, moment=self.now)
        self.assertEqual((result["accepted"], result["failed"], result["terminal"]), (5, 5, 10))
        self.assertEqual(result["acceptance_rate"], .5)
        self.assertEqual(result["week_start"], "2026-12-28")
        self.assertEqual(result["week_end_exclusive"], "2027-01-04")
        self.assertEqual(result["accepted_metrics"]["minutes"], {"known_tasks": 1, "unknown_tasks": 4, "median": 12})
        self.assertEqual(result["accepted_metrics"]["api_cost"]["by_currency"]["USD"]["total"], 2.5)
        self.assertFalse(result["automatic_action"])

    def test_empty_and_unknown_cost_are_not_zero(self):
        result = learn.weekly_scorecard([], {}, moment=self.now, ledger_available=False)
        self.assertIsNone(result["acceptance_rate"])
        self.assertIsNone(result["accepted_metrics"]["minutes"]["median"])
        self.assertFalse(result["ledger_available"])
        self.assertEqual(result["accepted_metrics"]["api_cost"]["by_currency"], {})

    def test_conflicting_or_stale_metrics_rejected(self):
        from datetime import timedelta
        for rows in (
            [self.run, {**self.run, "cost": 1}],
            [self.run, {**self.run, "task": "T-0002"}],
            [{**self.run, "ts": (self.now - timedelta(days=1)).isoformat()}],
            [{**self.run, "accepted": None}],
            [{**self.run, "scope": "b" * 64}],
            [{**self.run, "source": "spend-sync"}],
        ):
            result = learn.weekly_scorecard(rows, self.cards, moment=self.now)
            self.assertEqual(result["accepted_metrics"]["minutes"]["known_tasks"], 0)
            self.assertEqual(result["accepted_metrics"]["api_cost"]["known_tasks"], 0)
            self.assertEqual(result["accepted"], 5)

    def test_missing_invalid_metrics_and_currency_unknown(self):
        bad = {**self.run, "minutes": float("nan"), "attempts": True, "cost": 0, "currency": ""}
        result = learn.weekly_scorecard([bad], self.cards, moment=self.now)
        self.assertIsNone(result["accepted_metrics"]["minutes"]["median"])
        self.assertIsNone(result["accepted_metrics"]["attempts"]["median"])
        self.assertEqual(result["accepted_metrics"]["api_cost"]["known_tasks"], 0)

    def test_card_reader_excludes_reopened_duplicate_and_unconfirmed(self):
        from hub import scope_digest
        from hubio import format_card
        from datetime import timedelta
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def make(task, status, history, suffix=""):
                meta = {"id": task, "status": status, "scope_version": "2", "type": "summary"}
                body = "## Цель\nSynthetic\n## История\n" + history + "\n"
                meta["approved_scope"] = scope_digest(meta, body)
                (root / (task + suffix + ".md")).write_text(format_card(meta, body), encoding="utf-8")
            # History generated in canonical local host wall time.
            stamp = (self.now - timedelta(hours=1)).astimezone().strftime("%Y-%m-%d %H:%M")
            previous = (self.now - timedelta(hours=2)).astimezone().strftime("%Y-%m-%d %H:%M")
            history = f"- {previous} — постановка согласована — fixture (tester)\n- {stamp} — завершена — критерии готовности сверены (tester)"
            make("T-0001", "COMPLETED", history)
            make("T-0002", "RUNNING", history)
            make("T-0003", "COMPLETED", history)
            make("T-0003", "COMPLETED", history, "-dup")
            make("T-0004", "COMPLETED", f"- {stamp} — завершена (tester)")
            make("T-0005", "FAILED", f"- {stamp} — завершена с ошибкой — fixture (tester)")
            cards, excluded = learn.current_outcome_cards(root)
            result = learn.weekly_scorecard([], cards, moment=self.now, excluded=excluded)
            self.assertEqual((result["accepted"], result["failed"]), (1, 1))
            self.assertEqual(result["excluded"]["ambiguous_card"], 1)
            self.assertEqual(result["excluded"]["missing_terminal_history"], 1)
            self.assertNotIn("Synthetic", json.dumps(result))
            self.assertNotIn("tester", json.dumps(result))
            self.assertNotIn("T-0001", json.dumps(result))


if __name__ == "__main__":
    unittest.main(verbosity=2)
