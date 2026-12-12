"""Проверки очереди наблюдения за моделями (tools/watch.py)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import watch  # noqa: E402

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)

CONFIG = """sources:
  - id: one
    name: Source One
    url: https://example.com/one
    kind: models
    cadence_days: 7
    trust: official
  - id: two
    name: Source Two
    url: https://example.com/two
    kind: pricing
    cadence_days: 14
    trust: official
"""


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.config = root / "watch.yaml"
        self.config.write_text(CONFIG, encoding="utf-8")
        self.state = root / "watch.json"
        self.sources = watch.load_sources(self.config)

    def test_due_when_never_checked(self):
        rows = watch.due_sources(self.sources, watch.load_state(self.state), NOW)
        self.assertEqual({row["id"] for row in rows if row["due"]}, {"one", "two"})
        self.assertTrue(all(row["reason"] == "ещё не проверялся" for row in rows))

    def test_record_and_review(self):
        state = watch.load_state(self.state)
        proposal = watch.record("one", "Новая модель", "Добавить маршрут", "Экономия 10%",
                                confidence="high", url="https://example.com/one",
                                sources=self.sources, state=state, now=NOW)
        self.assertEqual(proposal["id"], "W-0001")
        self.assertEqual(proposal["status"], "pending")
        self.assertIn("one", state["last_checked"])
        watch.save_state(state, self.state)

        loaded = watch.load_state(self.state)
        rows = watch.due_sources(self.sources, loaded, NOW + timedelta(days=1))
        self.assertFalse(next(row for row in rows if row["id"] == "one")["due"])
        self.assertTrue(next(row for row in rows if row["id"] == "two")["due"])

        reviewed = watch.review("W-0001", "accepted", "берём", state=loaded, now=NOW)
        self.assertEqual(reviewed["status"], "accepted")
        watch.save_state(loaded, self.state)
        self.assertEqual(watch.load_state(self.state)["proposals"][0]["review_note"], "берём")

    def test_record_rejects_unknown_source(self):
        with self.assertRaises(watch.WatchError):
            watch.record("nope", "s", "a", "", sources=self.sources,
                         state=watch.load_state(self.state), now=NOW)

    def test_record_rejects_bad_confidence(self):
        with self.assertRaises(watch.WatchError):
            watch.record("one", "s", "a", "", confidence="certain",
                         sources=self.sources, state=watch.load_state(self.state), now=NOW)

    def test_review_twice_fails(self):
        state = watch.load_state(self.state)
        watch.record("one", "s", "a", "", sources=self.sources, state=state, now=NOW)
        watch.review("W-0001", "rejected", state=state, now=NOW)
        with self.assertRaises(watch.WatchError):
            watch.review("W-0001", "accepted", state=state, now=NOW)


if __name__ == "__main__":
    unittest.main(verbosity=2)
