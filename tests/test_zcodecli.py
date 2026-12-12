# -*- coding: utf-8 -*-
"""tools/zcodecli.py: расход подписки ZCode по журналу запросов (T-0165)."""

import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import zcodecli  # noqa: E402


def _database(path: Path, rows: list[tuple]) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE model_usage (started_at integer, input_tokens integer, "
        "output_tokens integer, cache_read_input_tokens integer, model_id text, "
        "status text, error_type text, error_message text)"
    )
    connection.executemany("INSERT INTO model_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    connection.commit()
    connection.close()


class ZCodeCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="zcodecli-")
        self.db = Path(self.tmp.name) / "db.sqlite"
        self.logs = Path(self.tmp.name) / "logs"  # без лога приложения — mode=journal
        self.now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.tmp.cleanup()

    def _ms(self, **delta) -> int:
        return int((self.now - timedelta(**delta)).timestamp() * 1000)

    def test_find_cli_or_none(self):
        result = zcodecli.find_zcode()
        self.assertTrue(result is None or (isinstance(result, list) and result))

    def test_missing_database_is_unknown(self):
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["source"], "zcode-plan")
        self.assertTrue(result["stale"])

    def test_windows_count_only_completed_recent_requests(self):
        _database(self.db, [
            (self._ms(minutes=10), 1000, 100, 800, "GLM-5.4", "completed", None, None),
            (self._ms(hours=4), 2000, 200, 0, "GLM-5.4", "completed", None, None),
            (self._ms(hours=8), 5000, 500, 0, "GLM-5.4", "completed", None, None),
            (self._ms(days=10), 9000, 900, 0, "GLM-5.4", "completed", None, None),
            (self._ms(minutes=1), 7000, 700, 0, "GLM-5.4", "cancelled", None, None),
        ])
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["mode"], "journal")
        self.assertFalse(result["blocked"])
        five, day, week = result["windows"]
        self.assertEqual((five["requests"], five["total_tokens"]), (2, 3300))
        self.assertEqual(five["cache_read_input_tokens"], 800)
        self.assertEqual((day["requests"], week["requests"]), (3, 3))
        self.assertEqual(result["by_model"]["GLM-5.4"]["total_tokens"], 8800)
        self.assertEqual(result["requests_total"], 5)
        self.assertFalse(result["stale"])

    def test_stale_when_journal_is_old(self):
        _database(self.db, [(self._ms(hours=3), 10, 1, 0, "GLM-5.4", "completed", None, None)])
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertTrue(result["stale"])
        self.assertEqual(result["windows"][0]["requests"], 1)

    def test_quota_error_blocks_until_reset(self):
        reset = (self.now + timedelta(minutes=20)).astimezone(
            timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
        _database(self.db, [
            (self._ms(minutes=5), 0, 0, 0, "GLM-5.4", "error", "rate_limited",
             f"[1308][Usage limit reached for 5 hour. Your limit will reset at {reset}]"),
        ])
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertTrue(result["blocked"])
        self.assertIn("исчерпан", result["blocked_reason"])
        self.assertIsNotNone(result["resets_at"])
        self.assertGreater(datetime.fromisoformat(result["resets_at"]), self.now)
        self.assertIn("reset at", result["last_quota_error"]["message"])

    def test_old_quota_error_does_not_block(self):
        reset = (self.now - timedelta(hours=1)).astimezone(
            timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
        _database(self.db, [
            (self._ms(hours=2), 0, 0, 0, "GLM-5.4", "error", "rate_limited",
             f"Usage limit reached for 5 hour. Your limit will reset at {reset}"),
        ])
        self.assertFalse(zcodecli.limits(self.db, self.now, self.logs)["blocked"])

    def test_fresh_balance_error_blocks(self):
        _database(self.db, [
            (self._ms(minutes=5), 0, 0, 0, "GLM-5.4", "error", "invalid_request",
             "Insufficient Start Plan balance. Switch models or subscribe to a Coding Plan."),
        ])
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertTrue(result["blocked"])
        self.assertIn("баланс", result["blocked_reason"])
        self.assertIsNone(result["resets_at"])

    def test_unreadable_database_is_not_an_exception(self):
        self.db.write_bytes(b"not a sqlite file")
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertEqual(result["status"], "unknown")

    def test_render_mentions_source(self):
        _database(self.db, [(self._ms(minutes=1), 100, 10, 0, "GLM-5.4", "completed", None, None)])
        text = zcodecli.render(zcodecli.limits(self.db, self.now, self.logs))
        self.assertIn("журнал запросов", text)
        self.assertIn("ZCode 5 ч", text)


class ZCodePlanTests(unittest.TestCase):
    """Остаток плана из ответа billing/balance в логе приложения ZCode."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="zcodeplan-")
        self.logs = Path(self.tmp.name)
        self.now = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
        self.ends = int((self.now + timedelta(hours=10)).timestamp())
        self.stamp = int((self.now - timedelta(minutes=5)).timestamp())
        self.db = self.logs / "db.sqlite"
        _database(self.db, [
            (int(self.now.timestamp() * 1000) - 60000, 100, 10, 0, "GLM-5.4", "completed", None, None),
        ])

    def tearDown(self):
        self.tmp.cleanup()

    def _line(self, remaining, used, ends=None, status="active", success=True):
        ends = self.ends if ends is None else ends
        answer = {
            "balanceCount": 1, "success": success, "server_time": self.stamp,
            "balances": [{"entitlement_id": "e1", "show_name": "GLM-5.4", "total_units": 100,
                          "used_units": used, "remaining_units": remaining}],
            "payload": {"data": {"server_time": self.stamp, "plans": [
                {"plan_id": "p1", "name": "ZCODE WEEKEND BUILD", "status": status,
                 "ends_at": ends}], "balances": [
                {"plan_id": "p1", "entitlement_id": "e1", "show_name": "GLM-5.4",
                 "grant_units": 100, "expires_at": ends}]}},
        }
        prefix = "[2026-12-12 20:55:00.000] [info] [usage-stats] billing/balance запрос "
        return f"{prefix}завершён {json.dumps(answer, ensure_ascii=False)}\n"

    def _write(self, lines, name="2026-12-12.log"):
        (self.logs / name).write_text("".join(lines), encoding="utf-8")

    def test_no_log_keeps_journal_mode(self):
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertEqual(result["mode"], "journal")
        self.assertEqual(result["plan_active"], [])

    def test_live_balance_with_remaining(self):
        self._write([self._line(remaining=91.5, used=8.5)])
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertEqual(result["mode"], "live")
        self.assertFalse(result["blocked"])
        row = result["plan_active"][0]
        self.assertEqual((row["plan"], row["model"]), ("ZCODE WEEKEND BUILD", "GLM-5.4"))
        self.assertEqual((row["remaining_units"], row["total_units"]), (91.5, 100))
        text = zcodecli.render(result)
        self.assertIn("ZCODE WEEKEND BUILD", text)
        self.assertIn("остаток", text)

    def test_last_answer_wins(self):
        self._write([self._line(remaining=50, used=50), self._line(remaining=10, used=90)])
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertEqual(result["plan_active"][0]["used_units"], 90)

    def test_exhausted_or_failed_answer(self):
        self._write([self._line(remaining=0, used=100)])
        result = zcodecli.limits(self.db, self.now, self.logs)
        self.assertTrue(result["blocked"])
        self.assertIn("исчерпан", result["blocked_reason"])
        self._write([self._line(remaining=0, used=100, success=False)])
        self.assertEqual(zcodecli.limits(self.db, self.now, self.logs)["plan_active"], [])

    def test_expired_plan_is_not_active(self):
        old = int((self.now - timedelta(days=1)).timestamp())
        self._write([self._line(remaining=91, used=9, ends=old)])
        self.assertEqual(zcodecli.limits(self.db, self.now, self.logs)["plan_active"], [])

    def test_old_answer_is_stale(self):
        self._write([self._line(remaining=91, used=9)])
        late = self.now + timedelta(hours=2)
        result = zcodecli.limits(self.db, late, self.logs)
        self.assertTrue(result["plan_stale"])
        self.assertTrue(result["stale"])


if __name__ == "__main__":
    unittest.main()
