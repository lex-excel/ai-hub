"""Проверки сборщика расходов (tools/spend.py): отсечка --since."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import spend  # noqa: E402


def epoch(text: str) -> int:
    """Наивное время трактуем как локальное — так же, как --since в CLI."""
    return int(datetime.fromisoformat(text).astimezone().timestamp())


def snapshot(inp: int, out: int) -> dict:
    return {"record": {
        "rows": {
            "tokenUsage": {"val": {"totals": {
                "uncachedInputTokens": inp,
                "cacheReadTokens": 0,
                "outputTokens": out,
            }}},
            "modelSelection": {"val": {"lastUsed": {
                "provider": "deepseek-account",
                "model": "deepseek-chat",
            }}},
            "title": {"val": "T-0135 тестовая сессия"},
        },
        "identity": {"cwd": "C:/Work/AI-Hub", "createdAt": "2026-12-01T10:00:00Z"},
    }}


class ConfirmedLocalTests(unittest.TestCase):
    def test_only_owner_confirmed_ollama_session_is_nonbillable(self):
        base = {"source": "dsh", "api": "ollama", "billing": "other", "model": "qwen3:4b"}
        local = dict(base, id="confirmed")
        other = dict(base, id="different")
        remote = dict(base, id="confirmed", api="other")
        spend.attribute_entries([local, other, remote], {}, {}, {"confirmed"})
        self.assertEqual(local["billing"], "free")
        self.assertFalse(local["unpriced"])
        self.assertTrue(other["unpriced"])
        self.assertTrue(remote["unpriced"])


class ProjectAttributionTests(unittest.TestCase):
    def test_card_precedes_folder_after_explicit_link(self):
        entry = {"id": "linked", "task": "T-0001", "project": "AI-Hub",
                 "api": "codex", "billing": "plan"}
        spend.attribute_entries([entry], {"linked": "T-0002"}, {})
        cards = {"T-0001": {"project": "ai-hub"}, "T-0002": {"project": "Demo"}}
        self.assertEqual(spend.entry_project(entry, cards), "demo")

    def test_fallback_only_maps_confirmed_aliases(self):
        for folder, project in [("AI-Hub", "ai-hub"), ("demo_test", "demo_test"),
                                ("EXAMPLE", "example"), ("some_folder", "some_folder"),
                                ("repo", "repo"), ("", "без проекта")]:
            with self.subTest(folder=folder):
                self.assertEqual(spend.entry_project({"project": folder, "task": "T-9999"}, {}), project)

    def test_pipeline_reallocates_api_and_codex_without_changing_totals(self):
        base = {"at": epoch("2026-12-11T10:00:00"), "label": "API", "api": "deepseek",
                "billing": "api", "money": 1.25, "currency": "USD", "task": "T-0002",
                "project": "AI-Hub", "tokens_in": 10, "tokens_out": 0, "cache_read": 0}
        entries = [base, dict(base, api="codex", label="Codex", billing="plan", money=None,
                              currency=None, codex_week=7.5),
                   dict(base, money=2.75, task=None, project="example")]
        cards = {"T-0002": {"project": "demo", "status": "COMPLETED"}}
        old = spend.aggregate_entries(entries, {})
        new = spend.aggregate_entries(entries, cards)
        self.assertEqual(old["totals"], new["totals"])
        self.assertEqual(old["by_day"], new["by_day"])
        rows = {row["project"]: row for row in new["by_project"]}
        self.assertEqual(set(rows), {"demo", "example"})
        self.assertEqual(rows["demo"]["money"], {"USD": 1.25})
        self.assertEqual(rows["demo"]["codex_week"], 7.5)
        self.assertEqual(rows["example"]["money"], {"USD": 2.75})


class EstimateCoverageTests(unittest.TestCase):
    def test_known_zero_is_not_the_same_as_missing_week(self):
        one = dict(week_used=13, week_reset=100)
        same = dict(week_used=13, week_reset=100)
        reset = dict(week_used=0, week_reset=200)
        self.assertFalse(spend.window_consumption([one])["week_comparable"])
        self.assertFalse(spend.window_consumption([one, reset])["week_comparable"])
        self.assertTrue(spend.window_consumption([one, same])["week_comparable"])
        self.assertEqual(spend.window_consumption([one, same])["week"], 0)

    def test_same_day_known_and_missing_sessions_keep_both_signals(self):
        base = {"at": epoch("2026-12-11T10:00:00"), "label": "Codex", "api": "codex",
                "source": "codex", "billing": "plan", "money": None, "project": "ai-hub",
                "tokens_in": 10, "tokens_out": 0, "cache_read": 0, "task": "T-0002"}
        entries = [dict(base, codex_week=5), dict(base, codex_week_missing=True),
                   dict(base, source="dsh", api="x", billing="api", unpriced=True)]
        agg = spend.aggregate_entries(entries, {})
        for row in [agg["totals"], agg["by_project"][0], spend.task_details(entries, {})["T-0002"]["totals"]]:
            self.assertEqual(row["codex_week"], 5)
            self.assertEqual(row["estimate_gaps"], {"unknown_price": 1, "missing_week": 1})


class SinceFilterTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.sessions = self.root / "sessions"
        self.sessions.mkdir()
        self.write_session("session-old.json", "2026-12-05T12:00:00", 10, 1)
        self.write_session("session-new.json", "2026-12-11T10:00:00", 20, 2)

    def write_session(self, name: str, at: str, tokens_in: int, tokens_out: int) -> None:
        path = self.sessions / name
        path.write_text(json.dumps(snapshot(tokens_in, tokens_out), ensure_ascii=False),
                        encoding="utf-8")
        stamp = epoch(at)
        os.utime(path, (stamp, stamp))

    def build(self, since: int | None = None) -> dict:
        return spend.build(
            now=epoch("2026-12-11T12:00:00"),
            dsh_dir=self.sessions,
            codex_home=self.root / "codex",
            tasks_dir=self.root / "tasks",
            journal=self.root / "journal.jsonl",
            links_file=self.root / "session-links.json",
            cache_file=None,
            since=since,
        )

    def test_without_since_counts_every_session(self):
        report = self.build()
        self.assertEqual(report["sources"]["dsh"]["sessions"], 2)
        self.assertEqual(set(report["sources"]), {"dsh", "codex"})

    def test_since_drops_older_sessions(self):
        report = self.build(since=epoch("2026-12-11T00:00:00"))
        self.assertEqual(report["sources"]["dsh"]["sessions"], 1)
        self.assertEqual([row["day"] for row in report["periods"]["all"]["by_day"]],
                         ["2026-12-11"])


if __name__ == "__main__":
    unittest.main()
