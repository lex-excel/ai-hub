#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Координатор AI-Hub: единый бриф на задачу, приём вопросов, запись исхода.

Собирает в одном месте то, что раньше приходилось держать в голове:
уровень данных, маршрут, подходящие навыки, уроки прошлых задач и экономику.
Ничего не отправляет и не тратит: только читает локальные правила и файлы.

Использование:
    py -3 -B tools/dispatch.py intake T-9000
    py -3 -B tools/dispatch.py brief T-9000 --type code-change --money 40
    py -3 -B tools/dispatch.py record T-9000 --type code-change --route standard \
        --model gpt-6.2-sol --accepted
    py -3 -B tools/dispatch.py advise --type code-change
    py -3 -B tools/dispatch.py economy

Код возврата: 0 — бриф построен, 3 — маршрут запрещён или ошибка входа.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

HUB = Path(os.environ.get("AI_HUB_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(HUB / "tools"))

import budget as budget_tool  # noqa: E402
import catalog as catalog_tool  # noqa: E402
import economy as economy_tool  # noqa: E402
import hub  # noqa: E402
import learn  # noqa: E402
import preferences
import preflight  # noqa: E402
import route as route_tool  # noqa: E402
import skills as skills_tool  # noqa: E402

BALANCES = HUB / "storage" / "balances.json"

MAX_QUESTIONS = 3

PHASES = [
    {"name": "Понять", "action": "прочитать карточку, паспорт проекта и знания; отделить факты от предположений",
     "gate": "цель и проверяемый результат сформулированы"},
    {"name": "Уточнить", "action": "задать только блокирующие вопросы, с рекомендованным ответом",
     "gate": "уровень данных и объём согласованы"},
    {"name": "Спланировать", "action": "разбить на подзадачи с артефактами и проверками; выбрать маршруты",
     "gate": "у каждой подзадачи есть контракт результата"},
    {"name": "Делегировать", "action": "выдать короткие брифы; независимые подзадачи — параллельно",
     "gate": "бриф содержит уровень, маршрут, границы и проверку"},
    {"name": "Проверить", "action": "независимая приёмка артефакта против критериев; повтор в чистой копии",
     "gate": "все критерии подтверждены доказательством"},
    {"name": "Исправить", "action": "при провале — одна попытка на ступень выше с новым брифом",
     "gate": "после второй неудачи — стоп и вопрос владельцу"},
    {"name": "Закрыть", "action": "записать результат в карточку, исход — в журнал обучения, знания — в knowledge/",
     "gate": "карточка COMPLETED, исход записан"},
]

# Статусы, в которых задачу можно начинать. Терминальные и уже идущие —
# не готовы к запуску (I-0009).
RUNNABLE_STATUSES = ("QUEUED", "RUNNING")

_HINT_CACHE: list[tuple[str, str]] | None = None


def _route_hints() -> list[tuple[str, str]]:
    """Подстроки моделей из config/routes.yaml, длинные — первыми (I-0011)."""
    global _HINT_CACHE
    if _HINT_CACHE is None:
        pairs: list[tuple[str, str]] = []
        try:
            for name, spec in (route_tool.load_config().get("routes") or {}).items():
                for pattern in spec.get("match") or []:
                    pairs.append((str(pattern).strip().lower(), name))
        except route_tool.RoutesError:
            pairs = []
        pairs.sort(key=lambda item: len(item[0]), reverse=True)
        _HINT_CACHE = pairs
    return _HINT_CACHE


def _read(task_id: str) -> tuple[Path, dict, str]:
    path = hub.get_task_path(task_id)
    meta, body = hub.read_task(path)
    return path, meta, body


def _section(body: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    return match.group(1).strip() if match else ""


def _criteria(body: str) -> list[str]:
    """Пункты критериев: чекбоксы [ ]/[x] снимаются, перенос строки продолжает пункт."""
    text = _section(body, "Критерии готовности")
    items: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped in ("- (не задано)", "- Проверяемое условие 1",
                                        "- Проверяемое условие 2"):
            continue
        bullet = re.match(r"^[-*]\s+(.*)$", stripped)
        if bullet:
            value = re.sub(r"^\[[ xX]\]\s*", "", bullet.group(1)).strip()
            if value:
                items.append(value)
        elif items and not stripped.startswith("#"):
            items[-1] = f"{items[-1]} {stripped}".strip()
    return items


def infer_task_type(meta: dict, body: str) -> str | None:
    """Тип из карточки или явных слов. Без сигнала — None, чтобы задать вопрос."""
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
    return None


def resolve_task_type(meta: dict, body: str, override: str | None = None) -> tuple[str | None, str]:
    """Тип и его источник: cli | card | guessed | none.

    Угаданный тип не считается подтверждённым: бриф просит владельца
    зафиксировать его в карточке (task set-type), а обучение такие записи
    не принимает (I-0009).
    """
    if override and override.strip():
        return override.strip().lower(), "cli"
    explicit = (meta.get("type") or "").strip().lower()
    if explicit:
        return explicit, "card"
    guessed = infer_task_type(meta, body)
    return (guessed, "guessed") if guessed else (None, "none")


def resolve_weight(meta: dict, task_type: str | None, routes_config: dict | None) -> str:
    """Вес задачи: карточка → тип; неизвестный — heavy (P-9000)."""
    value = str(meta.get("weight") or "").strip().lower()
    if value in ("light", "heavy"):
        return value
    rule = ((routes_config or {}).get("types") or {}).get((task_type or "").strip().lower()) or {}
    value = str(rule.get("weight") or "").strip().lower()
    return value if value in ("light", "heavy") else "heavy"


def delegation_hint(decision: dict | None) -> str | None:
    if not decision:
        return None
    haystack = f"{decision.get('provider') or ''}/{decision.get('model') or ''}".lower()
    for pattern, name in _route_hints():
        if pattern and pattern in haystack:
            return name
    return None


LEVEL_RANK = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4}
CANDIDATE_ROUTES = ("standard", "fast", "free")
WINDOW_LABELS = {"five_hour": "5 ч", "week": "неделя"}
BILLING_LABELS = {"plan": "подписка", "free": "бесплатно", "api": "API"}
DEFAULT_BILLING_PRIORITY = ["plan", "free", "api"]


def _quota_window(block: dict | None) -> dict | None:
    if not block:
        return None
    return {
        "used_percent": block.get("used_percent"),
        "resets_at": block.get("reset_at") or block.get("resets_at"),
    }


def quota_from_economy(economy: dict | None) -> dict | None:
    """Квота Codex из единственного расчёта economy (`control.codex`)."""
    codex = ((economy or {}).get("control") or {}).get("codex") or {}
    if not codex:
        return None
    five = _quota_window(codex.get("five_hour"))
    week = _quota_window(codex.get("week"))
    used_values = [item["used_percent"] for item in (five, week)
                   if item and isinstance(item.get("used_percent"), (int, float))]
    return {
        "blocked": bool(codex.get("blocked")),
        "blocked_window": codex.get("blocked_window"),
        "threshold_percent": codex.get("threshold_percent"),
        "available": bool(five or week),
        "used_percent": max(used_values) if used_values else None,
        "as_of": codex.get("as_of"),
        "age_minutes": codex.get("age_minutes"),
        "stale": bool(codex.get("stale", True)),
        "stale_after_minutes": codex.get("stale_after_minutes"),
        "five_hour": five,
        "week": week,
    }


def _route_availability(level: str) -> dict[str, dict]:
    """Доступность маршрутов из tools/available.py (T-9000).

    Сбой проверки не ломает вывод брифа и не означает наличие доступа.
    """
    try:
        import available as available_tool
        return available_tool.route_map(level=level)
    except Exception:  # noqa: BLE001 — бриф не должен падать из-за проверки
        return {}


def _candidates(level: str, quota: dict | None, budget_left: float | None,
                estimates: dict | None, config: dict | None, *,
                extra: tuple[str, ...] = ()) -> list[dict]:
    """Базовые кандидаты и маршруты, указанные в правиле типа."""
    routes = (config or {}).get("routes") or {}
    level_rank = LEVEL_RANK.get((level or "").upper(), 99)
    availability = _route_availability(level)
    rows: list[dict] = []
    for name in dict.fromkeys((*CANDIDATE_ROUTES, *extra)):
        spec = routes.get(name) or {}
        max_level = str(spec.get("max_level") or "").upper()
        allow, reason = True, "доступен"
        if not spec:
            allow, reason = False, f"маршрут {name} не описан в config/routes.yaml"
        elif max_level not in LEVEL_RANK or level_rank == 99:
            allow, reason = False, "неизвестный уровень данных или предел маршрута"
        elif level_rank > LEVEL_RANK[max_level]:
            allow, reason = False, f"уровень {level} выше допустимого {max_level}"
        elif availability.get(name, {}).get("available") is not True:
            allow, reason = False, ("маршрут недоступен: "
                                    + str(availability.get(name, {}).get("reason") or "доступ не подтверждён"))
        elif name == "standard" and quota and quota.get("blocked"):
            threshold = quota.get("threshold_percent") or 95
            kind = WINDOW_LABELS.get(quota.get("blocked_window") or "", "окно")
            allow, reason = False, (
                f"окно Codex ≥{threshold}% ({kind}): пауза, а не повтор")
        elif spec.get("billing") == "api" and (budget_left is None or budget_left <= 0):
            allow, reason = False, "API-бюджет исчерпан или не читается"
        elif spec.get("billing") == "api":
            cost = (estimates or {}).get(name)
            price = cost.get("rub") if isinstance(cost, dict) else None
            if not math.isfinite(budget_left):
                allow, reason = False, "остаток бюджета неизвестен"
            elif price is None:
                allow, reason = False, "цена неизвестна, до запуска нужна оценка"
            elif type(price) not in (int, float) or not math.isfinite(price) or price <= 0:
                allow, reason = False, "некорректная оценка стоимости"
            elif price > budget_left:
                allow, reason = False, f"прогноз {price:g} ₽ превышает остаток {budget_left:g} ₽"
        if allow and availability.get(name, {}).get("transport_status") == "not_checked":
            reason = availability[name].get("reason") or reason
        rows.append({
            "route": name,
            "allow": allow,
            "reason": reason,
            "billing": spec.get("billing"),
            "provider": spec.get("provider"),
            "max_level": max_level or None,
            "estimated_cost": (estimates or {}).get(name),
        })
    return rows


def _selection(level: str, type_source: str, task_type: str | None,
               preferred: str | None, candidates: list[dict]) -> tuple[str | None, str, bool]:
    """Выбранный маршрут, обоснование и отдельная готовность выбора."""
    allowed = {row["route"] for row in candidates if row.get("allow")}
    selected = preferred if preferred in allowed else None
    if selected is None:
        why = next((row["reason"] for row in candidates if row["route"] == preferred),
                   "для типа не указан маршрут запуска")
    else:
        why = (f"тип {task_type} → {preferred or selected}; "
               f"{selected} разрешён и не нарушает уровень, квоту и бюджет")
    selection_ready = bool(selected) and type_source in ("card", "cli") \
        and (level or "").upper() in LEVEL_RANK
    return selected, why, selection_ready


def scope_conflict(body: str, task_type: str | None) -> bool:
    goal = _section(body, "Цель")
    criteria = _criteria(body)
    scope = "\n".join(_section(body, k) for k in ("Требования", "Границы", "Ограничения"))
    readonly = re.search(r"без (?:правок|изменений)|не (?:меня\w+|внос\w+|исправля\w+)(?: (?:код|файлы|правки|изменения))?(?=[.,!;\n]|$)|только (?:проверить|проверка|отч[её]т)", goal + "\n" + scope, re.I)
    edits = any(re.search(r"изменения внесены|правки внесены|^исправ(?:ить|лено|лена|лен)\b", c, re.I)
                for c in criteria)
    return bool(readonly and (task_type in ("code-change", "infra") or edits))


def questions(meta: dict, body: str, *, task_type: str | None = None,
              level: str | None = None, decision: dict | None = None,
              money: float | None = None, task_type_source: str = "confirmed") -> list[dict]:
    """Блокирующие вопросы с рекомендованным ответом. Без вопросов «для полноты»."""
    level = (level or meta.get("level") or "UNKNOWN").upper()
    project = (meta.get("project") or "general").strip()
    result: list[dict] = []

    if level == "UNKNOWN" or level not in ("L0", "L1", "L2", "L3", "L4"):
        result.append({
            "id": "level",
            "question": "К какому уровню данных относится задача по security/DATA_CLASSIFICATION.md?",
            "recommend": "L1, если это внутренняя техническая информация без коммерческих данных; "
                         "L2, если есть названия/суммы клиентов",
            "why": "без уровня нельзя выбрать облачную модель и маршрут",
        })
    if not task_type:
        result.append({
            "id": "type",
            "question": "Какой тип задачи из config/routes.yaml?",
            "recommend": "code-change для правки кода; code-review для проверки без правки; "
                         "infra для инфраструктуры и конфигов; plan для архитектуры/плана; "
                         "summary для сводки",
            "why": "от типа зависит исполнитель, приёмка и цена",
        })
    elif task_type_source == "guessed":
        result.append({
            "id": "type",
            "question": f"Тип определён эвристикой: {task_type}. Подтвердить его в карточке?",
            "recommend": f"если верно: python tools/hub.py task set-type {meta.get('id', 'T-XXXX')} "
                         f"{task_type} --ref <ссылка>; иначе укажите другой тип из config/routes.yaml",
            "why": "угаданный тип не хранится как факт и не даёт запускать задачу",
        })
    criteria = _criteria(body)
    if not criteria:
        result.append({
            "id": "criteria",
            "question": "Какой проверяемый результат подтвердит готовность?",
            "recommend": "команда/тест с exit 0 и конкретный артефакт; для документа — ссылка на источник",
            "why": "без критерия приёмка невозможна, а задача не закрывается",
        })
    goal = _section(body, "Цель")
    if scope_conflict(body, task_type):
        result.insert(0, {"id": "scope", "question": "Нужен только отчёт или также исправления?",
                          "recommend": "до ответа ограничиться анализом",
                          "why": "запрет правок расходится с типом задачи или критериями"})
    if goal.casefold().strip(" .!?") in {"улучшить", "сделать лучше", "оптимизировать", "разобраться", "как обычно"} and (
            not criteria or all(c.casefold().strip(" .") in {"изменения внесены", "готово", "сделано"}
                                for c in criteria)):
        goal = ""
    if not goal or goal.startswith("(") or goal == "Зачем задача нужна и какой результат считается успехом.":
        result.append({
            "id": "goal",
            "question": "Что должно измениться в мире после задачи (одна фраза)?",
            "recommend": "наблюдаемый результат, а не способ решения",
            "why": "цель задаёт границы и не даёт расползтись объёму",
        })
    rationale = _section(body, "Обоснование")
    if "approved_scope" in meta and rationale in (
        "", "Наблюдение и источник, гипотеза, альтернативы, выбор и границы.",
    ):
        result.append({
            "id": "rationale",
            "question": "Какое наблюдение объясняет задачу и выбранный объём?",
            "recommend": "сначала сверить доступные источники и поручение владельца",
            "why": "обоснование нужно для согласования новой карточки",
        })
    if project != "general" and not (HUB / "projects" / project / "PROJECT.md").is_file():
        result.append({
            "id": "project",
            "question": f"Для проекта {project!r} нет паспорта PROJECT.md. Где рабочая папка и границы?",
            "recommend": "указать путь проекта или создать projects/<имя>/PROJECT.md",
            "why": "без паспорта агент не знает, где работать и что нельзя менять",
        })
    if decision is not None and not decision.get("allow"):
        result.append({
            "id": "route",
            "question": f"Маршрут запрещён: {decision.get('reason')}. Что меняем?",
            "recommend": "поднять уровень классификации, сменить тип или дождаться решения владельца",
            "why": "иначе первый же внешний вызов нарушит правила",
        })
    if money is not None and money > 0:
        try:
            import budget as budget_tool
            cap = budget_tool.load_cap()
            if not math.isfinite(cap) or not math.isfinite(money) or money > cap:
                result.append({
                    "id": "budget",
                    "question": f"Платный вызов на {money:g} запрошен, недельный лимит {cap:g} ₽. Сократить расход?",
                    "recommend": "сначала бесплатный/подписочный маршрут; лимит поднимает только владелец",
                    "why": "без лимита платные вызовы технически запрещены",
                })
        except Exception:
            result.append({"id": "budget", "question": "Не удалось проверить лимит. Продолжить без платных вызовов?",
                           "recommend": "проверить бюджет", "why": "неизвестен предел расходов"})
    return result


def _skills_for(meta: dict, body: str, task_type: str | None, limit: int) -> list[dict]:
    # Название и цель, без требований и служебных слов: тело карточки даёт
    # слишком много общих совпадений (I-0019).
    query_parts = [meta.get("title", ""), _section(body, "Цель"), task_type or ""]
    query = " ".join(part for part in query_parts if part)
    try:
        found = skills_tool.find_skills(query, limit=limit)
    except skills_tool.SkillError:
        return []
    return found


def build_brief(task_id: str, *, task_type: str | None = None, level: str | None = None,
                money: float | None = None, skills_limit: int = 3,
                include_economy: bool = True, effort: str | None = None,
                effort_reason: str = "") -> dict:
    path, meta, body = _read(task_id)
    resolved_type, type_source = resolve_task_type(meta, body, task_type)
    try:
        completion_mode = hub.task_acceptance.mode(meta)
        completion_error = None
    except ValueError as error:
        completion_mode, completion_error = None, str(error)
    card_level = (meta.get("level") or "UNKNOWN").strip().upper()
    resolved_level = (level or card_level).strip().upper()
    downgrade = LEVEL_RANK.get(resolved_level, 99) < LEVEL_RANK.get(card_level, 99)
    if downgrade:
        resolved_level = card_level

    economy = None
    if include_economy:
        try:
            economy = economy_tool.snapshot()
        except (economy_tool.EconomyError, budget_tool.BudgetError, OSError) as error:
            economy = {"ok": False, "warnings": [{"code": "economy-error", "severity": "critical",
                                                  "message": str(error), "action": ""}]}

    try:
        routes_config = route_tool.load_config()
    except (route_tool.RoutesError, OSError):
        routes_config = None
    quota = quota_from_economy(economy)
    if quota is None:
        try:
            quota = quota_from_economy({"control": {"codex": economy_tool.codex_quota_snapshot(BALANCES)}})
        except (economy_tool.EconomyError, OSError, ValueError):
            pass
    codex_used = quota.get("used_percent") if quota else None
    weight = resolve_weight(meta, resolved_type, routes_config)

    decision = None
    pf = None
    if resolved_type:
        try:
            decision = route_tool.decide(resolved_type, resolved_level,
                                         codex_used=codex_used, codex_quota=quota,
                                         weight=weight, config=routes_config, launch=True)
        except (route_tool.RoutesError, preflight.columnpolicy.PolicyError,
                Exception) as error:  # noqa: BLE001 — бриф не должен падать из-за правил
            decision = {"allow": False, "reason": f"маршрут не проверен: {error}"}

    economy_control = (economy or {}).get("control") or {}
    budget_amount = money if money is not None and math.isfinite(money) and money > 0 else 0
    budget = (budget_tool.check(budget_amount, path=budget_tool.STATE,
                                aggregate=True, report=economy)
              if economy is not None else {})
    budget_left = budget.get("left")
    estimates = economy_control.get("estimates") or {}
    if money is not None and math.isfinite(money) and money > 0:
        estimates = {**estimates, **{key: {"rub": money} for key, spec in
            ((routes_config or {}).get("routes") or {}).items() if spec.get("billing") == "api"}}
    preferred = delegation_hint(decision)
    fallback = ((decision or {}).get("fallback") or {}).get("route")
    priority = (routes_config or {}).get("billing_priority") or DEFAULT_BILLING_PRIORITY
    candidates = _candidates(resolved_level, quota, budget_left, estimates, routes_config,
                             extra=tuple(name for name in (preferred, fallback) if name))
    # Запрет по типу, весу или подписке важнее общей доступности поставщика.
    # Резерв из правила требует отдельного решения (tools/route.py).
    for row in candidates:
        if not row["allow"]:
            continue
        if row["route"] == fallback:
            row.update(allow=False, reason="резерв только по явному решению")
        elif not (decision and decision.get("allow")):
            row.update(allow=False, reason=(decision or {}).get("reason") or "тип не проверен")
        elif row["route"] != preferred:
            row.update(allow=False, reason=f"для типа {resolved_type} предусмотрен {preferred or 'ручной выбор'}")
    learned = None
    eligible = {row["route"] for row in candidates if row["allow"]}
    if resolved_type and eligible:
        try:
            learned = learn.advise(resolved_type, allowed_routes=eligible)
        except (learn.LearnError, OSError):
            learned = None
    selected_route, selection_why, selection_ready = _selection(
        resolved_level, type_source, resolved_type, preferred, candidates)
    selected = next((row for row in candidates if row["route"] == selected_route), None)
    paid = bool(selected and selected["billing"] == "api")
    if selected and resolved_type:
        # Как и при запуске, проверяем именно выбранного исполнителя. Оценка
        # расходов на запасной API не относится к подписке или бесплатному пути.
        try:
            launch_config = route_tool.launch_config(routes_config, resolved_type, selected_route)
            pf = preflight.decide(task=task_id, task_type=resolved_type,
                                  level=resolved_level, money=money if paid else None,
                                  codex_used=codex_used, codex_quota=quota, weight=weight,
                                  routes_config=launch_config, launch=True, budget_report=economy)
            decision = pf.get("route") or decision
        except Exception as error:
            pf = {"allow": False, "reasons": [f"маршрут не проверен: {error}"]}

    model_selection = None
    if resolved_type and selected_route:
        model_selection = catalog_tool.launch_choice(resolved_type, resolved_level, selected_route, weight,
                                                     effort=effort, effort_reason=effort_reason)
    elif resolved_type:
        model_selection = {"selected": None, "fresh": False, "candidates": [],
                           "why": "маршрут не выбран — модель не выбирается",
                           "warnings": []}

    criteria = _criteria(body)
    acceptance_command = (f"python tools/accept.py artifacts/{task_id}/result.json "
                          f"--rerun --workspace <чистая копия>")
    blockers: list[str] = []
    if downgrade:
        blockers.append(f"нельзя понизить уровень карточки {card_level} через --level")
    if paid:
        if money is None or not math.isfinite(money) or money <= 0:
            blockers.append("для запуска API нужна положительная оценка в рублях (--money)")
    status = meta.get("status", "")
    if status not in RUNNABLE_STATUSES:
        blockers.append(f"статус {status or 'не задан'} — запуск возможен из QUEUED или RUNNING")
    if meta.get("approved_scope") != hub.scope_digest(meta, body):
        blockers.append("постановка карточки требует согласования")
    if not resolved_type:
        blockers.append("тип задачи не задан")
    elif type_source == "guessed":
        blockers.append(f"тип {resolved_type} определён эвристикой — подтвердите через task set-type")
    question_rows = questions(meta, body, task_type=resolved_type, level=resolved_level,
                              decision=decision, money=money if paid else None,
                              task_type_source=type_source)
    if question_rows:
        blockers.append(f"блокирующих вопросов: {len(question_rows)}")
    if decision is not None and not decision.get("allow"):
        blockers.append(f"маршрут запрещён: {decision.get('reason')}")
    if decision is not None and not bool(pf and pf.get("allow")):
        blockers.append("preflight не разрешает запуск")
    selected_skills = [{k: skill.get(k) for k in
                        ("name", "title", "description", "level", "cost", "rel", "score", "matched", "revision")}
                       for skill in _skills_for(meta, body, resolved_type, skills_limit)]
    brief = {
        "task": task_id,
        "title": meta.get("title", ""),
        "project": meta.get("project", "general"),
        "status": status,
        "level": resolved_level,
        "type": resolved_type,
        "type_source": type_source,
        "path": str(path),
        "route": decision,
        "billing_priority": priority,
        "delegation": selected_route,
        "candidates": candidates,
        "selected_route": selected_route,
        "why": selection_why,
        "model": model_selection,
        "weight": weight,
        "codex_thresholds": {
            "pause_percent": (routes_config or {}).get("codex_pause_percent") or 95,
            "light_percent": (routes_config or {}).get("codex_light_percent") or 70,
            "light_week_percent": (routes_config or {}).get("codex_light_week_percent") or 90,
        },
        "decided_at": datetime.now(timezone.utc).isoformat(),
        "selection_ready": selection_ready,
        "quota": quota,
        "budget_left": budget_left,
        "estimated_cost": estimates,
        "preflight": {
            "allow": bool(pf and pf.get("allow")),
            "reasons": (pf or {}).get("reasons", []),
        },
        "goal": _section(body, "Цель"),
        "criteria": criteria,
        "skills": selected_skills,
        "learned": learned,
        "preferences": preferences.read(HUB, meta.get("project") or "general",
                                        include_ux=preferences.ux_context(selected_skills,criteria)),
        "economy": {
            "ok": bool(economy and economy.get("ok", True)),
            "topups": (economy or {}).get("topups", []),
            "warnings": [warning for warning in (economy or {}).get("warnings", [])
                         if warning.get("severity") in ("critical", "warn")],
        } if economy else None,
        "questions": question_rows,
        "phases": PHASES,
        "acceptance": {
            "kind": (decision or {}).get("acceptance"),
            "completion_mode": completion_mode,
            "completion_error": completion_error,
            "criteria": criteria,
            "contract": f"artifacts/{task_id}/result.json (docs/RESULT-CONTRACT.md)",
            "command": acceptance_command if (decision or {}).get("acceptance") == "tests" else None,
        },
        "budget_checked": paid and money is not None,
    }
    critical_economy = bool(
        brief.get("economy")
        and any(item["severity"] == "critical"
                and item["code"] in ("budget-exhausted", "budget-unreadable")
                for item in brief["economy"]["warnings"])
    )
    if paid and critical_economy:
        blockers.append("недельный бюджет исчерпан или не читается")
    if not selected_route and resolved_level in ("L0", "L1"):
        blockers.append(selection_why)
    if selected_route and (not (model_selection or {}).get("selected")
                           or not model_selection.get("effort")):
        blockers.append((model_selection or {}).get("why") or "модель и усилие не определены")
    model = model_selection or {}
    brief["launch"] = {
        "version": 1, "allow": bool(selected_route and not blockers),
        "route": selected_route, "model": model.get("selected"), "effort": model.get("effort"),
        "why": model.get("why") if selected_route else selection_why,
        "blockers": blockers, "level": resolved_level, "weight": weight, "type": resolved_type,
        "scope": hub.scope_digest(meta, body),
        "limits": {"quota": quota if preferred == "standard" else None,
                   "subscription": (decision or {}).get("subscription"),
                   "budget": budget if paid or preferred == "fast" else None,
                   "api_estimate_rub": money if preferred == "fast" and money is not None
                   and math.isfinite(money) else None},
    }
    brief["blockers"] = blockers
    brief["ready"] = not blockers
    brief["selection_ready"] = selection_ready and brief["ready"]
    return brief


def render_brief(brief: dict) -> str:
    type_note = {"card": "подтверждён карточкой", "cli": "задан вручную",
                 "guessed": "определён эвристикой — не подтверждён"}.get(
                     brief.get("type_source", ""))
    type_label = (f"{brief['type']} ({type_note})" if brief.get("type") and type_note
                  else brief.get("type") or "не определён")
    lines = [f"# Бриф {brief['task']} — {brief['title']}",
             f"Проект: {brief['project']} · статус: {brief['status']} · "
             f"данные: {brief['level']} · тип: {type_label} · вес: {brief.get('weight') or '—'}"]
    route = brief.get("route") or {}
    lines.append("")
    lines.append("Цель владельца: " + (brief.get("goal") or "уточнить"))
    if brief.get("questions"):
        lines.append("Сначала уточнить: " + brief["questions"][0]["question"])
    elif brief.get("blockers"):
        lines.append("Сначала устранить: " + brief["blockers"][0])
    elif brief.get("ready"):
        lines.append("После выполнения сверить результат с каждым критерием и приложить подтверждения.")
    lines.append("")
    prefs = brief.get("preferences") or {}
    if prefs.get("confirmed"):
        lines.append("Формат по умолчанию · " + " · ".join(prefs["confirmed"]))
    if prefs.get("suggestions"):
        lines.append("Гипотезы, пока не применять · " + " · ".join(prefs["suggestions"]))
    if prefs.get("conflicts"):
        lines.append("Нужно уточнить UX-предпочтение (не применять до решения): " + " • ".join(prefs["conflicts"]))
    lines.append("## Маршрут")
    if route.get("allow") or route.get("reason"):
        lines.append(f"{'РАЗРЕШЁН' if route.get('allow') else 'ЗАПРЕЩЁН'}: {route.get('reason', 'правило не проверено')}")
    elif not brief.get("type"):
        lines.append("ЗАПРЕЩЁН: тип задачи не задан — маршрут не выбран.")
    else:
        lines.append("ЗАПРЕЩЁН: маршрут не проверен.")
    for reason in brief["preflight"].get("reasons", []):
        if not route.get("allow") or "все правила пройдены" not in reason:
            lines.append(f"- preflight: {reason}")
    if route.get("executor"):
        model = route.get("model") or "—"
        lines.append(f"Исполнитель: {route.get('executor')} · модель: {route.get('provider')}/{model} · "
                     f"приёмка: {route.get('acceptance')}")
    if brief.get("delegation"):
        lines.append(f"Подсказка делегирования: {brief['delegation']} "
                     "(именованные маршруты — config/routes.yaml, запуск — tools/delegate.py)")
    priority = brief.get("billing_priority") or []
    if priority:
        lines.append("Оплата по приоритету: " + " → ".join(BILLING_LABELS.get(item, item)
                                                          for item in priority))
    second = route.get("fallback")
    if second and not brief.get("selected_route"):
        lines.append(f"Следующая ступень: маршрут {second.get('route')} "
                     f"({second.get('billing') or '?'}: {second.get('provider') or '—'}/"
                     f"{second.get('model') or '—'}) — только явным решением координатора.")

    candidates = brief.get("candidates") or []
    if candidates:
        lines.append("")
        lines.append("## Автовыбор")
        for row in candidates:
            mark = "можно" if row.get("allow") else "нельзя"
            lines.append(f"- {row['route']} ({mark}): {row.get('reason')}")
        selected = brief.get("selected_route") or "—"
        lines.append(f"Выбран: {selected}. {brief.get('why', '')}")
        model_choice = brief.get("model") or {}
        if model_choice:
            lines.append(f"Модель: {model_choice.get('selected') or '—'}, усилие "
                         f"{model_choice.get('effort') or '—'}. {model_choice.get('why', '')}")
            for warning in model_choice.get("warnings") or []:
                lines.append(f"! {warning}")
        if brief.get("selection_ready"):
            lines.append("Выбор готов (selection_ready).")
        else:
            lines.append("Выбор не готов (selection_ready=false) — см. вопросы.")
        quota = brief.get("quota") or {}
        if quota:
            five = (quota.get("five_hour") or {}).get("used_percent")
            week = (quota.get("week") or {}).get("used_percent")
            stale = "устарел" if quota.get("stale") else "свежий"
            if quota.get("stale") or five is None or week is None:
                state = "квота не подтверждена"
            else:
                state = "пауза" if quota.get("blocked") else "ниже порога"
            lines.append(f"Квота Codex: 5 ч — {five if five is not None else '—'}%, "
                         f"неделя — {week if week is not None else '—'}%, порог "
                         f"{quota.get('threshold_percent') or 95}%, сигнал {stale}, {state}.")
        if brief.get("budget_left") is not None:
            lines.append(f"Бюджет API: осталось {brief['budget_left']:g} ₽.")

    if brief["skills"]:
        lines.append("")
        lines.append("## Навыки")
        lines.append("Выбери способ по цели и предпочтениям проекта. Если результат однозначен, "
                     "применяй подходящий навык без вопроса. При существенной разнице покажи до трёх "
                     "вариантов, рекомендуй один и уточни только то, что меняет выбор.")
        lines.append("Только после успешной проверки реально применённого навыка добавь отдельную "
                     "строку в раздел «Результат» задачи в формате «- Проверен навык имя@версия».")
        names = {item["name"] for item in brief["skills"]}
        if {"montazh-kollazh", "video-edit-delivery"} <= names:
            lines.append("Для видео различай нарезку и оформление готового рилса. "
                         "Если стиль ещё не выбран, предложи обычный монтаж или бумажный «Коллаж».")
        for skill in brief["skills"]:
            lines.append(f"- {skill['name']} ({skill['level']}, {skill['cost']}): {skill['description']}")
            if skill.get("revision"):
                lines.append(f"  Версия: {skill['name']}@{skill['revision']}")
            lines.append(f"  {skill['rel']}; совпадения: {', '.join(skill.get('matched') or [])}")
    else:
        lines.append("")
        lines.append("## Навыки")
        lines.append("- подходящих локальных навыков нет в выдаче. Предложи доступный способ. Кандидаты во внешнем каталоге (только чтение): "
                     "py -3 -B tools/skills.py discover '<2–4 английских слова>' --limit 5")

    learned = brief.get("learned")
    if learned and learned.get("recommended"):
        lines.append("")
        lines.append("## Уроки прошлых задач")
        lines.append(f"{learned['recommended']} ({learned['confidence']}): {learned['reason']}")

    economy = brief.get("economy")
    if economy:
        lines.append("")
        lines.append("## Экономика")
        for topup in economy.get("topups", []):
            lines.append(f"- пополнить {topup['source']} на {topup['recommend']:g} {topup['currency']}")
        for warning in economy.get("warnings", []):
            lines.append(f"- [{warning['severity']}] {warning['message']}")
        if not economy.get("topups") and not economy.get("warnings"):
            lines.append("- предупреждений нет")

    if brief["questions"]:
        lines.append("")
        lines.append(f"## Вопросы владельцу ({len(brief['questions'])})")
        for index, item in enumerate(brief["questions"], 1):
            lines.append(f"{index}. {item['question']}")
            lines.append(f"   Рекомендую: {item['recommend']}")
            lines.append(f"   Почему: {item['why']}")

    lines.append("")
    lines.append("## Порядок работы")
    lines.append("Фазы: " + " → ".join(phase["name"] for phase in brief["phases"])
                 + "; действия, гейты и шаблон карточки — docs/WORKFLOW.md.")

    lines.append("")
    lines.append("## Приёмка")
    if brief["acceptance"].get("completion_error"):
        lines.append(f"Режим закрытия: {brief['acceptance']['completion_error']}")
    elif brief["acceptance"].get("completion_mode"):
        lines.append(f"Режим закрытия: {brief['acceptance']['completion_mode']}")
    for criterion in brief["criteria"] or ["(критерии не заданы — см. вопросы)"]:
        lines.append(f"- {criterion}")
    if brief["acceptance"].get("command"):
        lines.append(f"Команда: {brief['acceptance']['command']}")
    lines.append("")
    if brief["ready"]:
        if brief.get("status") == "QUEUED":
            lines.append("Итог: перед исполнением переведите задачу в RUNNING через task start.")
        else:
            lines.append("Итог: можно продолжать текущую задачу.")
    else:
        blockers = brief.get("blockers") or ["сначала ответьте на вопросы/снимите запрет"]
        lines.append("Итог: запуск не готов — " + "; ".join(blockers) + ".")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Координатор AI-Hub")
    sub = parser.add_subparsers(dest="command", required=True)

    intake = sub.add_parser("intake", help="пробелы постановки и вопросы владельцу")
    intake.add_argument("task_id")
    intake.add_argument("--type", dest="task_type", default=None)
    intake.add_argument("--json", action="store_true")

    brief = sub.add_parser("brief", help="единый бриф: маршрут, навыки, экономика")
    brief.add_argument("task_id")
    brief.add_argument("--type", dest="task_type", default=None)
    brief.add_argument("--level", default=None)
    brief.add_argument("--money", type=float, default=None)
    brief.add_argument("--effort", choices=("low", "medium", "high"))
    brief.add_argument("--effort-reason", default="")
    brief.add_argument("--skills", type=int, default=3)
    brief.add_argument("--no-economy", action="store_true")
    brief.add_argument("--json", action="store_true")

    rec = sub.add_parser("record", help="записать исход задачи в журнал обучения")
    rec.add_argument("task_id")
    rec.add_argument("--type", dest="task_type", default=None)
    rec.add_argument("--route", default=None)
    rec.add_argument("--model", default="")
    rec.add_argument("--provider", default="")
    rec.add_argument("--cost", type=float, default=None)
    rec.add_argument("--currency", default="")
    rec.add_argument("--attempts", type=int)
    rec.add_argument("--minutes", type=float, default=None)
    rec.add_argument("--from-run", default=None,
                     help="каталог прогона с run.json (или путь к run.json)")
    rec.add_argument("--note", default="")
    status = rec.add_mutually_exclusive_group()
    status.add_argument("--accepted", dest="accepted", action="store_true", default=None)
    status.add_argument("--failed", dest="accepted", action="store_false")

    adv = sub.add_parser("advise", help="совет по маршруту на основе исходов")
    adv.add_argument("--type", dest="task_type", required=True)
    adv.add_argument("--json", action="store_true")

    econ = sub.add_parser("economy", help="экономический обзор")
    econ.add_argument("--json", action="store_true")
    econ.add_argument("--strict", action="store_true")

    args = parser.parse_args(argv)

    try:
        if args.command == "economy":
            result = economy_tool.snapshot()
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
                  else economy_tool.render(result))
            return 3 if (args.strict and not result["ok"]) else 0

        if args.command == "advise":
            result = learn.advise(args.task_type)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif result["recommended"]:
                print(f"{result['type']} → {result['recommended']} ({result['confidence']})")
                print(result["reason"])
            else:
                print(result["reason"])
            return 0

        if args.command == "record":
            run = {}
            manual_metrics = args.cost is not None or args.minutes is not None or args.attempts is not None or bool(args.currency)
            if args.from_run:
                run_path = Path(args.from_run)
                if run_path.is_dir():
                    run_path = run_path / "run.json"
                try:
                    run = json.loads(run_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as error:
                    raise learn.LearnError(f"run.json не читается: {error}") from error
                if not isinstance(run, dict) or run.get("task") != args.task_id:
                    raise learn.LearnError("отчёт запуска не относится к указанной задаче")
                for field, value in (("type", args.task_type), ("route", args.route),
                                     ("model", args.model), ("provider", args.provider)):
                    if run.get(field) is not None and not isinstance(run.get(field), str):
                        raise learn.LearnError(f"некорректное поле {field} в отчёте запуска")
                    if value and run.get(field) and value != run[field]:
                        raise learn.LearnError(f"поле {field} расходится с отчётом запуска")
                args.task_type = args.task_type or run.get("type")
                args.route = args.route or run.get("route")
                args.model = args.model or run.get("model", "")
                args.provider = args.provider or run.get("provider", "")
                summary = run.get("summary") or {}
                if not isinstance(summary, dict): raise learn.LearnError("некорректная сводка запуска")
                if args.cost is None:
                    accounting = run.get("budget") or {}
                    if not isinstance(accounting, dict): raise learn.LearnError("некорректный бюджет запуска")
                    if accounting.get("status") == "settled" and accounting.get("actual_rub") is not None:
                        amount, unit = accounting["actual_rub"], "RUB"
                    elif accounting.get("cost_usd") is not None:
                        amount, unit = accounting["cost_usd"], "USD"
                    else:
                        raw_unit = summary.get("currency")
                        amount, unit = summary.get("cost"), raw_unit.upper() if isinstance(raw_unit, str) else ""
                    # Без указания валюты число не является расходом, даже если в выводе есть cost.
                    if amount is not None and unit:
                        if not learn.finite_nonnegative(amount):
                            raise learn.LearnError("некорректная сумма в отчёте запуска")
                        args.cost = float(amount)
                        if args.currency and args.currency.upper() != unit:
                            raise learn.LearnError("валюта расходится с отчётом запуска")
                        args.currency = unit
                if args.minutes is None and run.get("duration_sec") is not None:
                    duration = run["duration_sec"]
                    if not learn.finite_nonnegative(duration):
                        raise learn.LearnError("некорректная продолжительность запуска")
                    args.minutes = round(duration / 60, 1)
                # Process completion does not establish acceptance.
            if not args.task_type or not args.route:
                raise learn.LearnError("нужны --type и --route (или --from-run с run.json)")
            if run and run.get("run_id") is not None and not isinstance(run.get("run_id"),str):
                raise learn.LearnError("некорректный идентификатор запуска")
            model = run.get("confirmed_model")
            # Imported copies remain useful for legacy route statistics; specific
            # model evidence requires the canonical local run receipt.
            run_id = run.get("run_id") or ""
            canonical = False
            if run and re.fullmatch(r"[0-9]{8}-[0-9]{6}-[A-Za-z0-9_-]+-[0-9a-f]{12}",run_id):
                try:
                    parent = (HUB / "artifacts" / args.task_id / run_id).resolve()
                    canonical = run_path.resolve() == parent / "run.json"
                except (OSError, ValueError): pass
            receipt_dimensions = all(isinstance(run.get(key),str) and run[key].strip() for key in ("type","route","model","provider"))
            receipt_dimensions = receipt_dimensions and learn.known_identifier(run.get("model")) and learn.known_identifier(run.get("provider"))
            confirmed = (model if canonical and receipt_dimensions and not manual_metrics and learn.known_identifier(model)
                         and run.get("model_evidence") == "worker-response" and run.get("executed") is True
                         and type(run.get("exit")) is int and run["exit"] == 0 else "")
            effort, weight, scope = (run.get(k) for k in ("effort","weight","scope"))
            effort = effort if isinstance(effort,str) and effort in ("none","minimal","low","medium","high","xhigh","max","ultra") else ""
            weight = weight if isinstance(weight,str) and weight in ("light","heavy") else ""
            scope = scope if isinstance(scope,str) and re.fullmatch(r"[0-9a-f]{64}",scope) else ""
            entry = learn.record(args.task_id, args.task_type, args.route, model=args.model,
                                 provider=args.provider, cost=args.cost, currency=args.currency,
                                 accepted=args.accepted, attempts=args.attempts,
                                 minutes=args.minutes, note=args.note,
                                 source="delegate-run" if run else "manual",
                                 run_id=run.get("run_id") or "", confirmed_model=confirmed,
                                 effort=effort, weight=weight, scope=scope, evidence_checked=bool(run))
            print(json.dumps(entry, ensure_ascii=False))
            return 0

        _, meta, body = _read(args.task_id)
        task_type, type_source = resolve_task_type(meta, body, args.task_type)
        level = meta.get("level") or "UNKNOWN"
        if args.command == "intake":
            decision = None
            if task_type:
                try:
                    decision = route_tool.decide(task_type, level)
                except route_tool.RoutesError as error:
                    decision = {"allow": False, "reason": str(error)}
            rows = questions(meta, body, task_type=task_type, level=level, decision=decision,
                             task_type_source=type_source)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            elif not rows:
                print(f"{args.task_id}: блокирующих вопросов нет, постановка полная.")
            else:
                print(f"{args.task_id}: вопросов — {len(rows)}")
                for index, item in enumerate(rows, 1):
                    print(f"{index}. {item['question']}")
                    print(f"   Рекомендую: {item['recommend']}")
                    print(f"   Почему: {item['why']}")
            return 0

        result = build_brief(args.task_id, task_type=args.task_type, level=args.level,
                             money=args.money, skills_limit=args.skills,
                             include_economy=not args.no_economy, effort=args.effort,
                             effort_reason=args.effort_reason)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(render_brief(result))
        return 0 if result["ready"] else 3
    except (route_tool.RoutesError, skills_tool.SkillError, learn.LearnError,
            economy_tool.EconomyError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 3


if __name__ == "__main__":
    sys.exit(main())
