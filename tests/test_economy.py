"""Проверки экономического обзора (tools/economy.py)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import budget  # noqa: E402
import economy  # noqa: E402

NOW = datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)

CONFIG = """currency: RUB
rates:
  RUB: 1
  USD: 30
  KZT: 0.1
codex_weeks_per_month: 4.33
balance_stale_minutes: 10
renewal_warn_days: 7
spend_warn_percent: 80
topup:
  deepseek:
    currency: USD
    threshold: 2
    topup: 5
  polza:
    currency: RUB
    threshold: 300
    topup: 1000
"""


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.config = root / "economy.yaml"
        self.config.write_text(CONFIG, encoding="utf-8")
        self.balances = root / "balances.json"
        self.spend = root / "spend.json"
        self.budget_state = root / "budget.json"
        self.budget_config = root / "budget.yaml"
        self.budget_config.write_text("currency: RUB\nweekly_cap: 100\n", encoding="utf-8")
        self.subscriptions = root / "no-subscriptions.yaml"
        self.rates_daily = root / "rates-daily.json"

    def write_balances(self, generated_at: str, deepseek: float = 1.5,
                       polza: float = 100, days_left: int = 3) -> None:
        data = {
            "generated_at": generated_at,
            "sources": [
                {"source": "deepseek", "status": "ok", "currency": "USD", "balance": deepseek},
                {"source": "polza", "status": "ok", "currency": "RUB", "available": polza,
                 "balance": polza + 10, "reserved": 10},
                {"source": "zai", "status": "no-credential", "detail": "нет ключа"},
                {"source": "codex-plan", "status": "ok", "windows": [
                    {"window": "primary", "used_percent": 57},
                    {"window": "secondary", "used_percent": 43},
                ]},
                {"source": "subscriptions", "status": "manual", "items": [
                    {"name": "ChatGPT Plus", "amount": 9990, "currency": "KZT",
                     "next_payment": "2026-12-07", "days_left": days_left},
                ]},
            ],
        }
        self.balances.write_text(json.dumps(data), encoding="utf-8")

    def write_spend(self, week: float = 3.0, month: float = 10.0) -> None:
        # Бюджет считается по календарной неделе, поэтому по дням нужна строка
        # внутри текущей недели (NOW — пятница 04.12.2026).
        day = NOW.astimezone(budget.MSK).date().isoformat()
        rows = [{"day": day, "money": {"USD": week}}]
        data = {"generated_at": NOW.isoformat(), "periods": {
            "7": {"totals": {"money": {"USD": week}}, "by_day": rows},
            "30": {"totals": {"money": {"USD": month}}, "by_day": rows},
        }}
        self.spend.write_text(json.dumps(data), encoding="utf-8")

    def write_budget(self, amount: float = 0.0) -> None:
        state = {"week": budget.week_key(NOW), "entries": [
            {"id": "x", "amount": amount, "actual": amount, "status": "spent", "task": "T-1"},
        ]}
        self.budget_state.write_text(json.dumps(state), encoding="utf-8")

    def write_spend_days(self, rows: list[dict], week: float = 3.0) -> None:
        data = {"generated_at": NOW.isoformat(), "periods": {
            "7": {"totals": {"money": {"USD": week}}, "by_day": rows},
            "30": {"totals": {"money": {"USD": week}}, "by_day": rows},
        }}
        self.spend.write_text(json.dumps(data), encoding="utf-8")

    def write_daily_rates(self, days: dict) -> None:
        data = {"source": "ЦБ РФ, cbr.ru/scripts/XML_daily.asp",
                "generated_at": NOW.isoformat(), "days": days,
                "checked": {}, "last_error": None}
        self.rates_daily.write_text(json.dumps(data), encoding="utf-8")

    def test_low_balance_and_renewal(self):
        self.write_balances(NOW.isoformat())
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertIn("low-balance", codes)
        self.assertIn("subscription-due", codes)
        self.assertIn("budget-pressure", codes)
        self.assertEqual({item["source"] for item in result["topups"]}, {"deepseek", "polza"})
        deepseek = next(item for item in result["topups"] if item["source"] == "deepseek")
        self.assertEqual(deepseek["recommend"], 5.0)
        self.assertFalse(result["ok"])
        models = {item["name"]: item for item in result["models"]}
        self.assertIn("deepseek/chat", models)
        self.assertEqual(models["zai/chat"]["status"], "blocked")
        self.assertEqual(models["gemini/chat"]["status"], "blocked")
        self.assertEqual(models["openai-codex"]["status"], "ok")
        self.assertIn("blocked", result["model_summary"])

    def test_cancelled_renewal_is_not_a_payment(self):
        """Отменённое продление не даёт subscription-due, но видно как дата окончания (T-0177)."""
        self.write_balances(NOW.isoformat())
        data = json.loads(self.balances.read_text(encoding="utf-8"))
        data["sources"] = [item for item in data["sources"]
                           if item["source"] != "subscriptions"]
        data["sources"].append({"source": "subscriptions", "status": "manual", "items": [
            {"name": "ChatGPT Plus (Codex)", "amount": 9990, "currency": "KZT",
             "paid_until": "2026-12-16", "paid_days_left": 3,
             "next_payment": None, "days_left": None, "renewal": "cancelled"},
        ]})
        self.balances.write_text(json.dumps(data), encoding="utf-8")
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertNotIn("subscription-due", codes)
        entry = next(item for item in result["renewals"]
                     if item["name"] == "ChatGPT Plus (Codex)")
        self.assertEqual(entry["renewal"], "cancelled")
        self.assertEqual(entry["paid_until"], "2026-12-16")
        self.assertEqual(entry["days_left"], 3)
        self.assertIsNone(entry["next_payment"])

    def test_zai_disabled_stays_potential(self):
        self.config.write_text(CONFIG + "zai_enabled: false\n", encoding="utf-8")
        self.write_balances(NOW.isoformat())
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        models = {item["name"]: item for item in result["models"]}
        self.assertEqual(models["zai/chat"]["status"], "potential")
        self.assertIn("потенциальный участник", models["zai/chat"]["reason"])
        self.assertEqual(result["model_summary"].get("potential"), 3)
        self.assertFalse(economy.load_config(self.config)["zai_enabled"])

    def test_stale_balances(self):
        stale = (NOW - timedelta(hours=1)).isoformat()
        self.write_balances(stale)
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        stale_warnings = [warning for warning in result["warnings"]
                          if warning["code"] == "balances-stale"]
        self.assertTrue(stale_warnings)
        self.assertEqual(stale_warnings[0]["severity"], "critical")

    def test_budget_disabled(self):
        self.budget_config.write_text("currency: RUB\nweekly_cap: 0\n", encoding="utf-8")
        self.write_balances(NOW.isoformat())
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertTrue(any(warning["code"] == "budget-disabled"
                            for warning in result["warnings"]))

    def test_missing_balances_is_warning(self):
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertTrue(any(warning["code"] == "balances-missing"
                            for warning in result["warnings"]))

    def test_render_mentions_topup(self):
        self.write_balances(NOW.isoformat())
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        text = economy.render(result)
        self.assertIn("Пополнение", text)
        self.assertIn("Предупреждения", text)

    def test_control_budget_and_codex_cost(self):
        self.write_balances(NOW.isoformat())
        self.write_spend(week=1.0, month=3.0)
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        control = result["control"]
        self.assertEqual(control["rates"]["USD"], 30.0)
        self.assertEqual(control["budget"]["cap"], 100.0)
        self.assertEqual(control["budget"]["spent_rub"], 30.0)
        self.assertEqual(control["budget"]["left_rub"], 70.0)
        self.assertEqual(control["budget"]["percent"], 30.0)
        self.assertEqual(control["api"]["money"], {"USD": 1.0})
        self.assertNotIn("rates-missing", {item["code"] for item in result["warnings"]})

        codex = control["codex"]
        self.assertEqual(codex["monthly"], 9990)
        self.assertEqual(codex["currency"], "KZT")
        self.assertEqual(codex["monthly_rub"], 999.0)
        self.assertEqual(codex["weeks_per_month"], 4.33)
        self.assertEqual(codex["per_percent_rub"], round(999.0 / (100 * 4.33), 4))
        self.assertEqual(codex["week_value_rub"], round(999.0 / 4.33, 2))
        self.assertEqual(codex["week"]["used_percent"], 43.0)
        self.assertEqual(codex["week"]["left_percent"], 57.0)
        self.assertEqual(codex["week"]["used_rub"],
                         round(43 * codex["per_percent_rub"], 2))
        self.assertEqual(codex["week"]["left_rub"],
                         round(57 * codex["per_percent_rub"], 2))
        # 5-часовое окно — регулятор темпа, деньги к нему не привязаны.
        self.assertEqual(codex["five_hour"]["used_percent"], 57.0)
        self.assertIsNone(codex["five_hour"]["used_rub"])

    def test_budget_display_matches_the_guard_with_reserves(self):
        self.write_balances(NOW.isoformat())
        self.write_spend(week=1.0)
        self.budget_state.write_text(json.dumps({
            "week": budget.week_key(NOW),
            "entries": [{"id": "a", "task": "T-1", "status": "spent", "amount": 10, "actual": 10},
                        {"id": "b", "task": "T-1", "status": "reserved", "amount": 5}],
            "archive": [{"id": "c", "task": "T-2", "status": "reserved", "amount": 3}],
        }), encoding="utf-8")
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state, budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions, daily_rates_path=self.rates_daily)
        box = result["control"]["budget"]
        self.assertEqual([box[k] for k in ("observed_rub", "separate_rub", "reserved_rub", "available_rub")],
                         [30.0, 10.0, 8.0, 52.0])
        for cost, expected in ((52, True), (52.01, False)):
            decision = budget.check(cost, path=self.budget_state, cap=100, moment=NOW, aggregate=True,
                                    report=result)
            self.assertEqual(decision["left"], box["available_rub"])
            self.assertEqual(decision["allow"], expected)

    def test_budget_display_denies_unverified_overlap(self):
        self.write_balances(NOW.isoformat())
        self.write_spend(week=1.0)
        self.budget_state.write_text(json.dumps({
            "week": budget.week_key(NOW), "entries": [
                {"id": "x", "task": "T-1", "amount": 25, "actual": 25,
                 "status": "spent", "included_in_spend": True}]
        }), encoding="utf-8")
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state, budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions, daily_rates_path=self.rates_daily)
        box = result["control"]["budget"]
        self.assertIsNone(box["available_rub"])
        self.assertTrue(any(w["code"] == "budget-unreadable" and "reconciliation required" in w["message"]
                            for w in result["warnings"]))
        self.assertFalse(budget.check(1, path=self.budget_state, cap=100, moment=NOW,
                                      aggregate=True, report=result)["allow"])

    def test_weekly_budget_uses_official_rate_of_each_day(self):
        self.write_balances(NOW.isoformat())
        self.write_spend_days([
            {"day": "2026-12-02", "money": {"USD": 1.0}},
            {"day": "2026-12-03", "money": {"USD": 1.0}},
        ])
        self.write_daily_rates({
            "2026-12-02": {"USD": 40.0},
            "2026-12-03": {"USD": 50.0},
        })
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        control = result["control"]
        # 1 USD × 40 ₽ + 1 USD × 50 ₽, а не 2 USD × ручной курс 30.
        self.assertEqual(control["budget"]["spent_rub"], 90.0)
        self.assertEqual(control["budget"]["left_rub"], 10.0)
        self.assertEqual(control["budget"]["percent"], 90.0)
        self.assertEqual(control["budget"]["rates_source"], "official")
        self.assertEqual(control["rates_daily"]["as_of"], "2026-12-03")
        self.assertEqual(control["rates_daily"]["days"]["2026-12-02"]["USD"], 40.0)
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertNotIn("rates-fallback", codes)

    def test_week_budget_ignores_previous_week(self):
        self.write_balances(NOW.isoformat())
        self.write_spend_days([
            {"day": "2026-11-29", "money": {"USD": 2.0}},  # воскресенье прошлой недели
            {"day": "2026-12-02", "money": {"USD": 1.0}},
        ])
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        control = result["control"]
        # Неделя Пн 30.11 — Вс 06.12: прошлое воскресенье в бюджет не входит.
        self.assertEqual(control["budget"]["week_start"], "2026-11-30")
        self.assertEqual(control["budget"]["week_end"], "2026-12-06")
        self.assertEqual(control["budget"]["period"], "calendar-week")
        self.assertEqual(control["budget"]["days_elapsed"], 5)
        self.assertEqual(control["budget"]["days_left"], 2)
        self.assertEqual(control["budget"]["spent_rub"], 30.0)
        self.assertEqual(control["api"]["money"], {"USD": 3.0})
        self.assertEqual(control["api"]["rub"], 90.0)

    def test_malformed_daily_spend_never_counts_as_zero(self):
        self.write_balances(NOW.isoformat())
        self.write_budget()
        for rows in ([{"day": "2026-12-02", "money": {"USD": "12"}}],
                     [{"day": "2026-12-02", "money": {"USD": -12}}], []):
            self.write_spend_days(rows, week=12)
            result = economy.snapshot(now=NOW, config_path=self.config,
                                      balances_path=self.balances, spend_path=self.spend,
                                      budget_state_path=self.budget_state,
                                      budget_config_path=self.budget_config,
                                      subscriptions_path=self.subscriptions,
                                      daily_rates_path=self.rates_daily)
            self.assertIsNone(result["control"]["budget"]["spent_rub"])
            self.assertIsNone(result["control"]["budget"]["available_rub"])
            self.assertIsNone(result["control"]["api"]["rub"])

    def test_unknown_cap_never_shows_available_cash(self):
        self.write_balances(NOW.isoformat(), deepseek=100)
        self.write_spend()
        self.write_budget()
        self.budget_config.unlink()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertIsNone(result["control"]["budget"]["cap"])
        self.assertIsNone(result["control"]["budget"]["left_rub"])
        self.assertIn("budget-cap-unavailable", [w["code"] for w in result["warnings"]])

    def test_week_budget_resets_on_monday(self):
        monday = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)  # 12:00 МСК, Пн
        self.write_balances(monday.isoformat())
        self.write_spend_days([
            {"day": "2026-12-06", "money": {"USD": 2.0}},  # воскресенье
            {"day": "2026-12-07", "money": {"USD": 1.0}},  # понедельник
        ])
        self.write_budget()
        result = economy.snapshot(now=monday, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        control = result["control"]
        self.assertEqual(control["budget"]["week_start"], "2026-12-07")
        self.assertEqual(control["budget"]["days_elapsed"], 1)
        self.assertEqual(control["budget"]["spent_rub"], 30.0)

    def test_stale_rates_daily_warns(self):
        self.write_balances(NOW.isoformat())
        self.write_spend()
        self.write_daily_rates({"2026-11-20": {"USD": 40.0}})
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        stale = [warning for warning in result["warnings"]
                 if warning["code"] == "rates-daily-stale"]
        self.assertTrue(stale)
        self.assertEqual(stale[0]["severity"], "warn")
        self.assertIn("2026-11-20", stale[0]["message"])

    def test_missing_rate_blocks_ruble_budget(self):
        config = CONFIG.replace("  USD: 30\n", "")
        self.config.write_text(config, encoding="utf-8")
        self.write_balances(NOW.isoformat())
        self.write_spend(week=1.0)
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertEqual(result["control"]["budget"]["missing_rates"], ["USD"])
        self.assertIsNone(result["control"]["budget"]["spent_rub"])
        self.assertIsNone(result["control"]["budget"]["left_rub"])
        self.assertIn("rates-missing", {item["code"] for item in result["warnings"]})

    def test_codex_week_window_warning(self):
        self.write_balances(NOW.isoformat())
        data = json.loads(self.balances.read_text(encoding="utf-8"))
        for item in data["sources"]:
            if item["source"] == "codex-plan":
                item["windows"] = [{"window": "secondary", "used_percent": 96,
                                    "window_minutes": 10080}]
        self.balances.write_text(json.dumps(data), encoding="utf-8")
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertIn("codex-window", {item["code"] for item in result["warnings"]})

    def test_codex_quota_reports_as_of_stale_and_blocked(self):
        self.write_balances(NOW.isoformat())
        data = json.loads(self.balances.read_text(encoding="utf-8"))
        for item in data["sources"]:
            if item["source"] == "codex-plan":
                item["as_of"] = "2026-12-04T13:00:00+00:00"
                item["windows"] = [
                    {"window": "primary", "used_percent": 20, "window_minutes": 300},
                    {"window": "secondary", "used_percent": 96, "window_minutes": 10080},
                ]
        self.balances.write_text(json.dumps(data), encoding="utf-8")
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        codex = result["control"]["codex"]
        self.assertEqual(codex["as_of"], "2026-12-04T13:00:00+00:00")
        self.assertEqual(codex["age_minutes"], 60)
        self.assertTrue(codex["stale"])
        self.assertEqual(codex["threshold_percent"], 95)
        self.assertTrue(codex["blocked"])
        self.assertEqual(codex["blocked_window"], "week")
        self.assertIn("codex-window", {item["code"] for item in result["warnings"]})

    def test_budget_warning_uses_actual_api_spend(self):
        self.write_balances(NOW.isoformat())
        self.write_spend(week=3.0)  # 3 × 30 ₽ = 90 ₽ из 100
        self.write_budget(amount=0.0)
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertIn("budget-pressure", {item["code"] for item in result["warnings"]})
        self.assertEqual(result["budget"]["used"], 0.0)

    def test_payable_budget_distinguishes_empty_week_and_unpriced_usage(self):
        day = NOW.astimezone(budget.MSK).date().isoformat()
        for rows in (None, [{"day": day, "money": {}, "unpriced_sessions": 1}]):
            with self.subTest(rows=rows):
                period = {"totals": {"money": {}, "sessions": 0 if rows is None else 1}}
                if rows is not None:
                    period["by_day"] = rows
                self.spend.write_text(json.dumps({
                    "generated_at": NOW.isoformat(), "periods": {"7": period},
                }), encoding="utf-8")
                result = economy.snapshot(now=NOW, config_path=self.config,
                                          balances_path=self.balances, spend_path=self.spend,
                                          budget_state_path=self.budget_state,
                                          budget_config_path=self.budget_config,
                                          subscriptions_path=self.subscriptions,
                                          daily_rates_path=self.rates_daily)
                weekly = result["control"]["budget"]
                self.assertTrue(weekly["spend_fresh"])
                self.assertEqual(weekly["spent_rub"], 0)
                self.assertEqual(weekly["unknown_prices"], rows is not None)

    def test_exhausted_budget_marks_models(self):
        self.write_balances(NOW.isoformat(), deepseek=10.0, polza=1000)
        data = json.loads(self.balances.read_text(encoding="utf-8"))
        data["sources"].append({"source": "openai", "status": "ok", "currency": "USD",
                                "balance": 10})
        self.balances.write_text(json.dumps(data), encoding="utf-8")
        self.write_spend(week=4.0)  # 120 ₽ из 100
        self.write_budget(amount=0.0)
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertIn("budget-exhausted", {item["code"] for item in result["warnings"]})
        models = {item["name"]: item for item in result["models"]}
        self.assertEqual(models["deepseek/chat"]["status"], "budget")
        self.assertEqual(models["openai/chat"]["status"], "budget")
        self.assertEqual(result["control"]["budget"]["days_to_zero"], 0)

    def test_expired_codex_window_is_not_blocked(self):
        self.write_balances(NOW.isoformat())
        data = json.loads(self.balances.read_text(encoding="utf-8"))
        for item in data["sources"]:
            if item["source"] == "codex-plan":
                item["windows"] = [{"window": "primary", "used_percent": 98,
                                    "resets_at": (NOW - timedelta(minutes=5)).isoformat()}]
        self.balances.write_text(json.dumps(data), encoding="utf-8")
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        models = {item["name"]: item for item in result["models"]}
        self.assertEqual(models["openai-codex"]["status"], "ok")

    def test_currency_mismatch_skips_threshold(self):
        data = json.loads(self.balances.read_text(encoding="utf-8")) if self.balances.exists() else {}
        self.write_balances(NOW.isoformat())
        data = json.loads(self.balances.read_text(encoding="utf-8"))
        for item in data["sources"]:
            if item["source"] == "deepseek":
                item["currency"] = "EUR"
        self.balances.write_text(json.dumps(data), encoding="utf-8")
        self.write_spend()
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        self.assertIn("currency-mismatch", {item["code"] for item in result["warnings"]})
        self.assertNotIn("deepseek", {item["source"] for item in result["topups"]})

    def test_render_shows_budget_left_and_codex_rubles(self):
        self.write_balances(NOW.isoformat())
        self.write_spend(week=1.0, month=3.0)
        self.write_budget()
        result = economy.snapshot(now=NOW, config_path=self.config,
                                  balances_path=self.balances, spend_path=self.spend,
                                  budget_state_path=self.budget_state,
                                  budget_config_path=self.budget_config,
                                  subscriptions_path=self.subscriptions,
                                  daily_rates_path=self.rates_daily)
        text = economy.render(result)
        self.assertIn("доступно для новых запусков 70 RUB", text)
        self.assertIn("1 п.п. недели", text)
        self.assertIn("окно неделя: занято 43%", text)
        self.assertIn("1 USD = 30 RUB", text)


class CodexCapacityTests(unittest.TestCase):
    """Ёмкость оплаченного месяца Codex: сколько потрачено и сколько сгорело."""

    subscription = {"name": "ChatGPT Plus (Codex)", "paid_until": "2026-12-16"}

    def test_uses_level_of_each_closed_window_plus_current(self):
        spend = {"codex_windows": [
            {"reset_at": "2026-11-26T10:00:00+00:00", "used_percent": 40.0},
            {"reset_at": "2026-12-03T10:00:00+00:00", "used_percent": 20.0},
            {"reset_at": "2026-12-10T10:00:00+00:00", "used_percent": 55.0},
        ]}
        result = economy.codex_capacity(self.subscription, spend, 4.0, date(2026, 12, 6),
                                       current_used=55.0)
        self.assertEqual(result["start"], "2026-11-16")
        self.assertEqual(result["until"], "2026-12-16")
        # Журналы моложе оплаченного месяца: ёмкость считаем только по наблюдению.
        self.assertEqual(result["observed_from"], "2026-11-19")
        self.assertEqual(result["observed_days"], 18)
        # Ёмкость — по фактическим окнам: два закрытых и одно живое, по 100 п.п.
        self.assertEqual(result["windows"], 3)
        self.assertEqual(result["points_possible"], 300.0)
        # Окно, потраченное на 40% и сброшенное, — это 40 п.п., а не «сколько-то минут».
        self.assertEqual(result["points_used"], 115.0)
        # Сгорело только неиспользованное в закрытых окнах: (100−40) + (100−20).
        self.assertEqual(result["points_lost"], 140.0)
        self.assertEqual(result["used_rub"], 460.0)
        self.assertEqual(result["lost_rub"], 560.0)
        self.assertEqual(result["utilization_percent"], 38.3)
        # Прожито включает сегодняшний день, остаток — только полные дни после него.
        self.assertEqual(result["days_elapsed"], 21)
        self.assertEqual(result["days_left"], 9)
        self.assertEqual(result["days_elapsed"] + result["days_left"], result["days"])

    def test_reset_jitter_is_one_window(self):
        """API отдаёт resets_at одного окна с джиттером в секунды, а не с разными окнами."""
        spend = {"codex_windows": [
            {"reset_at": "2026-11-26T10:00:00+00:00", "used_percent": 40.0},
            {"reset_at": "2026-11-26T10:00:06+00:00", "used_percent": 40.0},
            {"reset_at": "2026-12-03T10:00:00+00:00", "used_percent": 20.0},
            {"reset_at": "2026-12-03T10:00:07+00:00", "used_percent": 20.0},
        ]}
        result = economy.codex_capacity(self.subscription, spend, 4.0, date(2026, 12, 6),
                                       current_used=55.0)
        self.assertEqual(result["closed_windows"], 2)
        self.assertEqual(result["points_used"], 115.0)

    def test_used_above_norm_is_not_capped(self):
        """Досрочные сбросы дают больше окон, чем календарная норма: ёмкость растёт вместе с ними."""
        spend = {"codex_windows": [
            {"reset_at": "2026-11-23T10:00:00+00:00", "used_percent": 100.0},
            {"reset_at": "2026-11-27T10:00:00+00:00", "used_percent": 100.0},
            {"reset_at": "2026-12-04T10:00:00+00:00", "used_percent": 100.0},
        ]}
        result = economy.codex_capacity(self.subscription, spend, 4.0, date(2026, 12, 6),
                                       current_used=50.0)
        self.assertEqual(result["windows"], 4)
        self.assertEqual(result["points_possible"], 400.0)
        self.assertEqual(result["closed_windows"], 3)
        # Расход не обрезается: окно на 100% — это 100 п.п., а не «норма недели».
        self.assertEqual(result["points_used"], 350.0)
        self.assertEqual(result["points_lost"], 0.0)
        self.assertEqual(result["utilization_percent"], 87.5)

    def test_extra_windows_raise_capacity_not_utilization(self):
        """Пять окон за 22 дня — это 500 п.п. ёмкости, а не 314 по календарю."""
        spend = {"codex_windows": [
            {"reset_at": "2026-11-23T11:11:43+00:00", "used_percent": 93.0},
            {"reset_at": "2026-11-30T11:13:23+00:00", "used_percent": 68.0},
            {"reset_at": "2026-12-04T14:33:18+00:00", "used_percent": 57.0},
            {"reset_at": "2026-12-09T06:01:19+00:00", "used_percent": 35.0},
            {"reset_at": "2026-12-10T07:44:09+00:00", "used_percent": 76.0},
        ]}
        result = economy.codex_capacity(self.subscription, spend, 4.2074, date(2026, 12, 7),
                                       current_used=76.0,
                                       current_reset_at="2026-12-10T07:44:10+00:00")
        self.assertEqual(result["closed_windows"], 4)
        self.assertEqual(result["windows"], 5)
        self.assertEqual(result["points_possible"], 500.0)
        self.assertEqual(result["points_used"], 329.0)
        self.assertEqual(result["points_lost"], 147.0)
        self.assertLess(result["utilization_percent"], 100.0)

    def test_window_reset_early_is_counted_by_live_reset(self):
        """Окно, сброшенное раньше плановой даты, — всё равно израсходовано."""
        spend = {"codex_windows": [
            {"reset_at": "2026-11-26T10:00:00+00:00", "used_percent": 40.0},
            {"reset_at": "2026-12-03T10:00:00+00:00", "used_percent": 20.0},
            # Плановая дата ещё впереди, но окно уже сменилось живым 10.12.
            {"reset_at": "2026-12-09T10:00:00+00:00", "used_percent": 35.0},
            {"reset_at": "2026-12-10T10:00:00+00:00", "used_percent": 75.0},
        ]}
        result = economy.codex_capacity(self.subscription, spend, 4.0, date(2026, 12, 6),
                                       current_used=75.0,
                                       current_reset_at="2026-12-10T10:00:02+00:00")
        self.assertEqual(result["closed_windows"], 3)
        self.assertEqual(result["windows"], 4)
        self.assertEqual(result["points_used"], 170.0)
        self.assertEqual(result["points_lost"], 205.0)

    def test_without_subscription_there_is_nothing_to_lose(self):
        spend = {"codex_windows": [
            {"reset_at": "2026-12-03T10:00:00+00:00", "used_percent": 20.0},
        ]}
        self.assertIsNone(economy.codex_capacity(None, spend, 4.0, date(2026, 12, 6), current_used=20.0))
        self.assertIsNone(economy.codex_capacity(self.subscription, spend, None, date(2026, 12, 6)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
