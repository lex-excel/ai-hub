"""Проверки официальных курсов ЦБ РФ (tools/rates.py) — без сети.

Запуск: py -3 -B tests/test_rates.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import rates  # noqa: E402


CBR_XML = """<?xml version="1.0" encoding="windows-1251"?>
<ValCurs Date="05.12.2026" name="Foreign Currency Market">
  <Valute ID="R01235">
    <NumCode>840</NumCode>
    <CharCode>USD</CharCode>
    <Nominal>1</Nominal>
    <Name>Доллар США</Name>
    <Value>83,3782</Value>
  </Valute>
  <Valute ID="R01239">
    <NumCode>978</NumCode>
    <CharCode>EUR</CharCode>
    <Nominal>1</Nominal>
    <Name>Евро</Name>
    <Value>97,1234</Value>
  </Valute>
  <Valute ID="R01335">
    <NumCode>398</NumCode>
    <CharCode>KZT</CharCode>
    <Nominal>100</Nominal>
    <Name>Казахстанский тенге</Name>
    <Value>18,2363</Value>
  </Valute>
</ValCurs>
"""

CBR_BYTES = CBR_XML.encode("cp1251")


def make_cache(days: dict) -> dict:
    return {"source": rates.SOURCE, "generated_at": None,
            "days": days, "checked": {}, "last_error": None}


class ParseCbrTests(unittest.TestCase):
    def test_parse_cp1251_and_nominal(self):
        published, table = rates.parse_cbr(CBR_BYTES)
        self.assertEqual(published, "2026-12-05")
        self.assertAlmostEqual(table["USD"], 83.3782, places=6)
        self.assertAlmostEqual(table["EUR"], 97.1234, places=6)
        # ЦБ даёт KZT за 100 единиц — в кэше всегда рублей за единицу.
        self.assertAlmostEqual(table["KZT"], 0.182363, places=6)

    def test_broken_xml_raises_rates_error(self):
        with self.assertRaises(rates.RatesError):
            rates.parse_cbr(b"<ValCurs")

    def test_unknown_root_raises(self):
        with self.assertRaises(rates.RatesError):
            rates.parse_cbr("<html></html>".encode("utf-8"))


class RateOnTests(unittest.TestCase):
    def setUp(self):
        self.cache = make_cache({
            "2026-12-03": {"USD": 82.5},
            "2026-12-04": {"USD": 83.0, "KZT": 0.18},
            "2026-12-05": {"USD": 83.3782},
        })

    def test_exact_day(self):
        self.assertEqual(rates.rate_on(self.cache, "USD", "2026-12-04"), 83.0)

    def test_weekend_uses_previous_publication(self):
        # 06.12.2026 — воскресенье: действует курс пятницы 05.12.
        self.assertEqual(rates.rate_on(self.cache, "USD", "2026-12-06"), 83.3782)

    def test_currency_not_published_that_day_uses_older_rate(self):
        # KZT нет в публикации 05.12 — берём последнюю не позже дня.
        self.assertEqual(rates.rate_on(self.cache, "kzt", "2026-12-06"), 0.18)

    def test_fallback_before_first_publication(self):
        self.assertEqual(
            rates.rate_on(self.cache, "USD", "2026-12-01", {"USD": 90.0}), 90.0)

    def test_unknown_currency_is_none(self):
        self.assertIsNone(rates.rate_on(self.cache, "GBP", "2026-12-06"))


class SyncTests(unittest.TestCase):
    def test_historical_dates_are_not_refetched(self):
        cache = make_cache({})
        calls: list[str] = []

        def fetch(day: date):
            calls.append(day.isoformat())
            return "2026-12-04", {"USD": 80.0, "KZT": 0.18, "EUR": 90.0}

        days = ["2026-12-03", "2026-12-04"]
        first = rates.sync(cache, days, {"USD"}, fetch=fetch,
                           today=date(2026, 12, 6), sleep=0)
        self.assertEqual(first["fetched"], 2)
        self.assertEqual(len(calls), 2)
        # В кэш попали только валюты из набора.
        self.assertEqual(cache["days"], {"2026-12-04": {"USD": 80.0}})

        second = rates.sync(cache, days, {"USD"}, fetch=fetch,
                            today=date(2026, 12, 6), sleep=0)
        self.assertEqual(second["fetched"], 0)
        self.assertEqual(second["skipped"], 2)
        self.assertEqual(len(calls), 2, "исторические даты не перезапрашиваются")

    def test_network_error_does_not_crash(self):
        cache = make_cache({})

        def offline(day: date):
            raise OSError("нет сети")

        stats = rates.sync(cache, ["2026-12-04"], {"USD"}, fetch=offline,
                           today=date(2026, 12, 6), sleep=0)
        self.assertEqual(stats["failed"], 1)
        self.assertEqual(stats["fetched"], 0)
        self.assertEqual(cache["days"], {})
        self.assertIn("нет сети", cache["last_error"] or "")

    def test_today_refresh_is_throttled(self):
        cache = make_cache({"2026-12-06": {"USD": 81.0}})
        calls: list[str] = []

        def fetch(day: date):
            calls.append(day.isoformat())
            return "2026-12-05", {"USD": 83.0}

        cache["checked"] = {"2026-12-06": {
            "rate_date": "2026-12-05", "at": rates.datetime.now().astimezone().isoformat()}}
        stats = rates.sync(cache, ["2026-12-06"], {"USD"}, fetch=fetch,
                           today=date(2026, 12, 6), sleep=0, refresh_minutes=60)
        self.assertEqual(stats["skipped"], 1)
        self.assertEqual(calls, [])


class ExpenseDaysTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.spend = Path(self.tmp.name) / "spend.json"

    def write_spend(self, data: dict) -> None:
        self.spend.write_text(json.dumps(data), encoding="utf-8")

    def test_collects_spend_days_and_today(self):
        self.write_spend({"periods": {
            "7": {"by_day": [
                {"day": "2026-12-03", "money": {"USD": 1.0}},
                {"day": "2026-12-04", "money": {}},
            ]},
            "30": {"by_day": [
                {"day": "2025-01-01", "money": {"USD": 5.0}},
                {"day": "2026-12-02", "money": {"KZT": 100.0}},
            ]},
        }})
        days = rates.expense_days(self.spend, today=date(2026, 12, 6), backfill_days=120)
        self.assertEqual(days, ["2026-12-02", "2026-12-03", "2026-12-06"])

    def test_missing_spend_still_returns_today(self):
        days = rates.expense_days(self.spend, today=date(2026, 12, 6))
        self.assertEqual(days, ["2026-12-06"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
