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
            zcode_home=self.root / "zcode",
            tasks_dir=self.root / "tasks",
            journal=self.root / "journal.jsonl",
            links_file=self.root / "session-links.json",
            cache_file=None,
            since=since,
        )

    def test_without_since_counts_every_session(self):
        report = self.build()
        self.assertEqual(report["sources"]["dsh"]["sessions"], 2)

    def test_since_drops_older_sessions(self):
        report = self.build(since=epoch("2026-12-11T00:00:00"))
        self.assertEqual(report["sources"]["dsh"]["sessions"], 1)
        self.assertEqual([row["day"] for row in report["periods"]["all"]["by_day"]],
                         ["2026-12-11"])


if __name__ == "__main__":
    unittest.main()
