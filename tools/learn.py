#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Журнал исходов и обучение выбору маршрута.

AI-Hub уже знает цену задачи (`storage/spend.json`) и её статус (карточка).
Этот модуль связывает их в журнал `storage/learning.jsonl` и считает, какой
маршрут реально даёт результат по каждому типу задачи.

Важно: обучение только ранжирует уже разрешённые маршруты. Оно не отменяет
`config/routes.yaml`, `tools/gate.py` и уровень данных. Мало наблюдений —
совет не выдаётся, работает правило из routes.yaml.

Использование:
    py -3 -B tools/learn.py sync
    py -3 -B tools/learn.py stats
    py -3 -B tools/learn.py advise --type code-change
    py -3 -B tools/learn.py record --task T-9000 --type code-change \
        --route standard --model gpt-6.2-sol --cost 0 --currency USD --accepted

Код возврата: 0 — успех, 3 — нет данных/ошибка входа.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

import balances as balances_tool  # noqa: E402
import hubio  # noqa: E402
import route as route_tool  # noqa: E402
from secret_scan import find_secrets  # noqa: E402

CONFIG = HUB / "config" / "learning.yaml"
LEDGER = HUB / "storage" / "learning.jsonl"
SPEND = HUB / "storage" / "spend.json"
TASKS = HUB / "tasks"
TASK_RE = re.compile(r"\bT-\d{4}\b")


class LearnError(RuntimeError):
    """Журнал или конфигурация обучения не читаются."""


def finite_nonnegative(value) -> bool:
    if type(value) not in (int,float): return False
    try: return value >= 0 and math.isfinite(value)
    except (OverflowError, TypeError, ValueError): return False


def safe_median(values):
    if not values: return None
    ordered=sorted(values); mid=len(ordered)//2
    if len(ordered)%2: return ordered[mid]
    a,b=ordered[mid-1],ordered[mid]
    return a+(b-a)/2


def known_identifier(value) -> bool:
    return (isinstance(value,str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}",value))
            and value.lower() not in ("unknown","none","null","n/a","unconfirmed","mixed","other","local")
            and not find_secrets(value,context=True))


def _split_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return [part.strip().strip('"').strip("'") for part in text.split(",") if part.strip()]


def load_config(path: Path = CONFIG) -> dict:
    """Порог наблюдений — learning.yaml, сопоставление моделей — routes.yaml."""
    config = {"min_samples": 3, "routes": []}
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if line.startswith("min_samples:"):
                try:
                    config["min_samples"] = int(line.split(":", 1)[1].strip())
                except ValueError as error:
                    raise LearnError(f"min_samples не число: {line!r}") from error
    try:
        routes_cfg = route_tool.load_config()
    except route_tool.RoutesError as error:
        raise LearnError(f"маршруты не читаются: {error}") from error
    for name, spec in (routes_cfg.get("routes") or {}).items():
        models = [str(item).strip() for item in (spec.get("match") or []) if str(item).strip()]
        config["routes"].append({"name": name, "models": models})
    return config


def route_for_model(model: str | None, config: dict | None = None) -> str:
    """Самая длинная совпавшая подстрока: free-модель не становится fast."""
    cfg = config or load_config()
    needle = (model or "").strip().lower()
    if not needle:
        return "unknown"
    best: tuple[int, str] | None = None
    for route in cfg["routes"]:
        for pattern in route.get("models", []):
            candidate = pattern.lower()
            if candidate and candidate in needle:
                if best is None or len(candidate) > best[0]:
                    best = (len(candidate), route["name"])
    return best[1] if best else "unknown"


def read_card(path: Path) -> tuple[dict, str]:
    # Единый reader хаба (I-0036): BOM, кавычки и пустые значения.
    return hubio.read_card(path)


def infer_type(meta: dict, body: str) -> str:
    explicit = (meta.get("type") or "").strip().lower()
    if explicit:
        return explicit
    text = f"{meta.get('title', '')}\n{body}".lower()
    if re.search(r"ревью|code.?review|проверь код", text):
        return "code-review"
    if re.search(r"\bплан\b|plan|архитектур|design", text):
        return "plan"
    if re.search(r"сводк|summary|отчёт|отчет", text):
        return "summary"
    if re.search(r"\bsql\b|data.?query|данн(ые|ых)|база данных", text):
        return "data-query"
    return "code-change"


def load_ledger(path: Path = LEDGER) -> list[dict]:
    if not path.is_file():
        return []
    entries = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            entries.append(item)
    return entries


def save_ledger(entries: list[dict], path: Path = LEDGER) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as pending:
        temp_path = Path(pending.name)
        try:
            for entry in entries:
                pending.write(json.dumps(entry, ensure_ascii=False) + "\n")
            pending.close()
            temp_path.replace(path)
        finally:
            pending.close()
            temp_path.unlink(missing_ok=True)


def record(task: str, task_type: str, route: str, *, model: str = "", provider: str = "",
           cost: float | None = None, currency: str = "", accepted: bool | None = None,
           attempts: int | None = None, minutes: float | None = None, note: str = "",
           source: str = "manual", ledger: Path = LEDGER,
           moment: datetime | None = None, run_id: str = "", confirmed_model: str = "",
           effort: str = "", weight: str = "", scope: str = "", evidence_checked: bool = False) -> dict:
    if not re.fullmatch(r"T-\d{4,}", task or ""):
        raise LearnError(f"task должен быть вида T-XXXX: {task!r}")
    if not task_type.strip():
        raise LearnError("type пуст")
    if not route.strip():
        raise LearnError("route пуст")
    if cost is not None and not finite_nonnegative(cost):
        raise LearnError("cost не может быть отрицательным")
    if minutes is not None and not finite_nonnegative(minutes):
        raise LearnError("minutes должен быть конечным неотрицательным числом")
    if any(not isinstance(v,str) or find_secrets(v, context=True) for v in (model,provider,note,task_type,route)):
        raise LearnError("некорректные или запрещённые метаданные обучения")
    if confirmed_model and not known_identifier(confirmed_model):
        raise LearnError("некорректное имя подтверждённой модели")
    if attempts is not None and (type(attempts) is not int or attempts < 1 or not finite_nonnegative(attempts)):
        raise LearnError("attempts должен быть положительным целым числом")
    if effort and effort not in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"):
        raise LearnError("неизвестная настройка effort")
    if confirmed_model and (not run_id or source != "delegate-run"):
        raise LearnError("подтверждённая модель требует отчёта фактического запуска")
    if weight and weight not in ("light", "heavy"):
        raise LearnError("неизвестная сложность задачи")
    if scope and not re.fullmatch(r"[0-9a-f]{64}", scope):
        raise LearnError("некорректный отпечаток постановки")
    entry = {
        "ts": (moment or datetime.now(timezone.utc)).isoformat(),
        "task": task,
        "type": task_type.strip().lower(),
        "route": route.strip().lower(),
        "model": model.strip(),
        "provider": provider.strip(),
        "cost": round(float(cost), 6) if cost is not None else None,
        "currency": currency.strip().upper(),
        "accepted": accepted,
        "attempts": max(1, int(attempts)) if attempts is not None else 1,
        "minutes": round(float(minutes), 1) if minutes is not None else None,
        "note": note.strip(),
        "source": source,
    }
    # These are optional metadata, not fabricated from a route or model request.
    if confirmed_model: entry["confirmed_model"] = confirmed_model
    if effort: entry["requested_effort"] = effort
    if weight: entry["weight"] = weight
    if scope: entry["scope"] = scope
    from budget import budget_lock
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with budget_lock(ledger):
        if run_id:
            entry["run_id"] = run_id
            existing = load_ledger(ledger)
            matches = [(i, item) for i, item in enumerate(existing) if item.get("run_id") == run_id]
            if any(item.get("task") != task for _, item in matches):
                raise LearnError("run_id уже записан для другой задачи")
            if matches:
                first_index, first = matches[0]
                previous = matches[-1][1]
                entry["ts"] = first.get("ts") or entry["ts"]
                if evidence_checked and previous.get("confirmed_model"):
                    if not all(entry.get(field) for field in ("confirmed_model", "requested_effort", "weight", "scope", "model", "provider")):
                        raise LearnError("текущий отчёт запуска не подтверждает прежнюю модель или параметры; итог не перезаписан")
                    for field in ("type", "route", "model", "provider"):
                        if entry.get(field) != previous.get(field):
                            raise LearnError(f"поле {field} противоречит фактической квитанции запуска")
                    if minutes is not None and previous.get("minutes") is not None and entry["minutes"] != previous["minutes"]:
                        raise LearnError("продолжительность противоречит фактической квитанции запуска")
                for field in ("confirmed_model", "requested_effort", "weight", "scope"):
                    if previous.get(field):
                        if entry.get(field) and entry[field] != previous[field]:
                            raise LearnError(f"поле {field} расходится с предыдущим отчётом запуска")
                        entry.setdefault(field, previous[field])
                if minutes is None and previous.get("minutes") is not None:
                    entry["minutes"] = previous["minutes"]
                if attempts is None:
                    entry["attempts"] = previous.get("attempts", 1)
                if accepted is None and type(previous.get("accepted")) is bool:
                    entry["accepted"] = previous["accepted"]
                if entry["cost"] is None and previous.get("cost") is not None:
                    entry["cost"], entry["currency"] = previous["cost"], previous.get("currency", "")
                existing = [entry if i == first_index else item for i, item in enumerate(existing)
                            if i == first_index or item.get("run_id") != run_id]
            else:
                existing.append(entry)
            save_ledger(existing, ledger)
        else:
            with ledger.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def wilson_lower(successes: int, total: int, z: float = 1.96) -> float:
    """Нижняя граница доверительного интервала Уилсона (0..1)."""
    if total <= 0:
        return 0.0
    p = successes / total
    denominator = 1 + z * z / total
    centre = p + z * z / (2 * total)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total)
    return max(0.0, (centre - margin) / denominator)


def aggregate(entries: list[dict]) -> list[dict]:
    buckets: dict[tuple[str, str], dict] = {}
    # Use one known verdict per task/route, but keep all real linked runs in its cost.
    groups = {}
    for index, item in enumerate(entries):
        if type(item.get("accepted")) is not bool and not item.get("run_id"):
            continue
        key = (item.get("task") or index, item.get("type"), item.get("route"))
        group = groups.setdefault(key, [])
        if item not in group:
            group.append(item)
    for group in groups.values():
        explicit = [item for item in group if item.get("source") != "spend-sync"]
        verdicts = [item for item in explicit if type(item.get("accepted")) is bool]
        if verdicts:
            entry = verdicts[-1]
            # A later real run without a verdict resets the outcome until re-reviewed.
            if any(item.get("run_id") and type(item.get("accepted")) is not bool
                   for item in explicit[explicit.index(entry) + 1:]):
                continue
            history = explicit
        else:
            synced = [item for item in group if item.get("source") == "spend-sync"
                      and type(item.get("accepted")) is bool]
            if not synced:
                continue
            entry = synced[-1]
            history = [entry]  # Snapshot may already include the explicit runs.
        key = (str(entry.get("type") or "unknown"), str(entry.get("route") or "unknown"))
        bucket = buckets.setdefault(key, {
            "type": key[0], "route": key[1], "n": 0, "accepted": 0,
            "attempts": 0, "known_attempts": 0, "unknown": 0, "cost": {}, "last": None,
            "first_pass": 0, "durations": [],
        })
        bucket["n"] += 1
        bucket["accepted"] += 1 if entry.get("accepted") else 0
        # Сессия из финансовой сводки не равна исполнению этапа или его попытке.
        counts = [attempt.get("attempts") for attempt in history]
        if all(type(n) is int and n >= 1 and finite_nonnegative(n) for n in counts):
            attempts = sum(counts)
            total = attempts+bucket["attempts"]
            if finite_nonnegative(total):
                bucket["attempts"] = total
                bucket["known_attempts"] += 1
                if entry["accepted"] and attempts == 1:
                    bucket["first_pass"] += 1
        if all(finite_nonnegative(a.get("minutes")) for a in history):
            duration = sum(a["minutes"] for a in history)
            if finite_nonnegative(duration): bucket["durations"].append(duration)
        for attempt in history:
            currency = str(attempt.get("currency") or "?").upper()
            if not finite_nonnegative(attempt.get("cost")) or not re.fullmatch(r"[A-Z]{3}",currency):
                bucket["unknown"] += 1
            else:
                total = bucket["cost"].get(currency, 0.0) + float(attempt["cost"])
                if finite_nonnegative(total): bucket["cost"][currency] = round(total, 6)
                else: bucket["unknown"] += 1
        stamp = str(entry.get("ts") or "")
        if stamp and (bucket["last"] is None or stamp > bucket["last"]):
            bucket["last"] = stamp

    result = []
    for bucket in buckets.values():
        n = bucket["n"]
        accepted = bucket["accepted"]
        total_cost = 0.0
        currency = ""
        if len(bucket["cost"]) == 1 and not bucket["unknown"]:
            currency = next(iter(bucket["cost"]))
            total_cost = bucket["cost"].get(currency, 0.0)
        cost_per_success = round(total_cost / accepted, 4) if accepted and currency else None
        result.append({
            "type": bucket["type"],
            "route": bucket["route"],
            "n": n,
            "accepted": accepted,
            "success_rate": round(accepted / n, 3) if n else 0.0,
            "wilson_lower": round(wilson_lower(accepted, n), 3),
            "avg_attempts": (round(bucket["attempts"] / bucket["known_attempts"], 2)
                             if bucket["known_attempts"] else None),
            "known_attempt_count_tasks": bucket["known_attempts"],
            "cost_per_success": cost_per_success,
            "cost_by_currency": bucket["cost"],
            "unknown_cost_count": bucket["unknown"],
            "first_pass_rate": (round(bucket["first_pass"] / bucket["known_attempts"], 3)
                                if bucket["known_attempts"] else None),
            "median_minutes": safe_median(bucket["durations"]),
            "timed_tasks": len(bucket["durations"]),
            "currency": currency,
            "last": bucket["last"],
        })
    result.sort(key=lambda item: (item["type"], -item["wilson_lower"], item["route"]))
    return result


def model_statistics(entries: list[dict], cards: dict[str, dict], *, min_samples: int = 4) -> dict:
    """Only current, accepted/failed, comparable, single confirmed model tasks.

    Effort is explicitly the requested setting of an observed run, not a claim
    about the provider's actual internal reasoning. No routing changes here.
    """
    if type(min_samples) is not int or min_samples < 4:
        raise LearnError("для сравнения моделей нужно минимум 4 исхода на вариант")
    by_task, by_run, excluded, buckets = {}, {}, {}, {}
    def skip(reason): excluded[reason] = excluded.get(reason, 0) + 1
    for row in entries:
        if not isinstance(row, dict) or not isinstance(row.get("task"), str):
            skip("invalid_record"); continue
        by_task.setdefault(row["task"], []).append(row)
        if isinstance(row.get("run_id"), str) and row["run_id"]:
            by_run.setdefault(row["run_id"], []).append(row)
    for task, group in by_task.items():
        card = cards.get(task) or {}
        status = card.get("status")
        if status not in ("COMPLETED", "FAILED"):
            skip("not_current_terminal"); continue
        raw = [r for r in group if r.get("source") != "spend-sync"]
        if not raw or any(r.get("source") != "delegate-run" or not isinstance(r.get("run_id"), str)
                          or not r["run_id"] or len(by_run[r["run_id"]]) != 1 for r in raw):
            skip("missing_or_ambiguous_run"); continue
        required = ("type", "route", "provider", "confirmed_model", "requested_effort", "weight", "scope")
        if any(not all(isinstance(r.get(k), str) and r[k].strip() for k in required) for r in raw):
            skip("unconfirmed_model_effort_or_scope"); continue
        dimensions = {tuple(r[k] for k in required) for r in raw}
        if (len(dimensions) != 1 or any(r.get("route") in ("mixed", "unknown")
                or not known_identifier(r["confirmed_model"]) or not known_identifier(r["provider"])
                or r["requested_effort"] not in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra") for r in raw)):
            skip("mixed_run"); continue
        kind, route, provider, model, effort, weight, scope = next(iter(dimensions))
        if (card.get("type") != kind or card.get("weight") != weight or weight not in ("light", "heavy")
                or not re.fullmatch(r"[0-9a-f]{64}", scope) or card.get("approved_scope") != scope):
            skip("scope_or_complexity_changed"); continue
        # A mixed spending snapshot marks work not represented by this single
        # model. A conflicting observed model cannot be silently attributed.
        if any(r.get("route") == "mixed" or (r.get("model") and r["model"] != model)
               for r in group if r.get("source") == "spend-sync"):
            skip("mixed_spend"); continue
        last = raw[-1]
        if type(last.get("accepted")) is not bool or last["accepted"] != (status == "COMPLETED"):
            skip("unaccepted_or_reopened"); continue
        normalized = []
        for r in raw:
            item = dict(r)
            # Unknown/invalid metrics remain unknown, never silently zero.
            for k in ("cost", "minutes"):
                v = item.get(k)
                if not finite_nonnegative(v):
                    item[k] = None
            if not isinstance(item.get("currency"), str): item["currency"] = ""
            if type(item.get("attempts")) is not int or item["attempts"] < 1 or not finite_nonnegative(item["attempts"]): item["attempts"] = None
            normalized.append(item)
        key = (kind, weight, provider, model, effort, route)
        buckets.setdefault(key, []).extend(normalized)
    rows = []
    for (kind, weight, provider, model, effort, route), group in buckets.items():
        metric = aggregate(group)
        if len(metric) != 1: continue
        rows.append({**metric[0], "weight": weight, "provider": provider, "confirmed_model": model,
                     "requested_effort": effort, "effort_basis": "requested-setting",
                     "enough_samples": metric[0]["n"] >= min_samples})
    rows.sort(key=lambda r: (r["type"], r["weight"], r["provider"], r["confirmed_model"], r["requested_effort"], r["route"]))
    comparable = {}
    for row in rows:
        if row["enough_samples"]:
            comparable.setdefault((row["type"], row["weight"]), set()).add((row["provider"],row["confirmed_model"],row["requested_effort"]))
    for row in rows:
        row["comparison_ready"] = row["enough_samples"] and len(comparable.get((row["type"],row["weight"]), set())) >= 2
    return {"rows": rows, "excluded_tasks": excluded, "min_samples": min_samples,
            "advisory_only": True, "scope": "confirmed model, requested effort, current terminal scope and task weight"}


def current_model_cards(tasks_dir: Path = TASKS) -> dict[str, dict]:
    from hub import scope_digest
    found, ambiguous, seen = {}, set(), set()
    for path in tasks_dir.glob("T-*.md"):
        try: meta, body = read_card(path)
        except (OSError, ValueError): continue
        key = meta.get("id")
        if key:
            if key in seen: ambiguous.add(key)
            seen.add(key)
            if str(meta.get("scope_version")) == "2" and meta.get("approved_scope") == scope_digest(meta, body):
                found[key] = meta
    return {key: meta for key, meta in found.items() if key not in ambiguous}


def current_outcome_cards(tasks_dir: Path = TASKS) -> tuple[dict[str, dict], dict[str, int]]:
    """Current terminal, scope-verified cards and canonical terminal history only.

    Read local cards in memory; emit no title, result, actor, history or task ID.
    The history date is local-wall time written by hub.now(), interpreted in
    the host timezone and then converted to Moscow calendar weeks.
    """
    from hub import scope_digest
    from budget import to_msk

    seen, ambiguous, cards, excluded = set(), set(), {}, {}
    def skip(reason):
        excluded[reason] = excluded.get(reason, 0) + 1
    for path in tasks_dir.glob("T-*.md"):
        try:
            meta, body = read_card(path)
        except (OSError, ValueError):
            skip("unreadable_card")
            continue
        task = meta.get("id")
        if not isinstance(task, str) or not re.fullmatch(r"T-\d{4,}", task):
            skip("invalid_card")
            continue
        if task in seen:
            ambiguous.add(task)
            continue
        seen.add(task)
        status = meta.get("status")
        if status not in ("COMPLETED", "FAILED"):
            continue
        if (str(meta.get("scope_version")) != "2" or
                meta.get("approved_scope") != scope_digest(meta, body)):
            skip("unverified_scope")
            continue
        sections = re.findall(r"^## История[ \t]*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
        events = []
        agreement = None
        if len(sections) == 1:
            for line in sections[0].splitlines():
                match = re.match(r"^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) — (завершена с ошибкой|завершена|постановка согласована)(?= — | \()", line)
                if not match:
                    continue
                stamp, action = match.groups()
                if action == "завершена" and " — критерии готовности сверены" not in line:
                    # Legacy/unproven closure is not a confirmed acceptance.
                    continue
                try:
                    time = to_msk(datetime.strptime(stamp, "%Y-%m-%d %H:%M").astimezone())
                except ValueError:
                    continue
                if action == "постановка согласована":
                    agreement = time
                    continue
                events.append((time, "FAILED" if action.endswith("ошибкой") else "COMPLETED"))
        if not events or events[-1][1] != status:
            skip("missing_terminal_history")
            continue
        cards[task] = {"status": status, "ended_at": events[-1][0], "agreed_at": agreement, "scope": meta["approved_scope"]}
    for task in ambiguous:
        cards.pop(task, None)
        skip("ambiguous_card")
    return cards, excluded


def weekly_scorecard(entries: list[dict], cards: dict[str, dict], *, moment: datetime | None = None,
                     excluded: dict[str, int] | None = None, ledger_available: bool = True) -> dict:
    """Read-only observed outcomes; no automatic model/route recommendations.

    A task counts only once, by its current canonical terminal event, not by
    the ingestion timestamp of learning.jsonl. Metrics apply only to accepted
    tasks with complete scope-bound delegate-run evidence. Ambiguity is unknown.
    """
    from budget import to_msk, week_bounds
    from datetime import timedelta
    now = to_msk(moment)
    start, end = week_bounds(now)
    accepted, failed = [], 0
    missing = dict(excluded or {})
    def skip(reason):
        missing[reason] = missing.get(reason, 0) + 1
    for task, card in cards.items():
        stamp = card.get("ended_at")
        if not isinstance(stamp, datetime) or stamp.tzinfo is None:
            skip("missing_terminal_history")
            continue
        if stamp > now:
            skip("future_terminal")
            continue
        if not start <= stamp < end:
            continue
        if card.get("status") == "COMPLETED":
            accepted.append(task)
        elif card.get("status") == "FAILED":
            failed += 1

    # Exact duplicate records for one run count once; conflicting replays or
    # reused run IDs never create known metrics for the affected tasks.
    grouped, runs, conflicts = {}, {}, set()
    for row in entries:
        if not isinstance(row, dict) or not isinstance(row.get("task"), str):
            continue
        if row.get("source") != "delegate-run":
            continue
        task, run = row["task"], row.get("run_id")
        if not isinstance(run, str) or not run:
            conflicts.add(task)
            continue
        prev = runs.get(run)
        if prev is not None:
            if prev != row:
                conflicts.update((prev["task"], task))
            continue
        runs[run] = row
        grouped.setdefault(task, []).append(row)

    metrics = {"minutes": [], "attempts": []}
    costs = {}
    cost_tasks = 0
    for task in accepted:
        group = grouped.get(task, [])
        scope = cards[task].get("scope")
        # Timestamp is run evidence time, not acceptance time. Only current
        # agreement's observations, at or before terminal minute, can qualify.
        agreement, terminal_time = cards[task].get("agreed_at"), cards[task]["ended_at"]
        def current_run(row):
            try:
                stamp = datetime.fromisoformat(row["ts"])
                return (stamp.tzinfo is not None and isinstance(agreement, datetime)
                        and agreement <= stamp < terminal_time + timedelta(minutes=1))
            except (KeyError, ValueError, TypeError):
                return False
        if (not ledger_available or task in conflicts or not group or
                not isinstance(scope, str) or not re.fullmatch(r"[0-9a-f]{64}", scope) or
                any(row.get("scope") != scope or not current_run(row) for row in group) or
                group[-1].get("accepted") is not True or
                any(type(row.get("accepted")) is not bool for row in group)):
            continue
        for key, values in metrics.items():
            raw = [row.get(key) for row in group]
            if all(finite_nonnegative(v) and (key != "attempts" or type(v) is int and v >= 1)
                   for v in raw):
                # Attempts are explicitly recorded counts, not session counts.
                total = sum(raw)
                if finite_nonnegative(total):
                    values.append(total)
        raw = [row.get("cost") for row in group]
        currencies = {row.get("currency") for row in group if isinstance(row.get("currency"), str)}
        if (len(currencies) == 1 and all(isinstance(row.get("currency"), str) and row.get("currency") in currencies for row in group)
                and all(finite_nonnegative(v) for v in raw)):
            currency = next(iter(currencies))
            total = sum(raw)
            # Model/route subscription zero is not actual money saving.
            if finite_nonnegative(total) and re.fullmatch(r"[A-Z]{3}", currency):
                costs.setdefault(currency, []).append(total)
                cost_tasks += 1

    n = len(accepted)
    terminal = n + failed
    return {
        "period": "calendar-week-msk",
        "week_start": start.date().isoformat(),
        "week_end_exclusive": end.date().isoformat(),
        "as_of": now.isoformat(),
        "accepted": n,
        "failed": failed,
        "terminal": terminal,
        "acceptance_rate": round(n / terminal, 4) if terminal else None,
        "coverage_basis": "current-confirmed-terminal-cards",
        "rate_basis": "eligible-confirmed-subset-only",
        "card_exclusions_scope": "registry-wide (not a weekly denominator)",
        "ledger_available": ledger_available,
        "excluded": dict(sorted(missing.items())),
        "accepted_metrics": {
            **{key: {"known_tasks": len(values), "unknown_tasks": n - len(values),
                     "median": safe_median(values) if values else None} for key, values in metrics.items()},
            "api_cost": {"known_tasks": cost_tasks, "unknown_tasks": n - cost_tasks,
                         "by_currency": {currency: {"known_tasks": len(values),
                                       "total": sum(values) if finite_nonnegative(sum(values)) else None}
                                         for currency, values in sorted(costs.items())}},
        },
        "automatic_action": False,
    }


def advise(task_type: str, entries: list[dict] | None = None, *,
           min_samples: int | None = None, config: dict | None = None,
           allowed_routes: set[str] | None = None) -> dict:
    cfg = config or load_config()
    # Historical outcomes do not authorize a route. Only a caller that has
    # already evaluated the actual task policy/availability may supply eligible routes.
    if allowed_routes is None:
        return {"type": (task_type or "").strip().lower(), "recommended": None,
                "confidence": "none", "reason": "No verified task route eligibility; use brief or stats",
                "alternatives": []}
    try:
        known_routes = set(route_tool.load_config()["routes"])
    except (OSError, ValueError, KeyError, TypeError, route_tool.RoutesError) as error:
        raise LearnError("Current route configuration unavailable") from error
    allowed_routes = set(allowed_routes) & known_routes
    minimum = int(min_samples if min_samples is not None else cfg.get("min_samples", 3))
    rows = [row for row in aggregate(entries if entries is not None else load_ledger())
            if row["type"] == (task_type or "").strip().lower() and row["n"] >= minimum
            and row["accepted"] and row["route"] not in ("unknown", "mixed")
            and row["route"] in allowed_routes]
    if not rows:
        return {
            "type": (task_type or "").strip().lower(),
            "recommended": None,
            "confidence": "none",
            "reason": f"нет подходящего маршрута с {minimum} наблюдениями и хотя бы одним успехом",
            "alternatives": [],
        }
    comparable = len({row["currency"] for row in rows}) == 1 and all(
        row["cost_per_success"] is not None for row in rows)
    rows.sort(key=lambda row: (-row["wilson_lower"],
                               row["cost_per_success"] if comparable else 0,
                               row["route"]))
    best = rows[0]
    if best["n"] >= 8 and best["wilson_lower"] >= 0.7:
        confidence = "high"
    elif best["n"] >= 4:
        confidence = "medium"
    else:
        confidence = "low"
    if len(rows) > 1:
        cost_text = (f"цена успеха {best['cost_per_success']} {best['currency']}"
                     if comparable
                     else "нет сопоставимой цены")
        reason = (f"{best['route']}: {best['accepted']}/{best['n']} успешных, "
                  f"нижняя оценка {best['wilson_lower']:.2f}, {cost_text}")
    else:
        reason = (f"{best['route']}: единственный маршрут с {best['n']} наблюдениями, "
                  f"успех {best['accepted']}/{best['n']}")
    return {
        "type": best["type"],
        "recommended": best["route"],
        "confidence": confidence,
        "reason": reason,
        "alternatives": rows[1:5],
    }


def _money_of(item: dict) -> tuple[float | None, str]:
    money = item.get("money") or {}
    if not isinstance(money, dict) or len(money) != 1:
        return None, ""
    currency = next(iter(money))
    value = money[currency]
    return (round(float(value),4), str(currency)) if finite_nonnegative(value) and re.fullmatch(r"[A-Z]{3}",str(currency).upper()) else (None, "")


def _model_of(item: dict) -> str:
    for api in item.get("by_api") or []:
        model = str(api.get("model") or "").strip()
        if model:
            return model
    for session in item.get("list") or []:
        model = str(session.get("model") or "").strip()
        if model:
            return model
    return ""


def sync(*, spend_path: Path = SPEND, tasks_dir: Path = TASKS, ledger: Path = LEDGER,
         config: dict | None = None) -> dict:
    """Добавляет в журнал завершённые задачи по данным storage/spend.json."""
    if not spend_path.is_file():
        raise LearnError(f"нет истории расходов: {spend_path}")
    try:
        report = json.loads(spend_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise LearnError(f"история расходов не читается: {error}") from error
    if not isinstance(report, dict) or not isinstance(report.get("tasks"), dict):
        raise LearnError("в spend.json нет объекта tasks")

    cfg = config or load_config()
    cards = {}
    if tasks_dir.is_dir():
        for path in tasks_dir.glob("T-*.md"):
            try:
                meta, body = read_card(path)
            except OSError:
                continue
            if meta.get("id"):
                cards[meta["id"]] = (meta, body)

    fresh = []
    skipped = 0
    skipped_no_type = 0
    for task_id, item in report["tasks"].items():
        # Spend is financial evidence; current cards determine acceptance.
        meta, body = cards.get(task_id, ({}, ""))
        status = str(meta.get("status") or "").strip().upper()
        if not isinstance(item, dict) or status not in ("COMPLETED", "FAILED"):
            skipped += 1
            continue
        task_type = (meta.get("type") or "").strip().lower()
        if not task_type:
            # Угаданный тип не сохраняем как факт: без явного поля type
            # запись пропускается, пока тип не подтверждён в карточке (I-0009).
            skipped_no_type += 1
            continue
        observed_models = {str(row.get("model") or "").strip() for row in
                           (item.get("list") or []) + (item.get("by_api") or [])
                           if isinstance(row, dict)}
        observed_models.discard("")
        mixed = len(observed_models) > 1
        model = "" if mixed else _model_of(item)
        route = "mixed" if mixed else route_for_model(model, cfg)
        cost, currency = _money_of(item)
        fresh.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "task": task_id,
            "type": task_type,
            "route": route,
            "model": model,
            "provider": str((item.get("by_api") or [{}])[0].get("api") or ""),
            "cost": cost,
            "currency": currency,
            "accepted": status == "COMPLETED",
            "attempts": None,
            "sessions_observed": item.get("sessions"),
            "minutes": None,
            "note": "синхронизировано из storage/spend.json; сессии не считаются попытками",
            "source": "spend-sync",
        })

    from budget import budget_lock
    with budget_lock(ledger):
        existing = load_ledger(ledger)
        # Refresh derived snapshots; retain manual and per-run evidence.
        # Missing spend/card rows or reopened tasks invalidate old snapshots.
        kept = [entry for entry in existing if entry.get("source") != "spend-sync"]
        previous = {entry.get("task"): entry for entry in existing if entry.get("source") == "spend-sync"}
        for entry in fresh:
            old = previous.get(entry["task"])
            if old and {k: v for k, v in old.items() if k != "ts"} == {k: v for k, v in entry.items() if k != "ts"}:
                entry["ts"] = old.get("ts") or entry["ts"]
        save_ledger(kept + fresh, ledger)
    return {
        "added": len(fresh),
        "kept_manual": len(kept),
        "skipped": skipped,
        "skipped_no_type": skipped_no_type,
        "ledger": str(ledger),
        "by_type": _count_by(fresh, "type"),
    }


def _count_by(entries: list[dict], key: str) -> dict:
    counts: dict[str, int] = {}
    for entry in entries:
        name = str(entry.get(key) or "unknown")
        counts[name] = counts.get(name, 0) + 1
    return counts


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Журнал исходов и советы по маршрутам")
    sub = parser.add_subparsers(dest="command", required=True)

    rec = sub.add_parser("record", help="записать исход вручную")
    rec.add_argument("--task", required=True)
    rec.add_argument("--type", dest="task_type", required=True)
    rec.add_argument("--route", required=True)
    rec.add_argument("--model", default="")
    rec.add_argument("--provider", default="")
    rec.add_argument("--cost", type=float, default=None)
    rec.add_argument("--currency", default="")
    rec.add_argument("--attempts", type=int, default=1)
    rec.add_argument("--minutes", type=float, default=None)
    rec.add_argument("--note", default="")
    status = rec.add_mutually_exclusive_group()
    status.add_argument("--accepted", dest="accepted", action="store_true", default=None)
    status.add_argument("--failed", dest="accepted", action="store_false")

    sync_cmd = sub.add_parser("sync", help="подтянуть завершённые задачи из spend.json")
    sync_cmd.add_argument("--spend", default=None)
    sync_cmd.add_argument("--tasks", default=None)
    sync_cmd.add_argument("--ledger", default=None)

    stats_cmd = sub.add_parser("stats", help="сводка по типам и маршрутам")
    stats_cmd.add_argument("--ledger", default=None)
    stats_cmd.add_argument("--json", action="store_true")

    model_stats_cmd = sub.add_parser("model-stats", help="сопоставимые исходы по подтверждённой модели и настройке effort; только наблюдение")
    model_stats_cmd.add_argument("--ledger", default=None)
    model_stats_cmd.add_argument("--tasks", default=None)
    model_stats_cmd.add_argument("--min-samples", type=int, default=4)
    weekly = sub.add_parser("weekly-scorecard", help="локальный итог текущей недели, без изменения правил")
    weekly.add_argument("--ledger", default=None)
    weekly.add_argument("--tasks", default=None)
    advice = sub.add_parser("advise", help="совет по маршруту для типа задачи")
    advice.add_argument("--type", dest="task_type", required=True)
    advice.add_argument("--ledger", default=None)
    advice.add_argument("--min-samples", type=int, default=None)
    advice.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    ledger = Path(args.ledger) if getattr(args, "ledger", None) else LEDGER

    try:
        if args.command == "record":
            entry = record(args.task, args.task_type, args.route, model=args.model,
                           provider=args.provider, cost=args.cost, currency=args.currency,
                           accepted=args.accepted, attempts=args.attempts,
                           minutes=args.minutes, note=args.note, ledger=ledger)
            print(json.dumps(entry, ensure_ascii=False))
            return 0

        if args.command == "sync":
            result = sync(spend_path=Path(args.spend) if args.spend else SPEND,
                          tasks_dir=Path(args.tasks) if args.tasks else TASKS,
                          ledger=ledger)
            print(json.dumps(result, ensure_ascii=False))
            return 0

        if args.command == "weekly-scorecard":
            tasks_dir = Path(args.tasks) if args.tasks else TASKS
            if not tasks_dir.is_dir():
                raise LearnError("реестр задач недоступен; итог недели неизвестен")
            cards, excluded = current_outcome_cards(tasks_dir)
            def unique_object(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("duplicate ledger key")
                    result[key] = value
                return result
            try:
                raw = [json.loads(line, object_pairs_hook=unique_object)
                       for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
                available = all(isinstance(row, dict) for row in raw)
            except (OSError, ValueError):
                raw, available = [], False
            result = weekly_scorecard(raw if available else [], cards, excluded=excluded, ledger_available=available)
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            return 0

        entries = load_ledger(ledger)
        if args.command == "model-stats":
            result = model_statistics(entries, current_model_cards(Path(args.tasks) if args.tasks else TASKS), min_samples=args.min_samples)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "stats":
            rows = aggregate(entries)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            elif not rows:
                print("Наблюдений пока нет. Запустите: python tools/learn.py sync")
            else:
                print(f"{'TYPE':<14}{'ROUTE':<10}{'N':>3}{'OK':>4}{'WILSON':>8}  {'COST/OK':<12}LAST")
                for row in rows:
                    cost = (f"{row['cost_per_success']:g} {row['currency']}"
                            if row["cost_per_success"] is not None else "—")
                    print(f"{row['type']:<14}{row['route']:<10}{row['n']:>3}{row['accepted']:>4}"
                          f"{row['wilson_lower']:>8.2f}  {cost:<12}{(row['last'] or '')[:10]}")
            return 0

        result = advise(args.task_type, entries, min_samples=args.min_samples)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif result["recommended"] is None:
            print(f"{result['type']}: {result['reason']}")
        else:
            print(f"{result['type']} → {result['recommended']} ({result['confidence']})")
            print(f"  {result['reason']}")
        return 0
    except (LearnError, OSError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 3


if __name__ == "__main__":
    sys.exit(main())
