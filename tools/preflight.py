"""Единая точка решения Фазы 2: allow/deny до внешнего вызова.

Соединяет три правила в одно решение:
  1) политика по столбцам (security/column-policy.yaml) — секреты наружу нельзя;
  2) маршрут по типу задачи (config/routes.yaml + tools/gate.py) — уровень,
     утверждённый поставщик, пауза Codex при исчерпанном окне;
  3) бюджет недели (config/budget.yaml + storage/budget.json) — потолок денег.

Нет одного из правил, учёт недоступен, уровень неизвестен — отказ (fail-closed).
Инструмент ничего не отправляет и не тратит: только решает.

Использование:
    py -3 -B tools/preflight.py --task T-XXXX --type code-change --level L1
    py -3 -B tools/preflight.py --task T-XXXX --type summary --level L1 --money 12

По умолчанию только планирование; --launch проверяет актуальные данные.
Код возврата: 0 — проверка пройдена, 3 — отказ. Ни один режим не разрешает расход сам по себе.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

import budget as budget_tool  # noqa: E402
import columnpolicy  # noqa: E402
import route as route_tool  # noqa: E402


def decide(*, task: str, task_type: str, level: str,
           sql: str | None = None, database: str | None = None,
           money: float | None = None, codex_used: int | None = None,
           codex_quota: dict | None = None, weight: str | None = None,
           routes_config: dict | None = None,
           policy: dict | None = None,
           budget_state: Path | None = None,
           budget_cap: float | None = None,
           launch: bool = False, budget_report: dict | None = None) -> dict:
    reasons: list[str] = []
    result = {
        "task": task,
        "type": (task_type or "").strip().lower(),
        "level": (level or "").strip().upper(),
        "allow": False,
        "mode": "launch" if launch else "planning",
        "reasons": reasons,
        "route": None,
        "data_policy": None,
        "budget": None,
    }

    # 1. Столбцы: проверяем, если запрос вообще есть или задача про данные.
    if sql is not None:
        verdict = columnpolicy.check(sql, database=database, policy=policy)
        result["data_policy"] = {"allowed": verdict["allowed"], "reasons": verdict["reasons"],
                                 "table": verdict["table"]}
        if not verdict["allowed"]:
            reasons.append("столбцы: " + "; ".join(verdict["reasons"]))
    elif result["type"] == "data-query":
        reasons.append("столбцы: для задачи о данных нужен SQL — проверять нечего")

    # 2. Маршрут: уровень, поставщик, ресурс Codex.
    route_decision = route_tool.decide(task_type, level, codex_used=codex_used,
                                       codex_quota=codex_quota, weight=weight,
                                       config=routes_config, launch=launch)
    result["route"] = route_decision
    if not route_decision["allow"]:
        reasons.append("маршрут: " + route_decision["reason"])

    # 3. Бюджет: только если вызов платный.
    if launch and route_decision.get("billing") == "api" and (
            type(money) not in (int, float) or not math.isfinite(money) or money <= 0):
        reasons.append("бюджет: для платного запуска нужна положительная оценка")
    if money is not None:
        check = budget_tool.check(money,
                                  path=budget_state or budget_tool.STATE,
                                  cap=budget_cap, aggregate=launch, report=budget_report)
        result["budget"] = check
        if not check["allow"]:
            reasons.append("бюджет: " + check["reason"])

    result["allow"] = not reasons
    if result["allow"]:
        reasons.append("все правила пройдены: столбцы, маршрут, бюджет")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preflight-гейт контура")
    parser.add_argument("--task", required=True)
    parser.add_argument("--type", dest="task_type", required=True)
    parser.add_argument("--level", default="UNKNOWN")
    parser.add_argument("--sql", default=None)
    parser.add_argument("--database", default=None)
    parser.add_argument("--money", type=float, default=None)
    parser.add_argument("--codex-used", type=int, default=None)
    parser.add_argument("--weight", choices=("light", "heavy"), default=None,
                        help="вес задачи для порога окна Codex (P-0026)")
    parser.add_argument("--launch", action="store_true", help="strict launch admission (not a reservation or authorization)")
    parser.add_argument("--balances", default=None, help="storage/balances.json для окна Codex")
    parser.add_argument("--budget-state", default=None)
    parser.add_argument("--policy", default=None, help="путь к column-policy.yaml")
    args = parser.parse_args(argv)

    try:
        policy = columnpolicy.load_policy(Path(args.policy)) if args.policy else None
        codex_used = args.codex_used
        codex_quota = None
        if args.launch or (codex_used is None and args.balances):
            codex_quota = route_tool.codex_status(Path(args.balances) if args.balances else HUB / "storage" / "balances.json")
            codex_used = codex_quota["used_percent"]
        verdict = decide(
            task=args.task, task_type=args.task_type, level=args.level,
            sql=args.sql, database=args.database, money=args.money,
            codex_used=codex_used, codex_quota=codex_quota, weight=args.weight, policy=policy,
            budget_state=Path(args.budget_state) if args.budget_state else None, launch=args.launch,
        )
    except columnpolicy.PolicyError as error:
        verdict = {"allow": False, "reasons": [f"политика столбцов: {error}"], "task": args.task}
    except (route_tool.RoutesError, budget_tool.BudgetError) as error:
        verdict = {"allow": False, "reasons": [str(error)], "task": args.task}

    print(json.dumps(verdict, ensure_ascii=False))
    return 0 if verdict["allow"] else 3


if __name__ == "__main__":
    sys.exit(main())
