#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Экономический обзор контура: остатки, прогноз, платежи и рекомендации.

Собирает уже существующие локальные данные, ничего не запрашивает в сеть:
  config/economy.yaml       — пороги, суммы пополнения и запасной ручной курс;
  config/budget.yaml        — недельный лимит;
  storage/budget.json       — резервы и расход недели;
  storage/balances.json     — остатки провайдеров и подписки (tools/balances.py);
  storage/spend.json        — расход API за 7/30 дней (tools/spend.py);
  storage/rates-daily.json  — официальные курсы ЦБ по датам (tools/rates.py).

Рубли по расходам считаются по официальному курсу ЦБ на дату каждой траты;
ручной курс из `config/economy.yaml → rates` остаётся запасным вариантом.

Правило fail-open только для чтения: отсутствие файла — это предупреждение, а не
падение. Деньги в разных валютах не складываются.

Использование:
    py -3 -B tools/economy.py
    py -3 -B tools/economy.py --json
    py -3 -B tools/economy.py --strict      # exit 3 при критичном предупреждении

Код возврата: 0 — обзор построен, 3 — критичное предупреждение при --strict.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

import budget as budget_tool  # noqa: E402
import hubio  # noqa: E402
import rates as rates_tool  # noqa: E402
import route as route_tool  # noqa: E402

CONFIG = HUB / "config" / "economy.yaml"
BUDGET_CONFIG = HUB / "config" / "budget.yaml"
MODELS = HUB / "config" / "models.yaml"
BALANCES = HUB / "storage" / "balances.json"
SPEND = HUB / "storage" / "spend.json"
BUDGET_STATE = HUB / "storage" / "budget.json"
RATES_DAILY = HUB / "storage" / "rates-daily.json"
SUBSCRIPTIONS = HUB / "config" / "subscriptions.yaml"
DAILY_RATES_KEEP_DAYS = 400
# Оплаченный месяц Codex: 30 дней, включая сегодняшний.
CAPACITY_DAYS = 30
# `resets_at` одного окна приходит с джиттером в секунды — склеиваем близкие.
RESET_MERGE_SECONDS = 120

SEVERITY_ORDER = {"info": 0, "warn": 1, "critical": 2}


class EconomyError(RuntimeError):
    """Конфигурация экономики не читается."""


def load_config(path: Path = CONFIG) -> dict:
    config = {
        "currency": "RUB",
        "balance_stale_minutes": 10,
        "renewal_warn_days": 7,
        "spend_warn_percent": 80.0,
        "codex_weeks_per_month": 4.33,
        "zai_enabled": True,
        "rates": {"RUB": 1.0},
        "topup": {},
    }
    if not path.is_file():
        return config

    section: str | None = None
    current: str | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            section = stripped[:-1].strip() if stripped.endswith(":") else None
            current = None
            if ":" not in stripped:
                continue
            key, value = stripped.split(":", 1)
            key, value = key.strip(), value.strip()
            if key in config and key not in ("topup", "rates"):
                if key == "zai_enabled":
                    config[key] = value.strip('"').strip("'").lower() in ("1", "true", "yes", "on")
                elif key in ("balance_stale_minutes", "renewal_warn_days",
                             "spend_warn_percent", "codex_weeks_per_month"):
                    try:
                        config[key] = float(value)
                    except ValueError as error:
                        raise EconomyError(f"{key} не число: {value!r}") from error
                else:
                    config[key] = value.strip('"').strip("'")
            continue
        if section == "rates":
            if indent == 2 and ":" in stripped:
                key, value = stripped.split(":", 1)
                key = key.strip().upper()
                try:
                    config["rates"][key] = float(value.strip())
                except ValueError as error:
                    raise EconomyError(f"rates.{key} не число: {value!r}") from error
            continue
        if section != "topup":
            continue
        if indent == 2 and stripped.endswith(":"):
            current = stripped[:-1].strip()
            config["topup"][current] = {}
        elif indent == 4 and current and ":" in stripped:
            key, value = stripped.split(":", 1)
            key, value = key.strip(), value.strip().strip('"').strip("'")
            try:
                config["topup"][current][key] = (
                    float(value) if key in ("threshold", "topup") else value
                )
            except ValueError as error:
                raise EconomyError(f"topup.{current}.{key} не число: {value!r}") from error
    return config


def rub_rate(rates: dict, currency) -> float | None:
    """Курс валюты к рублю из config/economy.yaml; None — курс не задан."""
    if not currency:
        return None
    value = rates.get(str(currency).upper())
    return float(value) if isinstance(value, (int, float)) else None


def rub_amount(value, currency, rates: dict, *, daily: dict | None = None,
               day: str | None = None) -> float | None:
    """Сумма в рублях: официальный курс ЦБ на дату, иначе ручной курс конфига."""
    rate = _daily_rate(daily, currency, day)
    if rate is None:
        rate = rub_rate(rates, currency)
    if rate is None:
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    return round(amount * rate, 2)


def _daily_rate(daily: dict | None, currency, day: str | None) -> float | None:
    """Официальный курс ЦБ, действующий на `day`; None — нет данных за день."""
    if not daily or not day or not isinstance(day, str):
        return None
    try:
        return rates_tool.rate_on(daily, str(currency or ""), day)
    except (TypeError, ValueError):
        return None


def rub_money(money: dict, rates: dict, *, daily: dict | None = None,
              day: str | None = None) -> tuple[float, list[str]]:
    """Сумма денежной карты в рублях и валюты, для которых курса нет."""
    total = 0.0
    missing: list[str] = []
    for currency, value in (money or {}).items():
        rate = _daily_rate(daily, currency, day)
        if rate is None:
            rate = rub_rate(rates, currency)
        if rate is None or not isinstance(value, (int, float)):
            missing.append(str(currency))
            continue
        total += float(value) * rate
    return round(total, 2), missing


def rub_by_days(rows: list[dict], rates: dict, daily: dict | None = None
                ) -> tuple[float, list[str], int]:
    """Рубли по строкам `by_day`: каждая трата — по курсу ЦБ на её дату.

    Возвращает (сумма, валюты без курса, число дней, где взят ручной курс).
    Строки без денег пропускаются; дни без официального курса считаются по
    ручному курсу конфига, и это видно в третьем числе.
    """
    total = 0.0
    missing: list[str] = []
    fallback_days = 0
    official = bool((daily or {}).get("days"))
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        day = str(row.get("day") or "")
        day_total = 0.0
        used_fallback = False
        for currency, value in (row.get("money") or {}).items():
            if not isinstance(value, (int, float)):
                continue
            rate = _daily_rate(daily, currency, day)
            if rate is None:
                rate = rub_rate(rates, currency)
                used_fallback = rate is not None
            if rate is None:
                code = str(currency).upper()
                if code not in missing:
                    missing.append(code)
                continue
            day_total += float(value) * rate
        total += round(day_total, 2)
        if used_fallback and official:
            fallback_days += 1
    return round(total, 2), missing, fallback_days


def _iso_date(value) -> date | None:
    moment = _parse_time(value)
    return moment.date() if moment else None


def _merged_window_levels(windows: list[dict] | None) -> list[tuple[datetime, float]]:
    """Уровни окон Codex, склеенные по времени сброса.

    `resets_at` одного и того же окна API отдаёт с джиттером в несколько секунд.
    Без склейки одно окно попадает в список 2–4 раза, и расход задваивается.
    """
    levels: list[tuple[datetime, float]] = []
    for window in windows or []:
        reset = _parse_time(window.get("reset_at"))
        level = window.get("used_percent")
        if reset is None or not isinstance(level, (int, float)):
            continue
        levels.append((reset, float(level)))
    levels.sort()
    merged: list[tuple[datetime, float]] = []
    for reset, level in levels:
        if merged and (reset - merged[-1][0]).total_seconds() <= RESET_MERGE_SECONDS:
            if level > merged[-1][1]:
                merged[-1] = (merged[-1][0], level)
        else:
            merged.append((reset, level))
    return merged


def codex_capacity(subscription: dict | None, spend_data: dict | None,
                   per_percent: float | None, today: date,
                   current_used: float | None = None,
                   current_reset_at: str | None = None) -> dict | None:
    """Ёмкость оплаченного месяца Codex: сколько израсходовано и сколько сгорело.

    Оплаченный месяц — `CAPACITY_DAYS` дней до `paid_until`. Ёмкость считаем по
    фактическим окнам: каждое окно даёт 100 п.п., независимо от того, сколько
    дней оно прожило. Окна Codex сбрасываются не строго раз в неделю — бывает
    и через 4–6 дней (смена плана, досрочный сброс), и тогда календарная норма
    `100 × дни / 7` занижает ёмкость и даёт «использовано 104,7% ёмкости» при
    нуле сгоревшего. Поэтому возможное = 100 п.п. × число окон.

    Израсходованное — не сумма приращений, а уровень каждого закрытого окна
    (`spend.json → codex_windows`, максимум процента до сброса) плюс текущий
    уровень живого окна. Так окно, потраченное на 60% и сброшенное, считается
    как 60 п.п., а не как 1.5.

    Сгоревшее — неиспользованная часть закрытых окон: `100 − уровень` по каждому.
    Неиспользованный остаток живого окна ещё не потерян: он сгорит только при
    сбросе, поэтому в «сгорело» не входит (панель показывает его отдельной
    строкой прогноза по недельному окну).

    Живое окно определяется по `current_reset_at`: если сброс из `spend.json`
    совпал с текущим, это живое окно и его уровень приходит в `current_used`;
    остальные окна месяца закрыты, даже если их плановая дата сброса ещё
    впереди.
    """
    if not subscription or not per_percent or spend_data is None:
        return None
    until = _iso_date(subscription.get("paid_until") or subscription.get("next_payment"))
    if until is None:
        return None
    start = until - timedelta(days=CAPACITY_DAYS)
    if today < start:
        return None
    elapsed = min((today - start).days + 1, CAPACITY_DAYS)
    levels = _merged_window_levels(spend_data.get("codex_windows"))
    current_reset = _parse_time(current_reset_at) if current_reset_at else None
    # Журналы Codex могут быть моложе оплаченного месяца: считаем ёмкость
    # только там, где есть наблюдение, иначе «упущено» раздувается молча.
    observed_from = None
    for reset, _ in levels:
        begin = (reset - timedelta(days=7)).date()
        if observed_from is None or begin < observed_from:
            observed_from = begin
    counted_from = max(start, observed_from) if observed_from else start
    observed_days = min((today - counted_from).days + 1, CAPACITY_DAYS) if today >= counted_from else 0
    used = 0.0
    closed: list[dict] = []
    for reset, level in levels:
        # Окно целиком прошло внутри оплаченного месяца → его уровень и есть расход.
        if (reset - timedelta(days=7)).date() < start:
            continue
        if current_reset is not None:
            if abs((reset - current_reset).total_seconds()) <= RESET_MERGE_SECONDS:
                continue  # живое окно: его уровень уже приходит в current_used
        elif reset.date() > today:
            continue  # без живого окна будущую отметку считать нечем
        used += level
        closed.append({"reset_at": reset.isoformat(), "used_percent": level})
    if current_used is not None:
        used += float(current_used)
    used = round(used, 1)
    # Ёмкость — по фактическим окнам: закрытые окна плюс живое, если оно есть.
    windows = len(closed) + (1 if current_used is not None else 0)
    if windows <= 0:
        return None
    possible = round(100.0 * windows, 1)
    # Сгорело — только неиспользованное в закрытых окнах; живое ещё не потеряно.
    lost = round(sum(max(0.0, 100.0 - item["used_percent"]) for item in closed), 1)
    return {
        "start": start.isoformat(),
        "until": until.isoformat(),
        "renewal": (subscription or {}).get("renewal") or "auto",
        "days": CAPACITY_DAYS,
        "days_elapsed": elapsed,
        # Полные дни после сегодняшнего: elapsed + days_left = days.
        "days_left": max(0, CAPACITY_DAYS - elapsed),
        "observed_from": counted_from.isoformat(),
        "observed_days": observed_days,
        "windows": windows,
        "windows_closed": len(closed),
        "closed_windows": len(closed),
        "norm_windows": round(observed_days / 7, 1),
        "points_possible": possible,
        "points_used": used,
        "points_lost": lost,
        "utilization_percent": round(used / possible * 100, 1) if possible else None,
        "possible_rub": round(possible * per_percent, 2),
        "used_rub": round(used * per_percent, 2),
        "lost_rub": round(lost * per_percent, 2),
        "source": "spend.json: codex_windows + текущее окно",
    }


def codex_control(windows: list[dict], subscriptions: list[dict], rates: dict,
                  weeks_per_month: float, *, daily: dict | None = None,
                  day: str | None = None, spend_data: dict | None = None,
                  now: datetime | None = None, quota: dict | None = None) -> dict | None:
    """Codex: месячная цена подписки → стоимость процента окна и остаток.

    Месяц ≈ `weeks_per_month` недельных окон, поэтому 1 п.п. недельного окна
    стоит месячную цену / (100 × weeks_per_month). Плюс `capacity` — сколько
    оплаченной ёмкости месяца израсходовано и сколько сгорит неиспользованной.
    `quota` — единый сигнал `route.codex_status`: `as_of`, `stale`, `blocked`
    по любому из двух окон (T-9000).
    """
    subscription = next(
        (item for item in subscriptions
         if "codex" in str(item.get("name") or "").lower()
         or "chatgpt" in str(item.get("name") or "").lower()),
        None,
    )
    if not subscription and not windows:
        return None

    monthly = subscription.get("amount") if subscription else None
    currency = (subscription or {}).get("currency")
    monthly_rub = rub_amount(monthly, currency, rates, daily=daily, day=day)
    weeks = float(weeks_per_month) if weeks_per_month and weeks_per_month > 0 else 4.33
    per_percent = round(monthly_rub / (100 * weeks), 4) if monthly_rub else None

    def window_block(window: dict, with_money: bool = False) -> dict:
        used = window.get("used_percent")
        used = float(used) if isinstance(used, (int, float)) else None
        left = round(100 - used, 1) if used is not None else None
        money = per_percent if with_money else None
        return {
            "used_percent": used,
            "left_percent": left,
            "reset_at": window.get("resets_at"),
            "used_rub": round(used * money, 2) if used is not None and money else None,
            "left_rub": round(left * money, 2) if left is not None and money else None,
        }

    week_window = next(
        (w for w in windows if w.get("window_minutes") == 10080),
        next((w for w in windows if w.get("window") == "secondary"), None),
    )
    five_window = next(
        (w for w in windows if w.get("window_minutes") == 300),
        next((w for w in windows if w.get("window") == "primary"), None),
    )
    week_block = window_block(week_window, with_money=True) if week_window else None
    # Сколько часов осталось до сброса: остаток окна сгорает, а не переносится.
    if week_block:
        reset = _parse_time(week_block.get("reset_at"))
        moment = now or datetime.now(timezone.utc)
        if reset:
            hours = max(0.0, (reset - moment).total_seconds() / 3600)
            week_block["hours_left"] = round(hours, 1)
            week_block["days_left"] = round(hours / 24, 1)
            week_block["burn_rub"] = week_block.get("left_rub")
    today = (now or datetime.now(timezone.utc)).astimezone().date()
    quota = quota or {}
    return {
        "name": (subscription or {}).get("name") or "Codex",
        "monthly": monthly,
        "currency": currency,
        "monthly_rub": monthly_rub,
        "weeks_per_month": weeks,
        "week_value_rub": round(monthly_rub / weeks, 2) if monthly_rub else None,
        "per_percent_rub": per_percent,
        "as_of": quota.get("as_of"),
        "age_minutes": quota.get("age_minutes"),
        "stale": bool(quota.get("stale", True)),
        "stale_after_minutes": quota.get("stale_after_minutes"),
        "threshold_percent": quota.get("threshold_percent"),
        "blocked": bool(quota.get("blocked")),
        "blocked_window": quota.get("blocked_window"),
        "week": week_block,
        "five_hour": window_block(five_window) if five_window else None,
        "capacity": codex_capacity(subscription, spend_data, per_percent, today,
                                   current_used=(week_block or {}).get("used_percent"),
                                   current_reset_at=(week_block or {}).get("reset_at")),
    }


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _age_minutes(generated, now: datetime) -> int | None:
    moment = _parse_time(generated)
    if moment is None:
        return None
    return max(0, int((now - moment).total_seconds() // 60))


def _load_json(path: Path) -> tuple[dict | None, str | None]:
    if not path.is_file():
        return None, "файл отсутствует"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return None, f"не читается ({type(error).__name__})"
    if not isinstance(data, dict):
        return None, "ожидался JSON-объект"
    return data, None


def _balance_value(item: dict) -> float | None:
    for key in ("available", "balance", "credit"):
        value = item.get(key)
        if isinstance(value, (int, float)) and value == value:
            return float(value)
    return None


def _subscriptions_from_report(report: dict) -> list[dict]:
    for item in report.get("sources", []):
        if item.get("source") == "subscriptions" and isinstance(item.get("items"), list):
            return item["items"]
    return []


def _warn(warnings: list[dict], code: str, severity: str, message: str, action: str = "") -> None:
    warnings.append({"code": code, "severity": severity, "message": message, "action": action})


def load_model_registry(path: Path = MODELS) -> list[dict]:
    """Читает имена моделей и провайдеров из config/models.yaml без секретов."""
    if not path.is_file():
        return []
    models: list[dict] = []
    current: dict | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        stripped = line.strip()
        if stripped.startswith("- model_name:"):
            name = stripped.split(":", 1)[1].strip().strip('"').strip("'")
            current = {"name": name, "target": "", "api_base": ""}
            models.append(current)
        elif current is not None and stripped.startswith("model:"):
            current["target"] = stripped.split(":", 1)[1].strip().strip('"').strip("'")
        elif current is not None and stripped.startswith("api_base:"):
            current["api_base"] = stripped.split(":", 1)[1].strip().strip('"').strip("'")
    return models


def _model_entries(report: dict, topups: list[dict], config: dict, cap: float | None,
                   *, exhausted: bool = False, codex_windows: list[dict] | None = None) -> list[dict]:
    """Причины, по которым модель/маршрут не будет выбран: ключ, баланс, лимит."""
    by_source = {str(item.get("source")): item for item in report.get("sources", [])}
    low = {item["source"] for item in topups}
    entries: list[dict] = []

    def source(name: str) -> dict:
        return by_source.get(name) or {}

    for model in load_model_registry():
        name = model["name"]
        provider = name.split("/", 1)[0]
        free = name == "zai/free" or name.endswith("/free")
        billing = "free" if free else "api"
        status, reason, action = "unknown", "нет источника проверки", "проверить ключ вручную"

        if free:
            status = "free"
            reason = "бесплатный тир — только L0, не для L1+"
            action = "использовать для L0/фона"
        elif provider == "deepseek":
            item = source("deepseek")
            value = _balance_value(item)
            if item.get("status") != "ok" or value is None:
                status, reason = "blocked", "DeepSeek: ключ/баланс не получены"
                action = "проверить DEEPSEEK_API_KEY и баланс"
            elif "deepseek" in low:
                status = "low"
                reason = f"DeepSeek: остаток {value:g} ниже порога"
                action = "пополнить или временно перейти на подписку"
            elif cap is None or cap <= 0 or exhausted:
                status, reason = "budget", ("недельный лимит неизвестен — платные вызовы запрещены" if cap is None else "недельный лимит 0 — платные вызовы запрещены" if cap <= 0
                                            else "недельный лимит исчерпан — платные вызовы запрещены")
                action = "поднять weekly_cap в config/budget.yaml"
            else:
                status, reason = "ok", f"DeepSeek: остаток {value:g} {item.get('currency') or 'USD'}"
                action = "можно выбирать: fast/deep"
        elif provider == "openai":
            item = source("openai")
            value = _balance_value(item)
            if item.get("status") not in ("ok", "manual") or value is None:
                status, reason = "blocked", "OpenAI: баланс не подтверждён"
                action = "обновить storage/habblaud-home/api-credit.json"
            elif "openai" in low:
                status = "low"
                reason = f"OpenAI: остаток {value:g} ниже порога"
                action = "пополнить платформенный баланс"
            elif cap is None or cap <= 0 or exhausted:
                status, reason = "budget", ("недельный лимит неизвестен — платные вызовы запрещены" if cap is None else "недельный лимит 0 — платные вызовы запрещены" if cap <= 0
                                            else "недельный лимит исчерпан — платные вызовы запрещены")
                action = "поднять weekly_cap в config/budget.yaml"
            else:
                status, reason = "ok", f"OpenAI: остаток {value:g} {item.get('currency') or 'USD'}"
                action = "можно выбирать: openai/chat, openai/reasoner"
        elif provider == "zai":
            if not config.get("zai_enabled", True):
                status = "potential"
                reason = "Z.ai: план не оплачен — потенциальный участник, проверка выключена"
                action = "после оплаты включить zai_enabled: true в config/economy.yaml"
            else:
                item = source("zai")
                if item.get("status") == "ok":
                    if cap is None or cap <= 0 or exhausted:
                        status, reason = "budget", ("недельный лимит неизвестен — платные вызовы запрещены" if cap is None else "недельный лимит 0 — платные вызовы запрещены" if cap <= 0
                                                    else "недельный лимит исчерпан — платные вызовы запрещены")
                        action = "поднять weekly_cap в config/budget.yaml"
                    else:
                        status, reason = "ok", "Z.ai: пакет активен"
                        action = "можно выбирать: zai/*"
                else:
                    status = "blocked"
                    reason = "Z.ai: " + str(item.get("detail") or item.get("status") or "пакет не активен")
                    action = "проверить ZAI_PLAN_API_KEY/подписку"
        elif provider == "gemini":
            status, reason = "blocked", "Gemini: гео-ограничение Google/ключ не проверяется"
            action = "не рассчитывать до смены IP-политики"
        elif provider == "anthropic":
            status, reason = "unknown", "Anthropic: ключ не настроен/нет источника баланса"
            action = "добавить ключ и источник проверки"
        elif provider in ("groq", "openrouter", "siliconflow"):
            status, reason = "unknown", f"{provider}: ключ/доступность не проверяются"
            action = "проверить ключ и маршрут"
        else:
            status, reason = "unknown", "провайдер без источника проверки"

        entries.append({
            "name": name,
            "target": model.get("target") or "",
            "provider": provider,
            "billing": billing,
            "status": status,
            "reason": reason,
            "action": action,
        })

    # Codex идёт по подписке, а не по API-балансу: отдельная строка.
    codex = source("codex-plan")
    status, reason, action = "unknown", "Codex: окно лимитов не получено", "проверить вход в Codex"
    windows = codex_windows if codex_windows is not None else (codex.get("windows") or [])
    if codex.get("status") == "ok":
        primary = next((w for w in windows if w.get("window") == "primary"), {})
        used = primary.get("used_percent")
        if isinstance(used, (int, float)) and used >= 95:
            status, reason, action = "blocked", f"Codex: окно занято {used:g}% — пауза", "дождаться сброса окна"
        else:
            shown = f"{used:g}%" if isinstance(used, (int, float)) else "ок"
            status, reason = "ok", f"Codex: подписка, окно {shown}"
            action = "можно выбирать: standard"
    entries.append({
        "name": "openai-codex", "target": "gpt-6.2-sol", "provider": "openai-codex",
        "billing": "plan", "status": status, "reason": reason, "action": action,
    })
    return entries


def _route_matchers(routes_config: dict | None = None) -> list[tuple[str, str]]:
    """Подстроки моделей из config/routes.yaml, длинные — первыми (I-0011)."""
    if routes_config is None:
        try:
            routes_config = route_tool.load_config()
        except (route_tool.RoutesError, OSError):
            return []
    pairs: list[tuple[str, str]] = []
    for name, spec in (routes_config.get("routes") or {}).items():
        for pattern in spec.get("match") or []:
            pairs.append((str(pattern).strip().lower(), name))
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


def _route_for_values(matchers: list[tuple[str, str]], *values) -> str | None:
    haystack = " ".join(str(value).lower() for value in values if value)
    for pattern, name in matchers:
        if pattern and pattern in haystack:
            return name
    return None


def cost_estimates(spend_data: dict | None,
                   routes_config: dict | None = None) -> dict:
    """Оценка до запуска по истории задач: пункты окна Codex и деньги API.

    Источник — `storage/spend.json → tasks` (снимок spend.py). Для `standard`
    считаются израсходованные процентные пункты окна на задачу, для `fast`/`deep`
    — средняя стоимость задачи в доминирующей валюте. Это оценка, а не гарантия:
    поле `samples` показывает, на скольких задачах она построена.
    """
    names = ("standard", "fast", "deep", "free")
    result: dict[str, dict] = {}
    week_points: dict[str, list[float]] = {name: [] for name in names}
    five_points: dict[str, list[float]] = {name: [] for name in names}
    money: dict[str, dict[str, list[float]]] = {name: {} for name in names}
    matchers = _route_matchers(routes_config)
    for task in ((spend_data or {}).get("tasks") or {}).values():
        rows = task.get("by_api") or []
        for item in rows if rows else [task]:
            name = _route_for_values(matchers, item.get("model"), item.get("label"),
                                     item.get("billing"), item.get("api"))
            if name not in names:
                continue
            for target, key in ((week_points, "codex_week"), (five_points, "codex_5h")):
                value = item.get(key)
                if value is None:
                    value = task.get(key)
                if isinstance(value, (int, float)) and value > 0:
                    target[name].append(float(value))
            for currency, amount in (item.get("money") or {}).items():
                if isinstance(amount, (int, float)) and amount > 0:
                    money[name].setdefault(str(currency), []).append(float(amount))
    for name in names:
        if name == "free":
            result[name] = {"unit": "money", "value": 0.0, "currency": "USD",
                            "samples": 0, "source": "storage/spend.json",
                            "reason": "бесплатный маршрут — только L0"}
            continue
        if name == "standard":
            weeks = week_points[name]
            fives = five_points[name]
            result[name] = {
                "unit": "codex_window_points",
                "week_points": round(sum(weeks) / len(weeks), 2) if weeks else None,
                "five_hour_points": round(sum(fives) / len(fives), 2) if fives else None,
                "samples": max(len(weeks), len(fives)),
                "source": "storage/spend.json",
            }
            continue
        currencies = money[name]
        currency = max(currencies, key=lambda key: len(currencies[key])) if currencies else None
        values = currencies.get(currency, []) if currency else []
        result[name] = {
            "unit": "money",
            "value": round(sum(values) / len(values), 4) if values else None,
            "currency": currency,
            "samples": len(values),
            "source": "storage/spend.json",
        }
    return result


def codex_quota_snapshot(path: Path, *, now: datetime | None = None, config: dict | None = None) -> dict:
    settings = config if config is not None else load_config()
    return route_tool.codex_status(path, now, stale_minutes=int(settings["balance_stale_minutes"]))


def snapshot(*, now: datetime | None = None, config_path: Path = CONFIG,
             balances_path: Path = BALANCES, spend_path: Path = SPEND,
             budget_state_path: Path = BUDGET_STATE,
             budget_config_path: Path = BUDGET_CONFIG,
             subscriptions_path: Path = SUBSCRIPTIONS,
             daily_rates_path: Path = RATES_DAILY) -> dict:
    moment = now or datetime.now(timezone.utc)
    config = load_config(config_path)
    warnings: list[dict] = []
    topups: list[dict] = []
    renewals: list[dict] = []

    # --- бюджет недели ---
    state = None
    try:
        cap = budget_tool.load_cap(budget_config_path)
    except budget_tool.BudgetError:
        cap = None
        _warn(warnings, "budget-cap-unavailable", "critical",
              "недельный лимит не подтверждён: платные вызовы запрещены",
              "проверить явный weekly_cap в config/budget.yaml")
    try:
        state = budget_tool.load_state(budget_state_path, moment)
        totals = budget_tool.totals(state)
        budget = {"week": state["week"], "cap": cap, "used": totals["used"],
                  "spent": totals["spent"], "reserved": totals["reserved"],
                  "currency": config["currency"]}
        if cap is None:
            pass
        elif cap <= 0:
            _warn(warnings, "budget-disabled", "warn",
                  f"недельный лимит {cap} {config['currency']}: платные вызовы заблокированы",
                  "задать weekly_cap в config/budget.yaml после решения владельца")
        else:
            # Процент журнала резервов; фактический расход недели — в control.budget.
            budget["journal_percent"] = round(totals["used"] / cap * 100, 1)
    except (budget_tool.BudgetError, ArithmeticError, TypeError, ValueError) as error:
        state = None
        budget = {"week": None, "cap": cap, "used": None, "currency": config["currency"]}
        _warn(warnings, "budget-unreadable", "critical",
              f"журнал бюджета не читается: {error}", "проверить storage/budget.json")

    # --- балансы ---
    report, report_error = _load_json(balances_path)
    balances: list[dict] = []
    if report is None:
        _warn(warnings, "balances-missing", "warn",
              f"остатки недоступны: {report_error}", "запустить scripts/panel-balances.vbs")
    else:
        age = _age_minutes(report.get("generated_at"), moment)
        if age is None:
            _warn(warnings, "balances-unknown-age", "warn",
                  "у остатков нет корректной метки времени", "пересобрать storage/balances.json")
        elif age > int(config["balance_stale_minutes"]):
            severity = "critical" if age > int(config["balance_stale_minutes"]) * 3 else "warn"
            _warn(warnings, "balances-stale", severity,
                  f"остатки устарели на {age} мин (порог {config['balance_stale_minutes']})",
                  "проверить задание Планировщика AI-Hub balances")

        for item in report.get("sources", []):
            source = str(item.get("source") or "")
            if not source:
                continue
            status = str(item.get("status") or "unknown")
            value = _balance_value(item)
            entry = {
                "source": source,
                "status": status,
                "currency": item.get("currency"),
                "balance": value,
                "as_of": item.get("as_of") or report.get("generated_at"),
            }
            balances.append(entry)

            if status not in ("ok", "manual"):
                if status not in ("subscriptions", "codex-plan"):
                    _warn(warnings, "provider-unavailable", "info",
                          f"{source}: статус {status}" + (f" — {item.get('detail')}" if item.get("detail") else ""),
                          "проверить ключ/подписку, если источник нужен")
                continue
            rule = config["topup"].get(source)
            if not rule or value is None:
                continue
            threshold = float(rule.get("threshold") or 0)
            rule_currency = str(rule.get("currency") or "").upper()
            entry_currency = str(entry["currency"] or "").upper()
            if rule_currency and entry_currency and rule_currency != entry_currency:
                _warn(warnings, "currency-mismatch", "info",
                      f"{source}: остаток в {entry_currency}, порог в {rule_currency} — "
                      "порог не сравнивается",
                      "привести валюту порога и счёта к одной")
                continue
            if value >= threshold:
                continue
            amount = round(max(float(rule.get("topup") or 0), threshold - value), 2)
            severity = "critical" if value < threshold / 2 else "warn"
            _warn(warnings, "low-balance", severity,
                  f"{source}: остаток {value:g} {entry['currency'] or rule.get('currency', '')} "
                  f"ниже порога {threshold:g}",
                  f"пополнить на {amount:g} {rule.get('currency', '')}")
            topups.append({
                "source": source,
                "currency": entry["currency"] or rule.get("currency"),
                "current": value,
                "threshold": threshold,
                "recommend": amount,
            })

    # --- подписки ---
    items = _subscriptions_from_report(report or {})
    if not items and subscriptions_path.is_file():
        try:
            import balances as balances_tool  # noqa: E402
            items = balances_tool.parse_subscriptions(subscriptions_path.read_text(encoding="utf-8"))
            for item in items:
                days = balances_tool.days_until(item.get("next_payment"))
                item["days_left"] = days
                item["paid_days_left"] = balances_tool.days_until(item.get("paid_until"))
        except (OSError, ImportError):
            items = []
    for item in items:
        days = item.get("days_left")
        renewal = str(item.get("renewal") or "auto").strip().lower()
        # Отменённое продление — не платёж, а дата окончания: напоминать не о
        # чем, поэтому `next_payment` может быть пустым, а строка живёт в панели
        # как «действует до». Решение владельца 2026-12-09 (T-9000).
        if renewal == "cancelled" and item.get("paid_until"):
            renewals.append({
                "name": item.get("name"),
                "amount": item.get("amount"),
                "currency": item.get("currency"),
                "next_payment": None,
                "paid_until": item.get("paid_until"),
                "days_left": item.get("paid_days_left"),
                "renewal": "cancelled",
            })
            continue
        if not isinstance(days, int):
            continue
        entry = {
            "name": item.get("name"),
            "amount": item.get("amount"),
            "currency": item.get("currency"),
            "next_payment": item.get("next_payment"),
            "paid_until": item.get("paid_until"),
            "days_left": days,
            "renewal": renewal,
        }
        renewals.append(entry)
        if days <= int(config["renewal_warn_days"]):
            severity = "critical" if days <= 2 else "warn"
            _warn(warnings, "subscription-due", severity,
                  f"{entry['name']}: платёж через {days} дн. "
                  f"({entry['amount']} {entry['currency']})",
                  "подтвердить продление и пополнить способ оплаты")

    # --- расход API ---
    spend_data, spend_error = _load_json(spend_path)
    spend = {"7d": {}, "30d": {}}
    if spend_data is None:
        _warn(warnings, "spend-missing", "info",
              f"история расходов недоступна: {spend_error}", "запустить tools/spend.py")
    else:
        for period in ("7", "30"):
            totals = ((spend_data.get("periods") or {}).get(period) or {}).get("totals") or {}
            money = totals.get("money") or {}
            spend[f"{period}d"] = {key: round(float(value), 2)
                                   for key, value in money.items()
                                   if isinstance(value, (int, float))}

    # --- контроль в рублях: бюджет недели и оплаченная подписка Codex ---
    rates = config["rates"]
    today_iso = moment.astimezone().date().isoformat()
    daily = rates_tool.load_cache(daily_rates_path) if daily_rates_path else {"days": {}}
    daily_days = daily.get("days") or {}
    latest_official = rates_tool.as_of(daily)
    if not daily_days:
        _warn(warnings, "rates-daily-missing", "info",
              "официальные курсы ЦБ не собраны: оценка в рублях идёт по ручному курсу "
              "config/economy.yaml → rates",
              "проверить задание «AI-Hub balances» и tools/rates.py")
    elif latest_official:
        stale_days = (datetime.fromisoformat(today_iso).date()
                      - datetime.fromisoformat(latest_official).date()).days
        if stale_days > 3:
            _warn(warnings, "rates-daily-stale", "warn",
                  f"официальные курсы ЦБ не обновлялись {stale_days} дн. "
                  f"(последний {latest_official})",
                  "проверить сеть и задание «AI-Hub balances» (tools/rates.py)")
    # Календарная неделя Пн–Вс (МСК): бюджет считается с понедельника, а не за
    # скользящие 7 дней. Строки by_day в spend.json уже разложены по датам МСК.
    week_start, week_end = budget_tool.week_bounds(moment)
    week_start_day = week_start.date()
    week_end_day = (week_end - timedelta(days=1)).date()
    today_date = budget_tool.to_msk(moment).date()
    rolling = ((spend_data or {}).get("periods") or {}).get("7") or {}
    rolling_rows = rolling.get("by_day")
    rolling_totals = rolling.get("totals") or {}
    if rolling_rows is None and rolling_totals.get("sessions") == 0 and rolling_totals.get("money") == {}:
        rolling_rows = []
    # Missing or malformed daily evidence cannot be interpreted as zero.
    if isinstance(rolling_rows, list):
        try:
            seen = set()
            for row in rolling_rows:
                day = date.fromisoformat(row["day"])
                money = row["money"]
                if day in seen or day > today_date or not isinstance(money, dict):
                    raise ValueError("invalid daily row")
                seen.add(day)
                for currency, value in money.items():
                    if (not isinstance(currency, str) or not currency or
                            type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                        raise ValueError("invalid daily amount")
            if not rolling_rows and rolling_totals.get("money"):
                raise ValueError("daily money missing")
        except (TypeError, ValueError, KeyError, ArithmeticError):
            rolling_rows = None
            _warn(warnings, "spend-invalid-days", "critical",
                  "дневные расходы повреждены: остаток бюджета неизвестен",
                  "пересобрать локальную историю расходов")
    week_rows = [row for row in rolling_rows
                 if isinstance(row, dict)
                 and week_start_day.isoformat() <= str(row.get("day") or "") <= today_date.isoformat()] \
        if isinstance(rolling_rows, list) else []
    if isinstance(rolling_rows, list):
        api_week_rub, missing_rates, fallback_days = rub_by_days(week_rows, rates, daily)
    else:
        api_week_rub, missing_rates = 0.0, []
        fallback_days = 0
    if fallback_days:
        _warn(warnings, "rates-fallback", "info",
              f"за {fallback_days} дн. нет официального курса ЦБ — взят ручной курс "
              "config/economy.yaml → rates",
              "дождаться следующей сборки курсов (tools/rates.py)")
    if missing_rates:
        _warn(warnings, "rates-missing", "info",
              f"нет курса к рублю для {', '.join(missing_rates)}: "
              "оценка бюджета неполная",
              "добавить курс в config/economy.yaml → rates")
    # Без spend.json «0 из 1000» выглядел бы как настоящий ноль: честнее «нет данных».
    spent_rub = None if (missing_rates or not isinstance(rolling_rows, list)) else api_week_rub
    spend_as_of = _parse_time((spend_data or {}).get("generated_at"))
    unknown_prices = any(row.get("unpriced_sessions") for row in week_rows)
    if any("unpriced_sessions" not in row for row in week_rows):
        unknown_prices |= any(item.get("code") == "unpriced-models"
                              for item in (spend_data or {}).get("warnings", []))
    spend_fresh = bool(spend_as_of and week_start <= spend_as_of <= moment
                       and moment - spend_as_of <= timedelta(minutes=config["balance_stale_minutes"]))
    days_elapsed = max(1, min(7, (today_date - week_start_day).days + 1))
    days_left = max(0, (week_end_day - today_date).days)
    budget_rub = {
        "cap": cap,
        "currency": config["currency"],
        "period": "calendar-week",
        "period_days": 7,
        "week_start": week_start_day.isoformat(),
        "week_end": week_end_day.isoformat(),
        "days_elapsed": days_elapsed,
        "days_left": days_left,
        "spent_rub": spent_rub,
        "spend_fresh": spend_fresh,
        "unknown_prices": unknown_prices,
        "observed_rub": spent_rub,
        "available_rub": None,
        "left_rub": None,
        "committed_rub": None,
        "separate_rub": None,
        "reserved_rub": None,
        "percent": None,
        "missing_rates": missing_rates,
        "rates_source": "official" if (daily_days and week_rows
                                       and fallback_days < len(week_rows)) else "manual",
    }
    if state is not None and cap is not None:
        try:
            amounts = budget_tool.aggregate_amounts(state, budget_rub, moment)
        except (budget_tool.BudgetError, ArithmeticError, TypeError, ValueError) as error:
            budget_rub["available_reason"] = str(error)
        else:
            committed = sum(amounts.values())
            left = float(budget_tool.Decimal(str(cap)) - committed)
            budget_rub.update(
                available_rub=left, left_rub=left, committed_rub=float(committed),
                separate_rub=float(amounts["separate"]), reserved_rub=float(amounts["reserved"]),
                percent=None if cap <= 0 else round(float(committed) / cap * 100, 1),
            )
    else:
        budget_rub["available_reason"] = ("недельный лимит неизвестен" if cap is None else "журнал бюджета недоступен")
    # Прогноз темпа: по наблюдаемой трате, не по неподтверждённым резервам.
    if spent_rub is not None and spent_rub > 0 and cap is not None and cap > 0:
        average_daily = spent_rub / days_elapsed
        budget_rub["days_to_zero"] = max(0, int((cap - spent_rub) / average_daily))
    else:
        budget_rub["days_to_zero"] = None
    week_label = week_start_day.strftime("%d.%m")
    if cap is not None and cap > 0 and budget_rub["percent"] is not None:
        percent = budget_rub["percent"]
        committed = budget_rub["committed_rub"]
        if percent >= 100:
            _warn(warnings, "budget-exhausted", "critical",
                  f"траты и резервы API с начала недели ({week_label}) заняли лимит: "
                  f"{committed:g} из {cap:g} {config['currency']}",
                  "остановить платные вызовы или поднять weekly_cap решением владельца")
        elif percent >= float(config["spend_warn_percent"]):
            days = budget_rub.get("days_to_zero")
            tail = f"; при текущем темпе хватит на {days} дн." if days is not None else ""
            _warn(warnings, "budget-pressure", "warn",
                  f"занято {percent:g}% недельного лимита API "
                  f"({committed:g} из {cap:g} {config['currency']}, с {week_label}){tail}",
                  "сократить объём или выбрать более дешёвый маршрут")

    codex_quota = codex_quota_snapshot(balances_path, now=moment, config=config)
    codex_windows = codex_quota.get("windows") or []
    codex = codex_control(codex_windows, items, rates,
                          config["codex_weeks_per_month"], daily=daily, day=today_iso,
                          spend_data=spend_data, now=moment, quota=codex_quota)
    if codex:
        threshold = codex.get("threshold_percent") or 95
        for label, key in (("недели", "week"), ("5 часов", "five_hour")):
            block = codex.get(key) or {}
            used = block.get("used_percent")
            if isinstance(used, (int, float)) and used >= threshold:
                _warn(warnings, "codex-window", "warn",
                      f"окно {label} Codex занято {used:g}% — маршрут standard на паузе",
                      "дождаться сброса окна или перейти на API-маршрут")
    cutoff = (datetime.fromisoformat(today_iso).date()
              - timedelta(days=DAILY_RATES_KEEP_DAYS)).isoformat()
    estimates = cost_estimates(spend_data)
    standard = estimates.get("standard") or {}
    if isinstance(standard.get("week_points"), (int, float)) and codex and codex.get("per_percent_rub"):
        standard["rub"] = round(standard["week_points"] * codex["per_percent_rub"], 2)
    for name in ("fast", "deep"):
        estimate = estimates.get(name) or {}
        if isinstance(estimate.get("value"), (int, float)) and estimate.get("currency"):
            estimate["rub"] = rub_amount(estimate["value"], estimate["currency"], rates,
                                         daily=daily, day=today_iso)
    if isinstance(rolling_rows, list):
        rolling_rub, rolling_missing, rolling_fallback = rub_by_days(rolling_rows, rates, daily)
    else:
        rolling_rub, rolling_missing, rolling_fallback = None, [], 0
    control = {
        "currency": config["currency"],
        "rates": rates,
        "rates_daily": {
            "source": daily.get("source") or rates_tool.SOURCE,
            "as_of": latest_official,
            "generated_at": daily.get("generated_at"),
            "days": {day: table for day, table in sorted(daily_days.items())
                     if day >= cutoff and table},
        } if daily_days else None,
        "api": {"money": spend.get("7d") or {},
                "rub": None if rolling_missing else rolling_rub,
                "missing_rates": rolling_missing,
                "fallback_days": rolling_fallback},
        "budget": budget_rub,
        "codex": codex,
        "estimates": estimates,
    }

    warnings.sort(key=lambda item: (-SEVERITY_ORDER.get(item["severity"], 0), item["code"]))
    critical = any(item["severity"] == "critical" for item in warnings)
    exhausted = bool(cap is not None and cap > 0 and budget_rub["committed_rub"] is not None and budget_rub["committed_rub"] >= cap)
    models = _model_entries(report or {}, topups, config, cap, exhausted=exhausted,
                            codex_windows=codex_windows)
    model_summary: dict[str, int] = {}
    for item in models:
        model_summary[item["status"]] = model_summary.get(item["status"], 0) + 1
    return {
        "generated_at": moment.isoformat(),
        "currency": config["currency"],
        "budget": budget,
        "control": control,
        "balances": balances,
        "topups": topups,
        "renewals": renewals,
        "spend": spend,
        "warnings": warnings,
        "models": models,
        "model_summary": model_summary,
        "ok": not critical,
    }


def _write_json_atomic(path: Path, data: dict) -> None:
    hubio.write_json_atomic(path, data)


def render(result: dict) -> str:
    stamp = result["generated_at"][:16].replace("T", " ")
    try:
        stamp = datetime.fromisoformat(result["generated_at"]).astimezone().strftime(
            "%Y-%m-%d %H:%M %Z")
    except (ValueError, TypeError):
        pass
    lines = [f"Экономика AI-Hub — {stamp}", ""]
    control = result.get("control") or {}
    weekly = control.get("budget") or {}
    cap = weekly.get("cap", result["budget"].get("cap"))
    currency = result["currency"]
    if cap is None:
        lines.append("Бюджет недели: лимит неизвестен — платные вызовы отключены")
    elif cap <= 0:
        lines.append(f"Бюджет недели: лимит {cap} {currency} — платные вызовы отключены")
    else:
        spent = weekly.get("spent_rub")
        if spent is None:
            lines.append(f"Бюджет недели: лимит {cap:g} {currency}, расход API не пересчитан")
        else:
            left = weekly.get("left_rub")
            percent = weekly.get("percent")
            since = ""
            week_start = weekly.get("week_start")
            if isinstance(week_start, str) and len(week_start) >= 10:
                since = f" (с {week_start[8:10]}.{week_start[5:7]})"
            lines.append(
                f"Бюджет недели: потрачено {spent:g} из {cap:g} {currency}"
                + (f" ({percent:g}%)" if isinstance(percent, (int, float)) else "")
                + (f", доступно для новых запусков {left:g} {currency}" if left is not None
                   else ", доступный остаток неизвестен")
                + f" — API с начала календарной недели{since}"
                + (f"; при текущем темпе хватит на {weekly['days_to_zero']} дн."
                   if weekly.get("days_to_zero") is not None else "")
            )

    for label, key in (("последние 7 дней", "7d"), ("последние 30 дней", "30d")):
        money = result["spend"].get(key) or {}
        if money:
            text = ", ".join(f"{value:g} {currency}" for currency, value in money.items())
            lines.append(f"Расход API за {label}: {text}")

    codex = control.get("codex")
    if codex:
        monthly = ""
        if codex.get("monthly_rub") is not None:
            monthly = (f" {codex['monthly']:g} {codex['currency']} ≈ {codex['monthly_rub']:g} {currency}"
                       f" в месяц; 1 п.п. недели ≈ {codex['per_percent_rub']:g} {currency}")
        lines.append(f"Codex: {codex['name']}," + monthly)
        for label, key in (("неделя", "week"), ("5 часов", "five_hour")):
            window = codex.get(key) or {}
            if window.get("used_percent") is None:
                continue
            tail = ""
            if window.get("used_rub") is not None:
                tail = f" ≈ {window['used_rub']:g} {currency}"
            left = ""
            if window.get("left_rub") is not None:
                left = (f", осталось {window['left_percent']:g}%"
                        f" (≈ {window['left_rub']:g} {currency})")
            lines.append(f"  окно {label}: занято {window['used_percent']:g}%{tail}{left}")
            if label == "неделя" and window.get("hours_left") is not None:
                when = window.get("reset_at")
                try:
                    stamp_reset = datetime.fromisoformat(
                        str(when).replace("Z", "+00:00")).astimezone().strftime("%d.%m %H:%M")
                except (ValueError, TypeError):
                    stamp_reset = ""
                burn = window.get("burn_rub")
                lines.append(
                    f"    сброс {stamp_reset} (через {window['hours_left']:g} ч)"
                    + (f": {burn:g} {currency} сгорит, если не использовать" if burn else ""))
        if codex.get("as_of") is not None:
            stale_note = "устарел" if codex.get("stale") else "свежий"
            age = (f", возраст {codex['age_minutes']} мин"
                   if codex.get("age_minutes") is not None else "")
            lines.append(f"  сигнал квоты {stale_note}"
                         f" (as_of {str(codex['as_of'])[:16].replace('T', ' ')}{age})")
        if codex.get("blocked"):
            lines.append(f"  порог {codex.get('threshold_percent') or 95}%: "
                         f"маршрут standard на паузе до сброса окна")
        capacity = codex.get("capacity")
        if capacity:
            lines.append(
                f"  оплаченный месяц {capacity['start'][8:10]}.{capacity['start'][5:7]}–"
                f"{capacity['until'][8:10]}.{capacity['until'][5:7]}: прожито "
                f"{capacity['days_elapsed']} из {capacity['days']} дн., осталось "
                f"{capacity['days_left']} полных дн.")
            observed = capacity.get("observed_from")
            windows_note = (f" · окон {capacity.get('windows', '?')} "
                            f"(по календарю {capacity.get('norm_windows', '?')})")
            if observed and observed != capacity["start"]:
                lines.append(
                    f"    журналы Codex только с {observed[8:10]}.{observed[5:7]} "
                    f"({capacity['observed_days']} дн.): доступно "
                    f"{capacity['points_possible']:g} п.п. (≈ {capacity['possible_rub']:g} {currency})"
                    + windows_note)
            else:
                lines.append(f"    доступно {capacity['points_possible']:g} п.п. "
                             f"(≈ {capacity['possible_rub']:g} {currency})" + windows_note)
            lines.append(
                f"    израсходовано {capacity['points_used']:g} п.п. "
                f"(≈ {capacity['used_rub']:g} {currency}), упущено "
                f"{capacity['points_lost']:g} п.п. (≈ {capacity['lost_rub']:g} {currency})"
                + (f" · {capacity['utilization_percent']:g}% ёмкости"
                   if capacity.get("utilization_percent") is not None else ""))

    daily_block = control.get("rates_daily") or {}
    daily_days = daily_block.get("days") or {}
    latest_official = daily_block.get("as_of")
    if daily_days and latest_official:
        official = daily_days.get(latest_official) or {}
        shown = ", ".join(f"1 {code} = {value:g} {currency}"
                          for code, value in official.items()
                          if str(code).upper() != currency.upper())
        if shown:
            lines.append(f"Курсы ЦБ по датам: {shown} (на {latest_official}); "
                         "недельный расход считается по курсу каждого дня")
    rates = control.get("rates") or {}
    if rates:
        shown = ", ".join(f"1 {code} = {value:g} {currency}"
                          for code, value in rates.items() if str(code).upper() != currency.upper())
        if shown:
            lines.append(f"Курс оценки: {shown} (config/economy.yaml — запасной, "
                         "если за дату нет курса ЦБ)")

    if result["balances"]:
        lines.append("Остатки: " + "; ".join(
            f"{item['source']} {item['balance'] if item['balance'] is not None else '—'} "
            f"{item['currency'] or ''} ({item['status']})"
            for item in result["balances"]
            if item["status"] in ("ok", "manual")
        ))
    if result["renewals"]:
        lines.append("Подписки: " + "; ".join(
            (f"{item['name']} — продление отменено, действует до {item.get('paid_until')}"
             f" ({item['days_left']} дн.)")
            if item.get("renewal") == "cancelled"
            else f"{item['name']} — через {item['days_left']} дн."
            for item in result["renewals"]
        ))
    if result["topups"]:
        lines.append("Пополнение: " + "; ".join(
            f"{item['source']} → {item['recommend']:g} {item['currency']}" for item in result["topups"]
        ))

    if result["warnings"]:
        lines.append("")
        lines.append("Предупреждения:")
        for warning in result["warnings"]:
            mark = {"critical": "!!", "warn": " !", "info": "  "}.get(warning["severity"], "  ")
            lines.append(f"{mark} [{warning['code']}] {warning['message']}")
            if warning.get("action"):
                lines.append(f"      действие: {warning['action']}")
    lines.append("")
    lines.append("Итог: " + ("есть критичное предупреждение." if not result["ok"] else "критичных проблем нет."))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Экономический обзор AI-Hub")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 3 при критичном предупреждении")
    parser.add_argument("--config", default=None)
    parser.add_argument("--balances", default=None)
    parser.add_argument("--spend", default=None)
    parser.add_argument("--budget-state", default=None)
    parser.add_argument("--budget-config", default=None)
    parser.add_argument("--out", default=None, help="записать JSON для рабочей панели")
    parser.add_argument("--rates-daily", default=None,
                        help="кэш официальных курсов ЦБ (storage/rates-daily.json)")
    args = parser.parse_args(argv)

    try:
        result = snapshot(
            config_path=Path(args.config) if args.config else CONFIG,
            balances_path=Path(args.balances) if args.balances else BALANCES,
            spend_path=Path(args.spend) if args.spend else SPEND,
            budget_state_path=Path(args.budget_state) if args.budget_state else BUDGET_STATE,
            budget_config_path=Path(args.budget_config) if args.budget_config else BUDGET_CONFIG,
            daily_rates_path=Path(args.rates_daily) if args.rates_daily else RATES_DAILY,
        )
    except EconomyError as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 3

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(out, result)
        if not args.json:
            print(f"Экономика записана: {out}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render(result))
    return 3 if (args.strict and not result["ok"]) else 0


if __name__ == "__main__":
    sys.exit(main())
