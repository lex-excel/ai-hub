"""Бюджет контура: недельный потолок, резерв и расход (Фаза 2).

Неделя календарная и московская: с понедельника 00:00 до воскресенья 23:59
МСК. Так счёт совпадает с тем, как владелец смотрит на неделю для контроля,
и не зависит от часового пояса сервера.

Единица — деньги за API (RUB). Лимит подписки Codex учитывается отдельно
(окно в config/routes.yaml, пауза вместо денег; его сброс задаёт OpenAI).

Состояние — storage/budget.json, журнал в Git не попадает. Учёт fail-closed:
если состояние не читается или испорчено, расход запрещён.

Использование:
    py -3 -B tools/budget.py status
    py -3 -B tools/budget.py check --amount 40
    py -3 -B tools/budget.py reserve --amount 40 --task T-9000 --note "проверка"
    py -3 -B tools/budget.py settle --id <id> --actual 37.5
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
STATE = HUB / "storage" / "budget.json"
CONFIG = HUB / "config" / "budget.yaml"

# Московское время без перехода на летнее (с 2014 года постоянно UTC+3).
# Отдельная константа, а не системная зона: счёт недели не должен зависеть
# от часового пояса компьютера.
MSK = timezone(timedelta(hours=3), "MSK")


class BudgetError(RuntimeError):
    """Учёт бюджета недоступен или испорчен."""


def load_cap(path: Path = CONFIG) -> float:
    """Read an explicit finite nonnegative cap; missing/ambiguous is not authority."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as error:
        raise BudgetError("weekly_cap configuration unavailable") from error
    values = []
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if line.startswith("weekly_cap:"):
            values.append(line.split(":", 1)[1].strip())
    if len(values) != 1:
        raise BudgetError("weekly_cap must be explicitly set exactly once")
    try:
        value = float(values[0])
    except ValueError as error:
        raise BudgetError("weekly_cap must be a finite nonnegative number") from error
    if not math.isfinite(value) or value < 0:
        raise BudgetError("weekly_cap must be a finite nonnegative number")
    return value


def to_msk(moment: datetime | None = None) -> datetime:
    """Момент в московском времени; наивное время считается уже московским."""
    moment = moment or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=MSK)
    return moment.astimezone(MSK)


def week_key(moment: datetime | None = None) -> str:
    """Ключ календарной недели Пн–Вс по МСК, например `2026-W50`."""
    iso = to_msk(moment).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def week_bounds(moment: datetime | None = None) -> tuple[datetime, datetime]:
    """Понедельник 00:00 и следующий понедельник 00:00 недели, в которую попал момент."""
    start = to_msk(moment).replace(hour=0, minute=0, second=0, microsecond=0)
    start -= timedelta(days=start.weekday())
    return start, start + timedelta(days=7)


def _number(value) -> Decimal:
    """Reject booleans, coercions, nonfinite and negative values."""
    if type(value) not in (int, float):
        raise BudgetError("Invalid budget ledger amount")
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0 or not math.isfinite(float(amount)):
        raise BudgetError("Invalid budget ledger amount")
    return amount


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BudgetError("Duplicate budget JSON key")
        result[key] = value
    return result


def _validate_rows(entries, archive=()):
    if not isinstance(entries, list) or not isinstance(archive, (list, tuple)):
        raise BudgetError("Invalid budget ledger row collection")
    ids = set()
    exposure = Decimal(0)
    for row in [*entries, *archive]:
        if not isinstance(row, dict):
            raise BudgetError("Invalid budget ledger row")
        ident, task = row.get("id"), row.get("task")
        status = row.get("status")
        if (not isinstance(ident, str) or not ident.strip() or ident in ids
                or not isinstance(task, str) or not task.strip()
                or status not in ("spent", "reserved")
                or type(row.get("included_in_spend", False)) is not bool):
            raise BudgetError("Invalid or duplicate budget ledger row")
        ids.add(ident)
        amount = _number(row.get("amount"))
        if status == "spent":
            actual = _number(row.get("actual"))
            if row.get("included_in_spend") is True and actual != 0:
                raise BudgetError("Unverified budget settlement overlap; reconciliation required")
            exposure += actual
        elif row.get("actual") is not None or row.get("included_in_spend") is True:
            raise BudgetError("Ambiguous open budget reservation")
        else:
            exposure += amount
    if not exposure.is_finite() or not math.isfinite(float(exposure)):
        raise BudgetError("Invalid budget ledger sum")


def _validate_state(state):
    if not isinstance(state, dict) or not isinstance(state.get("archive", []), list):
        raise BudgetError("Invalid budget ledger")
    _validate_rows(state.get("entries"), state.get("archive", []))


def _archive_liability(row: dict, moment=None) -> Decimal:
    """Count a positive settlement in the week when it was recorded.

    An archived reservation can settle after the week changes. Its charge
    timing is not established by the ledger; keep the amount in the new
    week's separate exposure until the next rollover. Unknown timing cannot
    silently release capacity or disappear during archive pruning.
    """
    if row["status"] != "spent" or _number(row["actual"]) == 0:
        return Decimal(0)
    raw = row.get("settled_at")
    try:
        if not isinstance(raw, str):
            raise ValueError("missing timestamp")
        settled = datetime.fromisoformat(raw)
        if settled.tzinfo is None or settled.utcoffset() is None:
            raise ValueError("missing timezone")
    except (TypeError, ValueError, OverflowError) as error:
        raise BudgetError("Unknown archived settlement timing; reconciliation required") from error
    now = to_msk(moment)
    if settled > now:
        raise BudgetError("Future archived settlement timing; reconciliation required")
    return _number(row["actual"]) if week_key(settled) == week_key(now) else Decimal(0)


def load_state(path: Path = STATE, moment: datetime | None = None) -> dict:
    week = week_key(moment)
    try:
        state = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except FileNotFoundError:
        return {"week": week, "entries": []}
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BudgetError(f"журнал бюджета не читается: {type(error).__name__}") from error
    _validate_state(state)
    stored_week = state.get("week")
    if not isinstance(stored_week, str) or not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", stored_week):
        raise BudgetError("Invalid budget ledger week")
    try:
        stored_monday = datetime.fromisocalendar(int(stored_week[:4]), int(stored_week[-2:]), 1)
        current_monday = datetime.fromisocalendar(int(week[:4]), int(week[-2:]), 1)
    except ValueError as error:
        raise BudgetError("Invalid budget ledger week") from error
    if stored_monday > current_monday:
        raise BudgetError("Future budget ledger week")
    if stored_week != week:
        # Validate the entire history BEFORE rollover/pruning.
        history = state.get("archive", []) + state["entries"]
        closed = [entry for entry in history if entry["status"] != "reserved"]
        unresolved = [entry for entry in history if entry["status"] == "reserved"]
        # Check prior entries and archive before truncation. Never prune a
        # positive current-week settlement while its timing remains relevant.
        protected = {entry["id"] for entry in closed if _archive_liability(entry, moment) > 0}
        recent = {entry["id"] for entry in closed[-500:]}
        state["archive"] = [entry for entry in closed if entry["id"] in recent | protected] + unresolved
        state["entries"] = []
        state["week"] = week
    return state


def save_state(state: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent, suffix=".tmp", delete=False
    ) as pending:
        temp_path = Path(pending.name)
        try:
            pending.write(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
            pending.close()
            temp_path.replace(path)
        finally:
            pending.close()
            temp_path.unlink(missing_ok=True)


@contextmanager
def budget_lock(path: Path = STATE, timeout: float = 5.0):
    """Сериализует read-modify-write бюджета между процессами."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            def acquire():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def release():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release():
                fcntl.flock(handle, fcntl.LOCK_UN)

        deadline = time.monotonic() + timeout
        while True:
            try:
                acquire()
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise BudgetError("журнал бюджета занят другим процессом")
                time.sleep(0.02)
        try:
            yield
        finally:
            release()


def totals(state: dict) -> dict:
    spent, reserved = _amounts(state)
    return {"spent": float(round(spent, 2)), "reserved": float(round(reserved, 2)),
            "used": float(round(spent + reserved, 2))}


def _amounts(state: dict) -> tuple[Decimal, Decimal]:
    _validate_state(state)
    spent = reserved = Decimal(0)
    for entry in state["entries"]:
        if entry["status"] == "spent":
            spent += _number(entry["actual"])
        else:
            reserved += _number(entry["amount"])
    if not all(value.is_finite() and math.isfinite(float(value)) for value in (spent, reserved, spent + reserved)):
        raise BudgetError("Invalid budget ledger sum")
    return spent, reserved


def aggregate_amounts(state: dict, observed: dict, moment=None) -> dict:
    """Conservative aggregate: no exclusion without exact observed receipt."""
    _validate_state(state)
    if not isinstance(observed, dict):
        raise BudgetError("Invalid observed budget report")
    amount = observed.get("spent_rub")
    start, _ = week_bounds(moment)
    if (observed.get("spend_fresh") is not True or observed.get("unknown_prices") is not False
            or observed.get("week_start") != start.date().isoformat()):
        raise BudgetError("Fresh exact-period observed spend required")
    observed_amount = _number(amount)
    # economy/spend expose only aggregate daily costs, not an authoritative
    # reservation receipt. _validate_state rejects nonzero claimed overlap
    # before any archive pruning. No ledger payment is subtracted on a flag.
    separate, pending = _amounts(state)
    archive = state.get("archive", [])
    _, carry = _amounts({"entries": archive})
    late_settlements = sum((_archive_liability(row, moment) for row in archive), Decimal(0))
    values = {"observed": observed_amount, "separate": separate + late_settlements,
              "reserved": pending + carry}
    if any(not value.is_finite() or value < 0 or not math.isfinite(float(value))
           for value in (*values.values(), sum(values.values()))):
        raise BudgetError("Invalid budget ledger sum")
    return values


def check(amount: float, *, path: Path = STATE, cap: float | None = None,
          moment: datetime | None = None, aggregate: bool = False,
          report: dict | None = None) -> dict:
    limit = cap
    try:
        limit = cap if cap is not None else load_cap()
        _number(amount)
        _number(limit)
        now = to_msk(moment)
        state = load_state(path, now)
        spent, reserved = _amounts(state)
        if aggregate:
            import economy

            if report is None:
                try:
                    report = economy.snapshot(now=now)
                except (economy.EconomyError, OSError) as error:
                    raise BudgetError("снимок расходов недоступен") from error
            if not isinstance(report, dict) or not isinstance(report.get("control"), dict):
                raise BudgetError("Invalid observed budget report")
            sources = aggregate_amounts(state, report["control"].get("budget"), now)
            spent = sources["observed"] + sources["separate"]
            reserved = sources["reserved"]
        used = float(spent + reserved)
        allow = spent + reserved + Decimal(str(amount)) <= Decimal(str(limit))
    except (ArithmeticError, BudgetError, OSError, TypeError, ValueError) as error:
        return {"allow": False, "reason": str(error), "cap": limit, "used": None, "amount": amount}
    return {
        "allow": allow,
        "reason": (f"в бюджете {used} из {limit} {state['week']}, запрос {amount}"
                   if allow else f"бюджет исчерпан: {used} + {amount} > {limit}"),
        "cap": limit,
        "used": used,
        "amount": amount,
        "left": float(Decimal(str(limit)) - spent - reserved),
        "week": state["week"],
    }


def reserve(amount: float, task: str, note: str = "", *, path: Path = STATE,
            cap: float | None = None, moment: datetime | None = None,
            part_id: str = "", run_id: str = "", aggregate: bool = False) -> dict:
    if not isinstance(task, str) or not task.strip():
        return {"allow": False, "reason": "Invalid budget reservation task"}
    try:
        with budget_lock(path):
            now = to_msk(moment)
            verdict = check(amount, path=path, cap=None if aggregate else cap,
                            moment=now, aggregate=aggregate)
            if not verdict["allow"]:
                return verdict
            state = load_state(path, now)
            entry = {
                "id": uuid.uuid4().hex[:12],
                "task": task,
                "amount": float(amount),
                "status": "reserved",
                "note": note,
                "at": datetime.now(timezone.utc).isoformat(),
            }
            if part_id:
                entry["part_id"] = part_id
            if run_id:
                entry["run_id"] = run_id
            state["entries"].append(entry)
            _validate_state(state)
            save_state(state, path)
            return {"allow": True, "reason": "средства зарезервированы", "entry": entry,
                    "used": totals(state)["used"]}
    except BudgetError as error:
        return {"allow": False, "reason": str(error)}


def settle(entry_id: str, actual: float, *, path: Path = STATE,
           moment: datetime | None = None, included_in_spend: bool = False) -> dict:
    try:
        _number(actual)
    except (BudgetError, ArithmeticError, ValueError):
        return {"allow": False, "reason": "расход должен быть конечным неотрицательным числом"}
    if type(included_in_spend) is not bool or (included_in_spend and actual != 0):
        return {"allow": False, "reason": "Unverified budget settlement overlap; reconciliation required"}
    try:
        with budget_lock(path):
            state = load_state(path, moment)
            for entry in state["entries"] + (state.get("archive") or []):
                if entry.get("id") != entry_id:
                    continue
                if entry.get("status") != "reserved":
                    return {"allow": False, "reason": f"запись {entry_id} уже закрыта"}
                entry["status"] = "spent"
                entry["actual"] = float(actual)
                if included_in_spend:
                    entry["included_in_spend"] = True
                entry["settled_at"] = to_msk(moment).isoformat()
                _validate_state(state)
                save_state(state, path)
                return {"allow": True, "reason": "расход зафиксирован", "entry": entry,
                        "used": totals(state)["used"]}
            return {"allow": False, "reason": f"запись {entry_id} не найдена"}
    except BudgetError as error:
        return {"allow": False, "reason": str(error)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Бюджет контура")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status")
    check_cmd = sub.add_parser("check")
    check_cmd.add_argument("--amount", type=float, required=True)
    reserve_cmd = sub.add_parser("reserve")
    reserve_cmd.add_argument("--amount", type=float, required=True)
    reserve_cmd.add_argument("--task", required=True)
    reserve_cmd.add_argument("--note", default="")
    settle_cmd = sub.add_parser("settle")
    settle_cmd.add_argument("--id", required=True)
    settle_cmd.add_argument("--actual", type=float, required=True)
    settle_cmd.add_argument("--included-in-spend", action="store_true",
                            help="Legacy flag; nonzero overlap denied without exact observed receipt")
    for command in (check_cmd, reserve_cmd, settle_cmd):
        command.add_argument("--state", default=None)

    args = parser.parse_args(argv)
    path = Path(args.state) if getattr(args, "state", None) else STATE

    try:
        if args.command == "status":
            state = load_state(path)
            print(json.dumps({"week": state["week"], "cap": load_cap(),
                              "totals": totals(state)}, ensure_ascii=False))
            return 0
        if args.command == "check":
            verdict = check(args.amount, path=path, aggregate=True)
        elif args.command == "reserve":
            verdict = reserve(args.amount, args.task, args.note, path=path, aggregate=True)
        else:
            verdict = settle(args.id, args.actual, path=path, included_in_spend=args.included_in_spend)
    except BudgetError as error:
        print(json.dumps({"allow": False, "reason": str(error)}, ensure_ascii=False))
        return 3

    print(json.dumps(verdict, ensure_ascii=False))
    return 0 if verdict.get("allow") else 3


if __name__ == "__main__":
    sys.exit(main())
