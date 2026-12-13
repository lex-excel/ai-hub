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
    py -3 -B tools/budget.py reserve --amount 40 --task T-0095 --note "проверка"
    py -3 -B tools/budget.py settle --id <id> --actual 37.5
"""

from __future__ import annotations

import argparse
import json
import math
import os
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
DEFAULT_CAP = 1000.0

# Московское время без перехода на летнее (с 2014 года постоянно UTC+3).
# Отдельная константа, а не системная зона: счёт недели не должен зависеть
# от часового пояса компьютера.
MSK = timezone(timedelta(hours=3), "MSK")


class BudgetError(RuntimeError):
    """Учёт бюджета недоступен или испорчен."""


def load_cap(path: Path = CONFIG) -> float:
    """Читает weekly_cap из config/budget.yaml (минимальный разбор)."""
    if not path.is_file():
        return DEFAULT_CAP
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("weekly_cap:"):
            try:
                return float(line.split(":", 1)[1].strip())
            except ValueError:
                raise BudgetError(f"weekly_cap не число: {line!r}")
    return DEFAULT_CAP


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


def load_state(path: Path = STATE, moment: datetime | None = None) -> dict:
    week = week_key(moment)
    if not path.is_file():
        return {"week": week, "entries": []}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise BudgetError(f"журнал бюджета не читается: {type(error).__name__}") from error
    if not isinstance(state, dict) or not isinstance(state.get("entries"), list):
        raise BudgetError("журнал бюджета испорчен")
    if state.get("week") != week:
        # Новая неделя: прошлые записи уходят в архив и не учитываются.
        history = (state.get("archive") or []) + state["entries"]
        closed = [entry for entry in history if entry.get("status") != "reserved"]
        unresolved = [entry for entry in history if entry.get("status") == "reserved"]
        state["archive"] = closed[-500:] + unresolved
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
    spent = reserved = Decimal(0)
    for entry in state["entries"]:
        status = entry.get("status")
        amount = entry.get("amount") or 0
        if status == "spent":
            actual = entry.get("actual")
            if isinstance(actual, (int, float)) and not isinstance(actual, bool):
                amount = actual
            spent += Decimal(str(amount))
        elif status == "reserved":
            reserved += Decimal(str(amount))
    return spent, reserved


def aggregate_amounts(state: dict, observed: dict, moment=None) -> dict:
    """Единственная формула допуска и доступного остатка для панели."""
    amount = observed.get("spent_rub")
    start, _ = week_bounds(moment)
    if (not observed.get("spend_fresh") or observed.get("unknown_prices")
            or observed.get("week_start") != start.date().isoformat()
            or type(amount) not in (int, float) or not math.isfinite(amount) or amount < 0):
        raise BudgetError("нужен свежий полный снимок расходов за текущую неделю МСК")
    separate, _ = _amounts({"entries": [entry for entry in state["entries"]
                                       if entry.get("included_in_spend") is not True]})
    _, pending = _amounts(state)
    _, carry = _amounts({"entries": state.get("archive") or []})
    values = {"observed": Decimal(str(amount)), "separate": separate, "reserved": pending + carry}
    if any(not value.is_finite() or value < 0 for value in values.values()):
        raise BudgetError("журнал бюджета содержит некорректные суммы")
    return values


def check(amount: float, *, path: Path = STATE, cap: float | None = None,
          moment: datetime | None = None, aggregate: bool = False,
          report: dict | None = None) -> dict:
    limit = cap
    try:
        limit = cap if cap is not None else load_cap()
        if not math.isfinite(amount) or amount < 0 or not math.isfinite(limit) or limit < 0:
            raise BudgetError("сумма и лимит должны быть конечными неотрицательными числами")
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
            sources = aggregate_amounts(state, (report.get("control") or {}).get("budget") or {}, now)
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
            save_state(state, path)
            return {"allow": True, "reason": "средства зарезервированы", "entry": entry,
                    "used": totals(state)["used"]}
    except BudgetError as error:
        return {"allow": False, "reason": str(error)}


def settle(entry_id: str, actual: float, *, path: Path = STATE,
           moment: datetime | None = None, included_in_spend: bool = False) -> dict:
    if not math.isfinite(actual) or actual < 0:
        return {"allow": False, "reason": "расход должен быть конечным неотрицательным числом"}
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
                entry["settled_at"] = datetime.now(timezone.utc).isoformat()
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
                            help="расход уже подтверждён строкой недельной сводки spend.py")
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
