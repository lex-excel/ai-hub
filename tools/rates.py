#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Официальные курсы ЦБ РФ по датам — для оценки расходов в рублях.

Панель и `tools/economy.py` пересчитывают рубли по курсу на дату каждой
траты, а не одним ручным курсом. Источник — официальный XML ЦБ РФ
(`XML_daily.asp`): одна таблица на дату, значение «Value / Nominal» в рублях
за единицу валюты. Для дня без публикации (выходной, праздник) берётся
последняя опубликованная не позже этого дня ставка — так же, как она
действует официально.

Кэш: `storage/rates-daily.json` (runtime, в Git не входит):

    {
      "source": "ЦБ РФ, cbr.ru/scripts/XML_daily.asp",
      "generated_at": "...",           # когда последний раз успешно тянули сеть
      "days": {"2026-12-05": {"USD": 83.3782, "KZT": 0.182363}},
      "checked": {"2026-12-06": {"rate_date": "2026-12-05", "at": "..."}},
      "last_error": null
    }

Ручное обновление не нужно: `scripts/panel-balances.vbs` и
`scripts/start-home-assistant.ps1` запускают этот инструмент перед
`economy.py` в обычном цикле сборки панели. Без сети панель продолжает
работать на последнем кэше, а `economy.py` предупреждает об этом.

Использование:
    py -3 -B tools/rates.py                 # дособрать недостающие даты
    py -3 -B tools/rates.py --json
    py -3 -B tools/rates.py --date 2026-12-05
    py -3 -B tools/rates.py --offline       # только показать кэш

Код возврата: 0 — кэш в порядке или сеть недоступна (панель не ломаем);
2 — ошибка аргументов.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent

CONFIG = HUB / "config" / "economy.yaml"
SPEND = HUB / "storage" / "spend.json"
CACHE = HUB / "storage" / "rates-daily.json"

SOURCE = "ЦБ РФ, cbr.ru/scripts/XML_daily.asp"
CBR_URL = "http://www.cbr.ru/scripts/XML_daily.asp?date_req={date}"
DEFAULT_CURRENCIES = ("USD", "EUR", "KZT")
KEEP_DAYS = 400
REFRESH_MINUTES = 60
BACKFILL_DAYS = 120


class RatesError(RuntimeError):
    """Курсы не читаются или источник ответил не тем."""


# ---------------------------------------------------------------- ЦБ РФ

def parse_cbr(payload: bytes) -> tuple[str, dict[str, float]]:
    """XML ЦБ РФ → (дата публикации YYYY-MM-DD, {валюта: рублей за единицу}).

    ЦБ отдаёт Value за Nominal единиц (для KZT — за 100), поэтому делим.
    Кодировка документа — windows-1251.
    """
    try:
        root = ET.fromstring(payload.decode("cp1251"))
    except (UnicodeDecodeError, ET.ParseError) as error:
        raise RatesError(f"XML ЦБ не разобран: {type(error).__name__}") from error
    if root.tag != "ValCurs":
        raise RatesError(f"неожиданный корень XML ЦБ: {root.tag!r}")
    published = _iso_date(root.get("Date") or "")
    if not published:
        raise RatesError("в XML ЦБ нет даты публикации")
    rates: dict[str, float] = {}
    for node in root.findall("Valute"):
        code = (node.findtext("CharCode") or "").strip().upper()
        value = (node.findtext("Value") or "").strip().replace(",", ".")
        nominal = (node.findtext("Nominal") or "1").strip().replace(",", ".")
        if not code or not value:
            continue
        try:
            per_unit = float(value) / float(nominal)
        except (ValueError, ZeroDivisionError):
            continue
        if per_unit > 0:
            rates[code] = round(per_unit, 6)
    if not rates:
        raise RatesError("в XML ЦБ нет ни одной валюты")
    return published, rates


def fetch_cbr(day: date, timeout: float = 15.0) -> tuple[str, dict[str, float]]:
    """Запросить официальную таблицу на дату (ЦБ вернёт последнюю не позже)."""
    url = CBR_URL.format(date=day.strftime("%d/%m/%Y"))
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (compatible; AI-Hub/1.0; rates.py)"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read()
    return parse_cbr(payload)


def _iso_date(text: str) -> str:
    for pattern in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), pattern).date().isoformat()
        except ValueError:
            continue
    return ""


# ---------------------------------------------------------------- кэш

def load_cache(path: Path = CACHE) -> dict:
    cache = {"source": SOURCE, "generated_at": None, "days": {},
             "checked": {}, "last_error": None}
    if not path.is_file():
        return cache
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        cache["last_error"] = f"кэш курсов не читается: {type(error).__name__}"
        return cache
    if not isinstance(data, dict):
        cache["last_error"] = "кэш курсов: ожидался JSON-объект"
        return cache
    days = data.get("days")
    if isinstance(days, dict):
        for key, value in days.items():
            if isinstance(value, dict):
                cache["days"][str(key)] = {
                    str(code).upper(): float(rate)
                    for code, rate in value.items()
                    if isinstance(rate, (int, float)) and rate > 0
                }
    checked = data.get("checked")
    if isinstance(checked, dict):
        cache["checked"] = {str(key): value for key, value in checked.items()
                            if isinstance(value, dict)}
    cache["source"] = str(data.get("source") or SOURCE)
    cache["generated_at"] = data.get("generated_at")
    cache["last_error"] = data.get("last_error")
    return cache


def save_cache(cache: dict, path: Path = CACHE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent, suffix=".tmp",
        delete=False,
    ) as pending:
        temp_path = Path(pending.name)
        try:
            pending.write(json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            pending.close()
            temp_path.replace(path)
        finally:
            pending.close()
            temp_path.unlink(missing_ok=True)


def rate_on(cache: dict, currency: str, day: str, fallback: dict | None = None) -> float | None:
    """Официальный курс на дату: последняя публикация не позже дня.

    Если по датам курса нет совсем — ручной курс из `config/economy.yaml`.
    """
    code = str(currency or "").upper()
    if not code:
        return None
    days = (cache or {}).get("days") or {}
    for published in sorted(days, reverse=True):
        value = days[published].get(code)
        if published <= day and isinstance(value, (int, float)) and value > 0:
            return float(value)
    value = (fallback or {}).get(code)
    return float(value) if isinstance(value, (int, float)) else None


def as_of(cache: dict) -> str | None:
    days = (cache or {}).get("days") or {}
    return max(days) if days else None


# ---------------------------------------------------------------- нужные даты

def config_currencies(path: Path = CONFIG) -> set[str]:
    """Валюты из config/economy.yaml → rates, кроме рубля."""
    codes: set[str] = set()
    if not path.is_file():
        return codes
    in_rates = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if not line.startswith(" "):
            in_rates = stripped == "rates:"
            continue
        if in_rates and ":" in stripped:
            code = stripped.split(":", 1)[0].strip().upper()
            if code and code != "RUB":
                codes.add(code)
    return codes


def spend_currencies(path: Path = SPEND) -> set[str]:
    """Валюты, в которых есть расходы в storage/spend.json."""
    codes: set[str] = set()
    if not path.is_file():
        return codes
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return codes
    for period in (data.get("periods") or {}).values():
        if not isinstance(period, dict):
            continue
        for key in ("totals",):
            money = (period.get(key) or {}).get("money") or {}
            codes.update(str(code).upper() for code in money)
        for row in period.get("by_day") or []:
            if isinstance(row, dict):
                codes.update(str(code).upper() for code in (row.get("money") or {}))
    for task in (data.get("tasks") or {}).values():
        if isinstance(task, dict):
            codes.update(str(code).upper() for code in (task.get("money") or {}))
    return {code for code in codes if code and code != "RUB"}


def expense_days(path: Path = SPEND, today: date | None = None,
                 backfill_days: int = BACKFILL_DAYS) -> list[str]:
    """Даты трат из spend.json, по которым нужен официальный курс."""
    today = today or date.today()
    earliest = (today - timedelta(days=max(1, backfill_days))).isoformat()
    latest = today.isoformat()
    days: set[str] = set()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        for period in (data.get("periods") or {}).values():
            if not isinstance(period, dict):
                continue
            for row in period.get("by_day") or []:
                if not isinstance(row, dict):
                    continue
                money = row.get("money") or {}
                day = str(row.get("day") or "")
                if day and earliest <= day <= latest and any(
                        isinstance(value, (int, float)) and value for value in money.values()):
                    days.add(day)
    days.add(latest)
    return sorted(days)


def covered(cache: dict, day: str) -> bool:
    """Есть ли официальный курс, действующий на этот день."""
    return bool(as_of(cache) and as_of(cache) >= day)


def _minutes_since(stamp) -> float | None:
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return max(0.0, (datetime.now().astimezone() - moment).total_seconds() / 60)


def sync(cache: dict, days: list[str], currencies: set[str], *,
         fetch=None, today: date | None = None, refresh_minutes: int = REFRESH_MINUTES,
         sleep: float = 0.2, force: bool = False) -> dict:
    """Добрать официальные курсы на нужные даты; сеть — только по необходимости.

    Историческая дата запрашивается один раз навсегда: ставки за прошлое не
    меняются. Сегодняшняя (и вчерашняя) — не чаще `refresh_minutes`, потому
    что ЦБ публикует курс на следующий день в течение дня.
    """
    today = today or date.today()
    fetch = fetch or fetch_cbr
    wanted = [day for day in days if day <= today.isoformat()]
    stats = {"requested": len(wanted), "fetched": 0, "skipped": 0,
             "failed": 0, "errors": []}
    checked = cache.setdefault("checked", {})
    for index, day in enumerate(wanted):
        previous = checked.get(day)
        recent = day >= (today - timedelta(days=1)).isoformat()
        if previous and not force:
            age = _minutes_since(previous.get("at"))
            if not recent and covered(cache, day):
                stats["skipped"] += 1
                continue
            if recent and age is not None and age < refresh_minutes \
                    and covered(cache, day):
                stats["skipped"] += 1
                continue
        if index and stats["fetched"]:
            time.sleep(max(0.0, sleep))
        try:
            published, table = fetch(date.fromisoformat(day))
        except Exception as error:  # noqa: BLE001 — сеть не должна ронять панель
            stats["failed"] += 1
            stats["errors"].append(f"{day}: {type(error).__name__}: {error}")
            continue
        kept = {code: rate for code, rate in table.items() if code in currencies}
        if kept:
            bucket = cache["days"].setdefault(published, {})
            bucket.update(kept)
        checked[day] = {"rate_date": published,
                        "at": datetime.now().astimezone().isoformat(timespec="seconds")}
        stats["fetched"] += 1
    if stats["fetched"]:
        cache["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        cache["last_error"] = None
    elif stats["failed"]:
        cache["last_error"] = stats["errors"][-1]
    return stats


def prune(cache: dict, keep_days: int = KEEP_DAYS) -> None:
    """Оставить в кэше только недавние даты, чтобы файл не рос бесконечно."""
    if keep_days <= 0:
        return
    earliest = (date.today() - timedelta(days=keep_days)).isoformat()
    for key in ("days", "checked"):
        section = cache.get(key) or {}
        for day in [item for item in section if item < earliest]:
            section.pop(day, None)


# ---------------------------------------------------------------- CLI

def describe(cache: dict) -> str:
    days = cache.get("days") or {}
    latest = as_of(cache)
    if not latest:
        return "Курсы ЦБ РФ: кэш пуст — оценка в рублях идёт по config/economy.yaml → rates."
    age = (date.today() - date.fromisoformat(latest)).days
    tail = "сегодня" if age <= 0 else f"{age} дн. назад"
    codes: set[str] = set()
    for table in days.values():
        codes.update(table)
    values = []
    for code in ("USD", "EUR", "KZT") + tuple(sorted(codes - {"USD", "EUR", "KZT"})):
        value = rate_on(cache, code, latest)
        if value is not None:
            shown = f"{value:.6f}".rstrip("0").rstrip(".")
            values.append(f"{code} {shown}")
    return (f"Курсы ЦБ РФ: {len(days)} дн. в кэше, последний {latest} ({tail})\n"
            f"  {' · '.join(values)} ₽ за единицу")


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(prog="rates.py", description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="напечатать кэш JSON")
    parser.add_argument("--offline", action="store_true", help="не ходить в сеть")
    parser.add_argument("--force", action="store_true", help="перезапросить даже известные даты")
    parser.add_argument("--date", default=None, help="дособрать одну дату YYYY-MM-DD")
    parser.add_argument("--days", type=int, default=BACKFILL_DAYS,
                        help="сколько дней истории дособирать")
    parser.add_argument("--refresh-minutes", type=int, default=REFRESH_MINUTES)
    parser.add_argument("--config", default=None)
    parser.add_argument("--spend", default=None)
    parser.add_argument("--cache", default=None)
    args = parser.parse_args(argv)

    cache_path = Path(args.cache) if args.cache else CACHE
    config_path = Path(args.config) if args.config else CONFIG
    spend_path = Path(args.spend) if args.spend else SPEND
    cache = load_cache(cache_path)

    if args.date:
        try:
            day = date.fromisoformat(args.date)
        except ValueError:
            print(f"Дата не разобрана: {args.date!r}", file=sys.stderr)
            return 2
        days = [day.isoformat()]
    else:
        days = expense_days(spend_path, backfill_days=args.days)

    currencies = set(DEFAULT_CURRENCIES) | config_currencies(config_path) \
        | spend_currencies(spend_path)
    stats = {"requested": len(days), "fetched": 0, "skipped": 0, "failed": 0, "errors": []}
    if not args.offline:
        stats = sync(cache, days, currencies, refresh_minutes=args.refresh_minutes,
                     force=args.force or bool(args.date))
        prune(cache)
        save_cache(cache, cache_path)

    if args.json:
        print(json.dumps(cache, ensure_ascii=False, indent=2))
    else:
        print(describe(cache))
        if stats["fetched"]:
            print(f"  обновлено дат: {stats['fetched']}, пропущено: {stats['skipped']}")
        if stats["failed"]:
            print(f"  не удалось получить: {stats['failed']} — работаем на кэше",
                  file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
