#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ZCode (клиент Z.ai, подписка Start Plan): где CLI и сколько израсходовано.

Чем запускать. Отдельного `zcode` в PATH нет: приложение ставит ядро CLI в
`%ProgramFiles%\\ZCode\\resources\\glm\\zcode.cjs`, его запускает системный node.
`find_zcode()` проверяет PATH, затем это место; модуль ничего не запускает.

Лимиты. Сам хаб квоту не запрашивает: учётные данные ZCode лежат зашифрованными
(enc:v2), а запрос квоты api.z.ai без них отвечает 401 (проверено 12.12.2026).
Зато приложение ZCode опрашивает `billing/balance` и пишет ответ целиком в
`~/.zcode/v2/logs/<дата>.log`: `plan_balances()` берёт оттуда последний удачный
ответ — планы, выданные и израсходованные токены, срок (подарки выходных
«ZCODE WEEKEND BUILD» видны там же). Пока приложение закрыто, ответ стареет.

Кроме того, ZCode пишет каждый запрос модели в `~/.zcode/cli/db/db.sqlite`
(model_usage): токены, модель, ошибки вида «Usage limit reached for 5 hour.
Your limit will reset at ...» и «Insufficient Start Plan balance». `limits()`
читает базу только на чтение и считает расход за 5 часов, сутки и неделю.
Снимок помечен `mode=live`, если свежий ответ плана найден, иначе `mode=journal`.

Ограничение запуска. Подписочный провайдер `account:zai-start-plan` получает
заголовки авторизации от работающего приложения ZCode, поэтому одиночный
`zcode -p` отвечает «Select a model before sending a message»; вход
`zcode login zai` требует доступа к хранилищу учётных данных Windows.

Использование:
    py -3 -B tools/zcodecli.py            # путь к CLI и снимок расхода
    py -3 -B tools/zcodecli.py --json     # машинный вывод
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
CLI_RELATIVE = ("ZCode", "resources", "glm", "zcode.cjs")
DB_RELATIVE = (".zcode", "cli", "db", "db.sqlite")
LOG_RELATIVE = (".zcode", "v2", "logs")
STALE_MINUTES = 60
PLAN_STALE_MINUTES = 60
# Ответ billing/balance в логе приложения: JSON начинается с balanceCount или durationMs.
BALANCE_LINE = re.compile(r"billing/balance.*?(\{\"(?:balanceCount|durationMs)\")")
UTC = timezone.utc
# Плановый лимит 5 часов; окно ответа API идёт в +08:00.
RESET_PATTERN = re.compile(r"Usage limit reached.*?reset at\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
BALANCE_PATTERN = re.compile(r"Insufficient .*? balance", re.IGNORECASE)
WINDOWS = (("five_hour", 300), ("day", 1440), ("week", 10080))


def _program_files() -> Path | None:
    for name in ("ProgramFiles", "ProgramW6432"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return Path(value)
    return None


def bundled_cli() -> Path | None:
    """Ядро CLI внутри установленного приложения ZCode."""
    base = _program_files()
    if base is None:
        return None
    candidate = base.joinpath(*CLI_RELATIVE)
    return candidate if candidate.is_file() else None


def find_zcode() -> list[str] | None:
    """Команда запуска CLI либо None: [исполняемый файл, ...аргументы]."""
    for name in ("zcode", "zcode.cmd", "zcode.exe"):
        found = shutil.which(name)
        if found:
            return [found]
    bundle = bundled_cli()
    node = shutil.which("node")
    if bundle is not None and node:
        return [node, str(bundle)]
    return None


def db_path() -> Path:
    return Path.home().joinpath(*DB_RELATIVE)


def logs_path() -> Path:
    return Path.home().joinpath(*LOG_RELATIVE)


def plan_balances(logs: Path | None = None, now: datetime | None = None) -> dict | None:
    """Последний удачный ответ billing/balance из лога приложения ZCode."""
    moment = now or datetime.now(UTC)
    base = logs or logs_path()
    files = sorted(base.glob("*.log"))[-2:] if base.is_dir() else []
    found = None
    for path in files:
        try:
            handle = path.open("rb")
        except OSError:
            continue
        with handle:
            for raw in handle:
                if b"billing/balance" not in raw:
                    continue
                match = BALANCE_LINE.search(raw.decode("utf-8", "replace"))
                if match is None:
                    continue
                try:
                    answer, _ = json.JSONDecoder().raw_decode(
                        match.string[match.start(1):])
                except ValueError:
                    continue
                if answer.get("success") is False:
                    continue
                stamp = answer.get("server_time")
                if not isinstance(stamp, (int, float)):
                    data = (answer.get("payload") or {}).get("data") or {}
                    stamp = data.get("server_time")
                if isinstance(stamp, (int, float)):
                    found = (stamp, answer)
    if found is None:
        return None
    stamp, answer = found
    data = answer.get("payload") or answer
    data = data.get("data") or data
    spent = {item.get("entitlement_id"): item for item in answer.get("balances") or []}
    plans = []
    for plan in data.get("plans") or []:
        balances = []
        for item in data.get("balances") or []:
            if item.get("plan_id") != plan.get("plan_id"):
                continue
            used = spent.get(item.get("entitlement_id"), item)
            balances.append({
                "model": item.get("show_name"),
                "capabilities": item.get("capabilities") or [],
                "total_units": item.get("grant_units") or used.get("total_units"),
                "used_units": used.get("used_units"),
                "remaining_units": used.get("remaining_units"),
                "available_units": used.get("available_units"),
                "expires_at": item.get("expires_at") or item.get("period_end"),
            })
        plans.append({"name": plan.get("name"), "plan_id": plan.get("plan_id"),
                      "status": plan.get("status"), "ends_at": plan.get("ends_at"),
                      "balances": balances})
    as_of = datetime.fromtimestamp(stamp, timezone.utc)
    return {"as_of": as_of.isoformat(),
            "stale": (moment - as_of).total_seconds() > PLAN_STALE_MINUTES * 60,
            "stale_after_minutes": PLAN_STALE_MINUTES, "plans": plans}


def _active_rows(plan: dict | None, moment: datetime) -> list[dict]:
    """Неистёкшие планы и их остатки: что ещё можно потратить."""
    rows = []
    for item in (plan or {}).get("plans") or []:
        end = item.get("ends_at")
        if item.get("status") != "active" or not isinstance(end, (int, float)):
            continue
        if datetime.fromtimestamp(end, timezone.utc) <= moment:
            continue
        for balance in item.get("balances") or []:
            if isinstance(balance.get("remaining_units"), (int, float)):
                rows.append({"plan": item.get("name"), "ends_at": end, **balance})
    return rows


def _fmt_tokens(number: float) -> str:
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f} млн".replace(".", ",")
    if number >= 1_000:
        return f"{number / 1_000:.0f} тыс."
    return str(int(number))


def _local(seconds: float) -> str:
    return datetime.fromtimestamp(seconds).astimezone().strftime("%d.%m.%Y %H:%M")


def _parse_reset(text: str) -> datetime | None:
    match = RESET_PATTERN.search(text or "")
    if not match:
        return None
    try:
        local = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return local.replace(tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc)


def _window(rows: list[tuple], since_ms: int, name: str, minutes: int) -> dict:
    hit = [row for row in rows if row[0] >= since_ms]
    return {
        "window": name,
        "window_minutes": minutes,
        "requests": len(hit),
        "input_tokens": sum(row[1] for row in hit),
        "output_tokens": sum(row[2] for row in hit),
        "cache_read_input_tokens": sum(row[3] for row in hit),
        "total_tokens": sum(row[1] + row[2] for row in hit),
    }


def limits(path: Path | None = None, now: datetime | None = None,
           logs: Path | None = None) -> dict:
    """Снимок подписки ZCode: остаток плана из лога приложения и расход по журналу."""
    moment = now or datetime.now(timezone.utc)
    base = {"source": "zcode-plan", "mode": "journal",
            "detail": "журнал запросов ZCode; свежего ответа плана в логе приложения нет"}
    target = path or db_path()
    if not target.is_file():
        return {**base, "status": "unknown", "detail": "нет журнала ZCode (db.sqlite)",
                "stale": True}
    connection = None
    try:
        connection = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True, timeout=5)
        rows = connection.execute(
            "SELECT started_at, input_tokens, output_tokens, cache_read_input_tokens, "
            "model_id, status FROM model_usage WHERE started_at IS NOT NULL"
        ).fetchall()
        errors = connection.execute(
            "SELECT started_at, error_message FROM model_usage "
            "WHERE error_type IN ('rate_limited', 'invalid_request') "
            "AND error_message IS NOT NULL ORDER BY started_at DESC LIMIT 40"
        ).fetchall()
    except sqlite3.Error as error:
        return {**base, "status": "unknown", "detail": f"база ZCode не читается: {error}",
                "stale": True}
    finally:
        if connection is not None:
            connection.close()
    if not rows:
        return {**base, "status": "unknown", "detail": "в журнале ZCode нет запросов",
                "stale": True}

    done = [row for row in rows if row[5] == "completed"]
    last_ms = max(row[0] for row in rows)
    as_of = datetime.fromtimestamp(last_ms / 1000, timezone.utc)
    age = (moment - as_of).total_seconds() / 60
    now_ms = int(moment.timestamp() * 1000)
    windows = [_window(done, now_ms - minutes * 60_000, name, minutes)
               for name, minutes in WINDOWS]

    week = windows[-1]
    by_model: dict[str, dict] = {}
    for row in done:
        if row[0] < now_ms - WINDOWS[-1][1] * 60_000:
            continue
        entry = by_model.setdefault(str(row[4]), {"requests": 0, "total_tokens": 0})
        entry["requests"] += 1
        entry["total_tokens"] += row[1] + row[2]

    quota_error = None
    balance_error = None
    for started_ms, message in errors:
        resets = _parse_reset(message)
        if quota_error is None and resets is not None:
            quota_error = (started_ms, message, resets)
        if balance_error is None and BALANCE_PATTERN.search(message):
            balance_error = (started_ms, message)
        if quota_error is not None and balance_error is not None:
            break

    blocked = bool(quota_error and quota_error[2] > moment)
    blocked_reason = ""
    if blocked:
        blocked_reason = "лимит 5-часового окна исчерпан"
    elif balance_error and moment.timestamp() * 1000 - balance_error[0] < STALE_MINUTES * 60_000:
        blocked = True
        blocked_reason = "баланс Start Plan исчерпан (последний отказ свежий)"

    def _iso(ms: int) -> str:
        return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()

    plan = plan_balances(logs, moment)
    active = _active_rows(plan, moment)
    if active and all(row["remaining_units"] <= 0 for row in active):
        blocked = True
        blocked_reason = "баланс Start Plan исчерпан (по ответу плана)"

    return {
        **base,
        "mode": "live" if active else "journal",
        "detail": ("остаток из ответа billing/balance в логе приложения ZCode"
                   if active else base["detail"]),
        "plan": plan,
        "plan_active": active,
        "plan_stale": bool(plan and plan.get("stale")),
        "status": "ok",
        "as_of": as_of.isoformat(),
        "age_minutes": round(max(age, 0.0), 1),
        "stale": age > STALE_MINUTES or bool(plan and plan.get("stale")),
        "stale_after_minutes": STALE_MINUTES,
        "windows": windows,
        "by_model": dict(sorted(by_model.items())),
        "blocked": blocked,
        "blocked_reason": blocked_reason,
        "resets_at": (quota_error[2].isoformat() if blocked and quota_error else None),
        "last_quota_error": ({"at": _iso(quota_error[0]), "message": quota_error[1][:200]}
                             if quota_error else None),
        "last_balance_error": ({"at": _iso(balance_error[0]), "message": balance_error[1][:200]}
                               if balance_error else None),
        "requests_total": len(rows),
    }


def _fmt(number: int) -> str:
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f} млн"
    if number >= 1_000:
        return f"{number / 1_000:.0f} тыс."
    return str(number)


NAMES = {"five_hour": "5 ч", "day": "сутки", "week": "неделя"}


def render(snapshot: dict) -> str:
    command = find_zcode()
    lines = ["ZCode CLI: " + (" ".join(command) if command else "не найден")]
    if snapshot.get("status") != "ok":
        lines.append(f"ZCode подписка: {snapshot.get('detail', 'нет данных')}")
        return "\n".join(lines)
    origin = "журнал запросов" if snapshot.get("mode") == "journal" else "живой источник"
    lines.append(f"ZCode подписка: {origin}, последний запрос {snapshot.get('as_of')}"
                 + (" (устарело)" if snapshot.get("stale") else ""))
    for row in snapshot.get("plan_active") or []:
        total, used = row["total_units"], row["used_units"]
        share = f"{used / total * 100:.0f}%" if total else "—"
        lines.append(f"ZCode план {row['plan']} · {row['model']}: остаток "
                     f"{_fmt_tokens(row['remaining_units'])} из {_fmt_tokens(total)} ток. "
                     f"(израсходовано {share}), до {_local(row['ends_at'])}")
    for window in snapshot.get("windows") or []:
        lines.append(f"ZCode {NAMES.get(window['window'], window['window'])}: "
                     f"{window['requests']} зап., {_fmt(window['total_tokens'])} ток., "
                     f"в т.ч. кэш {_fmt(window['cache_read_input_tokens'])}")
    if snapshot.get("blocked"):
        reset = snapshot.get("resets_at")
        lines.append("ZCode: " + snapshot.get("blocked_reason", "лимит исчерпан")
                     + (f", сброс {reset}" if reset else ""))
    return "\n".join(lines)


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 — печать не должна падать
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = argparse.ArgumentParser(description="ZCode: CLI и расход подписки")
    parser.add_argument("--json", action="store_true", help="машинный вывод")
    args = parser.parse_args(argv)
    snapshot = limits()
    if args.json:
        print(json.dumps({"cli": find_zcode(), **snapshot}, ensure_ascii=False, indent=2))
    else:
        print(render(snapshot))
    return 0


if __name__ == "__main__":
    sys.exit(main())
