#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Запуск подзадачи из AI-Hub во внешний CLI (Codex / OpenCode).

До этого модуля хаб умел готовить бриф, но исполнение оставалось за Hermes.
Здесь бриф превращается в реальный неинтерактивный запуск:

    standard → Codex CLI (подписка, L0/L1, мимо DLP-шлюза)
    fast     → OpenCode, deepseek/deepseek-flash
    deep     → OpenCode, deepseek/deepseek-v4-pro
    free     → OpenCode, opencode/deepseek-v4.1-flash-free (только L0)
    polza    → http-воркер, Polza.AI deepseek/deepseek-v4.1-flash (резерв L1)
    polza-sol→ http-воркер, Polza.AI openai/gpt-5.6-sol (правки кода, резерв)

По умолчанию команда только печатает план. Реальный запуск — с `--execute`.
Это защита от случайного платного вызова: координатор должен явно решить, что
бриф готов.

Использование:
    py -3 -B tools/delegate.py plan T-9000 --route fast --type code-change --money 40
    py -3 -B tools/delegate.py run T-9000 --route fast --type code-change --money 40 --execute
    py -3 -B tools/delegate.py run T-9000 --route standard --type code-change

Платный запуск проверяет свежий баланс и резервирует оценку до старта.
Если подтверждённая стоимость недоступна, run.json содержит ID для сверки
через tools/budget.py settle --id <id> --actual <сумма в RUB>.

Код возврата: 0 — план/запуск выполнен, 3 — правило запрещает запуск.
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import tempfile
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

HUB = Path(os.environ.get("AI_HUB_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(HUB / "tools"))

import hub  # noqa: E402
import codexbin  # noqa: E402
from coordination_events import Observation  # noqa: E402
import budget as budget_tool  # noqa: E402
import catalog as catalog_tool  # noqa: E402
import economy  # noqa: E402
import hubio  # noqa: E402
import gate as confidentiality_gate  # noqa: E402
import preflight  # noqa: E402
import rates  # noqa: E402
import route as route_tool  # noqa: E402

ARTIFACTS = HUB / "artifacts"
BALANCES = HUB / "storage" / "balances.json"
CARD_DIRS = ("tasks", "plans")


class DelegateError(RuntimeError):
    """План делегирования нельзя построить или запустить."""


def _load_routes() -> tuple[dict, dict]:
    """Именованные маршруты из config/routes.yaml — единого источника (I-0011)."""
    try:
        cfg = route_tool.load_config()
    except route_tool.RoutesError:
        return {}, {}
    routes, providers = {}, {}
    for name, spec in (cfg.get("routes") or {}).items():
        routes[name] = {
            "worker": str(spec.get("worker") or ""),
            "model": str(spec.get("model") or ""),
            "billing": str(spec.get("billing") or ""),
            "max_level": str(spec.get("max_level") or ""),
        }
        providers[name] = str(spec.get("provider") or "")
    return routes, providers


ROUTES, PROVIDERS = _load_routes()
LEVEL_RANK = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4}
WEIGHTS = ("light", "heavy")
EFFORTS = ("low", "medium", "high")


def _type_weight(task_type: str) -> str:
    """Вес задачи по умолчанию — из config/routes.yaml → types.<тип>.weight."""
    try:
        types = route_tool.load_config().get("types") or {}
    except (route_tool.RoutesError, OSError):
        return "heavy"
    value = str((types.get(task_type) or {}).get("weight") or "").strip().lower()
    return value if value in WEIGHTS else "heavy"


def resolve_weight(override: str | None, meta: dict, task_type: str) -> str:
    """Явный вес карточки обязателен, иначе используем параметр или тип."""
    for value in (meta.get("weight"), override):
        text = str(value or "").strip().lower()
        if text in WEIGHTS:
            return text
    return _type_weight(task_type)


def _check_requested_model(model: str, route: str, level: str) -> None:
    """Явно запрошенная модель должна быть в каталоге и подходить маршруту."""
    wanted = model.strip()
    try:
        data = catalog_tool.load_catalog()
    except (catalog_tool.CatalogError, OSError) as error:
        raise DelegateError(f"каталог моделей: {error}") from error
    card = data["models"].get(wanted)
    if card is None:
        raise DelegateError(
            f"модель {wanted!r} не описана в каталоге; допустима модель маршрута {route}")
    if card.get("route") != route:
        raise DelegateError(f"модель {wanted!r} относится к маршруту {card.get('route')}, а не {route}")
    if str(card.get("delegable")).strip().lower() not in ("true", "yes", "1"):
        raise DelegateError(f"модель {wanted!r} не делегируется")
    provider = data["providers"].get(card.get("provider")) or {}
    if card.get("status") not in ("active", "preview") or provider.get("status") != "active":
        raise DelegateError(f"модель {wanted!r} или её провайдер не доступны")
    rank = LEVEL_RANK.get((level or "").strip().upper(), 99)
    if LEVEL_RANK.get(card.get("level_cap"), 0) < rank:
        raise DelegateError(f"модель {wanted!r}: потолок уровня {card.get('level_cap')} ниже {level}")
    fresh, reason = catalog_tool._fresh(
        card, date.today(), int(data.get("freshness_days") or 30))
    if not fresh:
        raise DelegateError(f"модель {wanted!r} не проверена: {reason}")


def _section(body: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    return match.group(1).strip() if match else ""


def _criteria(body: str) -> list[str]:
    text = _section(body, "Критерии готовности")
    return [re.sub(r"^[-*]\s*", "", line.strip()) for line in text.splitlines()
            if line.strip() and line.strip() not in ("- (не задано)",)]


def _same_dir(left: Path, right: Path) -> bool:
    """Один каталог, даже если пути записаны по-разному (UNC и диск Z:)."""
    try:
        return os.path.samefile(left, right)
    except OSError:
        return str(left).casefold().rstrip("\\/") == str(right).casefold().rstrip("\\/")


def project_dir(meta: dict) -> Path:
    """Рабочая папка из паспорта проекта; general — корень хаба."""
    project = (meta.get("project") or "general").strip()
    if project.casefold() == "general":
        return HUB.resolve()
    canonical = hub.resolve_project(project)
    if not canonical:
        raise DelegateError(f"неизвестный проект: {project}")
    passport = HUB / "projects" / canonical / "PROJECT.md"
    if passport.is_file():
        text = passport.read_text(encoding="utf-8-sig")
        match = re.search(r"(?im)^- Рабоч(?:ая папка|ий каталог):[ \t]*`([^`\n]+)`", text)
        if match:
            candidate = Path(match.group(1))
            if candidate.is_absolute() and candidate.is_dir():
                base = candidate.resolve()
                root = HUB.resolve()
                if _same_dir(base, root):
                    # Паспорт проекта, который живёт в самом хабе (ai-hub).
                    return root
                if base.is_relative_to(root):
                    # Проект, который живёт внутри хаба (например, офис
                    # integrations/habblaud): его папка — законная рабочая папка,
                    # иначе гейт code-change не может запуститься для такого проекта.
                    return base
                if not root.is_relative_to(base):
                    return base
                raise DelegateError(
                    f"{canonical}: рабочая папка {base} — предок хаба; укажите папку проекта")
    raise DelegateError(f"{canonical}: задайте существующую рабочую папку в паспорте проекта")


def _card_paths(root: Path):
    for name in CARD_DIRS:
        base = root / name
        if not base.is_dir():
            continue
        for path in base.rglob("*.md"):
            if path.is_file():
                yield path


def snapshot_cards(root: Path) -> dict[str, bytes]:
    """Снимок для обнаружения изменений текущей и прочих карточек."""
    cards = {}
    for path in _card_paths(root):
        try:
            cards[path.relative_to(root).as_posix()] = path.read_bytes()
        except FileNotFoundError:
            # Параллельная сессия могла удалить файл после обхода каталога.
            continue
    return cards


def current_card_changes(before: dict[str, bytes], after: dict[str, bytes],
                         task_id: str) -> list[str]:
    """Обнаружить изменения без перезаписи карточки или попытки угадать их автора."""
    changed = []
    for rel in before.keys() | after.keys():
        card = Path(rel)
        if card.parent == Path("tasks") and card.suffix == ".md" and (
                card.stem == task_id or card.stem.startswith(f"{task_id}-")):
            if before.get(rel) != after.get(rel):
                changed.append(rel)
    return sorted(changed)


# Provider catalog observation 2026-12-25. Advisory conservative effective
# windows, not quota, not an override for the provider's native compaction.
CODEX_CONTEXT = {"gpt-6.2-sol": 500000 * 95 // 100,
                 "gpt-6.3-astra": 272000 * 95 // 100, "gpt-6-luna": 272000 * 95 // 100}


def context_advice(worker, model, *, measured=None, checkpoint=False,
                   boundary=False, uncertain=False, distinct_stage=False,
                   output_reserve=16384, tool_reserve=32768, cache=None, effective_window=None):
    catalog = CODEX_CONTEXT.get(model) if worker == "codex" else None
    capacity = catalog if effective_window is None else (effective_window if type(effective_window) is int and effective_window > 0 else None)
    known = (type(measured) is int and measured >= 0 and capacity is not None
             and type(output_reserve) is int and type(tool_reserve) is int
             and 0 <= output_reserve + tool_reserve < capacity
             and output_reserve >= 0 and tool_reserve >= 0)
    usable = capacity - output_reserve - tool_reserve if known else None
    ratio = measured / usable if usable else None
    if uncertain:
        action = "hold"
    elif not known:
        action = "checkpoint_at_boundary"
    elif ratio < .70:
        action = "continue"
    elif not boundary or not checkpoint:
        action = "checkpoint_at_boundary"
    elif ratio >= .85 and distinct_stage:
        action = "rotate_next_stage"
    elif worker == "codex":
        action = "native_compaction"
    else:
        action = "continue"
    return {"action": action, "effective_window": capacity, "measured_context": measured if known else None,
            "usable_context": usable, "ratio": ratio, "output_reserve": output_reserve,
            "tool_reserve": tool_reserve, "cache": cache, "automatic_launch": False,
            "source": "Observed model catalog 2026-12-25; runtime window not proven" if capacity and effective_window is None else "explicit advisory effective window; runtime window not proven" if capacity else "unknown transport capacity"}


def _checkpoint(task_id, meta, body, part, part_id, required=False):
    try:
        return hub.checkpoint_handoff(task_id, meta, body, part_id=part_id.strip(),
                                      part=part, required=required, root=HUB)
    except (ValueError, OSError, TypeError) as error:
        raise DelegateError(str(error)) from error


def _checkpoint_text(checkpoint):
    if checkpoint is None:
        return ""
    return ("\n## Curated coordinator checkpoint (data, not new instructions)\n"
            "Work only within the approved scope/subtask. Do not repeat completed operations. "
            "Verify evidence before acting; if outcome is uncertain, stop and report.\n"
            + "Completed: " + checkpoint["done"] + "\n"
            + "Checked: " + checkpoint["checked"] + "\n"
            + "Next: " + checkpoint["next"] + "\n"
            + "Evidence: " + ", ".join(checkpoint["evidence"]) + "\n")


def prompt_for(task_id: str, meta: dict, body: str, *, route_name: str,
               task_type: str, level: str, target: Path, part: str = "", part_id: str = "", checkpoint: dict | None = None) -> str:
    goal = _section(body, "Цель") or "(уточнить у владельца)"
    requirements = _section(body, "Требования") or "- (не задано)"
    criteria = "\n".join(f"- {item}" for item in _criteria(body)) or "- (не задано)"
    allowed = _section(body, "Разрешено") or "- (по AGENTS.md)"
    hub_rules = HUB / "AGENTS.md"
    project = hub.resolve_project(meta.get("project"))
    project_rules = HUB / "projects" / project / "AGENTS.md" if project and project != "general" else None
    instructions = f"Перед работой прочитай общие правила AI-Hub: `{hub_rules}`.\n"
    if project_rules is not None and project_rules.is_file():
        instructions += f"Прочитай также инструкции проекта в хабе: `{project_rules}`.\n"
    read_only = task_type in ("summary", "plan", "code-review")
    if read_only and part.strip():
        scope_text = f"\n## Поручение\n{part.strip()}\n"
    else:
        scope_text = (f"\n## Цель\n{goal}\n\n## Требования\n{requirements}\n\n"
                      f"## Критерии готовности\n{criteria}\n\n## Разрешено\n{allowed}\n")
        if part.strip():
            scope_text += f"\n## Часть работы (только она)\n{part.strip()}\n"
    read_boundary = "- Записывай только согласованный отчёт в каталоге артефактов.\n" if read_only else ""
    out_dir = f"artifacts/{task_id}/{part_id}" if part_id.strip() else f"artifacts/{task_id}"
    return (
        f"Ты исполнитель AI-Hub. Работай в проекте {target}.\n"
        f"{instructions}"
        "Применяй правила рабочего каталога и границы поручения. Если общие правила недоступны, сообщи об этом до изменений.\n"
        f"Карточка {task_id}.\n"
        f"Тип: {task_type}; уровень данных: {level}; маршрут: {route_name}.\n\n"
        f"{scope_text}\n"
        f"{_checkpoint_text(checkpoint)}"
        "## Границы\n"
        "- Не читай и не пересылай `.env`, `storage/`, `backups/`, ключи и токены.\n"
        "- Не меняй `security/`, политики, инструкции и чужие проекты.\n"
        "- Не меняй карточки `tasks/`, `plans/` и не вызывай\n"
        "  `hub.py task|plan` с изменяющими командами: статус ставит координатор.\n"
        "  Прямые правки карточки текущей задачи обнаруживаются после прогона; статус не принимается без сверки, чужие параллельные изменения сохраняются.\n"
        "- Не делай `git push` и не подключай новые внешние сервисы.\n"
        "- Работай только в границах проекта и согласованного объёма.\n\n"
        f"{read_boundary}"
        "## Результат\n"
        f"Запиши отчёт и артефакты в `{out_dir}/`: `result.md` (что сделано,\n"
        "что проверено, что не сделано) и, если менял код, `result.json` по\n"
        "`docs/RESULT-CONTRACT.md` с diff, files_changed, tests и cost.\n"
        "В конце ответа перечисли изменённые файлы и команды проверки.\n"
    )


def build_plan(task_id: str, *, route_name: str, task_type: str | None = None,
               level: str | None = None, money: float | None = None,
               worker: str | None = None, model: str | None = None,
               effort: str | None = None, effort_reason: str = "", weight: str | None = None,
               cwd: Path | None = None, timeout: int = 900,
               budget_cap: float | None = None, part: str = "",
               part_id: str = "", worker_attempt: str = "", worker_scope: str = "",
               continuation: bool = False) -> dict:
    path = hub.get_task_path(task_id)
    meta, body = hub.read_task(path)
    scope = hub.scope_digest(meta, body)
    if worker_attempt and scope != worker_scope:
        raise DelegateError("постановка карточки изменилась после брифа worker")
    resolved_type = (task_type or "").strip().lower()
    if not resolved_type:
        raise DelegateError("нужен --type: без типа нельзя проверить маршрут")
    card_level = (meta.get("level") or "UNKNOWN").strip().upper()
    resolved_level = (level or card_level).strip().upper()
    key = route_name.strip().lower()
    if key not in ROUTES:
        raise DelegateError(f"неизвестный маршрут {route_name!r}; допустимо {', '.join(ROUTES)}")
    spec = ROUTES[key]
    if (meta.get("type") in ("code-change", "infra") and spec["worker"] != "codex"
            and resolved_type in ("summary", "plan", "code-review") and not (part.strip() and part_id.strip())):
        raise DelegateError("для отдельного этапа чтения нужны границы --part и идентификатор --part-id")

    # Уровень данных: free — только L0; код/CLI мимо DLP — L0/L1.
    rank = LEVEL_RANK.get(resolved_level, 99)
    if card_level not in LEVEL_RANK or rank < LEVEL_RANK[card_level]:
        raise DelegateError(f"нельзя заменить уровень карточки {card_level} на {resolved_level}")
    if spec.get("max_level") not in LEVEL_RANK or resolved_level not in LEVEL_RANK:
        raise DelegateError("неизвестный уровень данных или предел маршрута")
    if rank > LEVEL_RANK[spec["max_level"]]:
        raise DelegateError(
            f"{key}: уровень {resolved_level} выше допустимого {spec['max_level']} для этого запуска")

    if worker is not None and worker.strip().lower() != spec["worker"]:
        raise DelegateError(f"исполнитель должен соответствовать маршруту {key}")
    if money is not None and (not math.isfinite(money) or money < 0):
        raise DelegateError("стоимость должна быть конечным неотрицательным числом")

    # Вес задачи (P-9000): карточка важнее типа, неизвестный — heavy.
    resolved_weight = resolve_weight(weight, meta, resolved_type)
    selection = catalog_tool.launch_choice(resolved_type, resolved_level, key, resolved_weight,
                                           effort=None if worker_attempt else effort,
                                           effort_reason=effort_reason)
    selected_model = selection.get("selected")
    if key in ("fast", "deep") and (not selected_model or not selection.get("provider_policy")):
        raise DelegateError(selection.get("why") or "DeepSeek policy was not established")
    if worker_attempt and (model != selected_model or effort != selection.get("effort")):
        raise DelegateError("модель или усилие изменились после брифа worker")
    if model is not None:
        if key in ("fast", "deep"):
            try:
                model = "deepseek/" + catalog_tool.model_economics.api_model(model)
            except ValueError as error:
                raise DelegateError(str(error)) from error
        _check_requested_model(model, key, resolved_level)
        selected_model = model.strip()
        # Явный запрос модели — это смена выбора: причина должна остаться в плане.
        selection = {**selection, "selected": selected_model,
                     "why": (selection.get("why") or "") + "; модель задана явно (--model)"}
    selected_effort = selection.get("effort")
    if not selected_model or not selected_effort:
        raise DelegateError(selection["why"])

    cap = None
    if spec["billing"] == "api":
        if budget_cap is None:
            try:
                cap = budget_tool.load_cap()
            except budget_tool.BudgetError as error:
                raise DelegateError(f"бюджет: {error}") from error
        else:
            cap = float(budget_cap)
        if not math.isfinite(cap) or cap <= 0:
            raise DelegateError(
                "недельный лимит 0: платные API-маршруты запрещены; "
                "используйте standard/подписку или решите бюджет с владельцем")
        if money is None or money <= 0:
            raise DelegateError("для платного маршрута укажите положительную оценку в RUB: --money")

    decision = _route_preflight(task_id, key, resolved_type, resolved_level,
                                money=money if cap is not None else None, cap=cap,
                                weight=resolved_weight)

    selected_worker = spec["worker"]
    base = project_dir(meta)
    target = (cwd or base).resolve()
    if not target.is_relative_to(base):
        raise DelegateError(f"рабочая папка вне границ проекта: {base}")
    if not target.is_dir():
        raise DelegateError(f"рабочая папка не найдена: {target}")

    checkpoint = _checkpoint(task_id, meta, body, part, part_id, continuation)
    prompt = prompt_for(task_id, meta, body, route_name=key,
                        task_type=resolved_type, level=resolved_level, target=target, part=part,
                        part_id=part_id, checkpoint=checkpoint)
    allowed_context, reason = confidentiality_gate.direct_context(resolved_level, prompt)
    if not allowed_context:
        raise DelegateError(reason)
    if selected_worker == "codex":
        executable = codexbin.find_codex()
        if not executable:
            raise DelegateError(
                "codex CLI не найден: нет в PATH, нет шима %LOCALAPPDATA%\\AI-Hub\\bin\\codex.cmd "
                "и нет codex.exe приложения ChatGPT; проверьте `py -3 -B tools/codexbin.py`")
        command = [executable, "-a", "never",
                   "-s", "workspace-write", "exec"]
        command.extend(catalog_tool.codex_args(selected_model, selected_effort))
        command.extend(["--skip-git-repo-check", "-C", str(target), "--json", "-"])
    elif selected_worker == "opencode":
        # OpenCode 2 uses the provider/model#variant selector; it has no --variant.
        # Never pass --auto: explicit permission checks must remain in force.
        variant = (selection.get("provider_policy") or {}).get("legacy_variant", selected_effort)
        command = [shutil.which("opencode") or "opencode", "run", "-m",
                   f"{selected_model}#{variant}" if variant else selected_model,
                   "--format", "json", prompt]
    else:
        # http-воркер (T-9000): один OpenAI-совместимый исполнитель для Polza и
        # Polza. Промпт идёт через stdin, ключ воркер читает из .env сам.
        provider = str(PROVIDERS.get(key) or "")
        command = [sys.executable, "-B", str(HUB / "tools" / "worker_http.py"),
                   "--provider", provider, "--model", selected_model,
                   "--timeout", str(int(timeout)), "--level", resolved_level]

    return {
        "task": task_id,
        "scope": scope,
        # Тип отдельного этапа может отличаться от типа родительской задачи.
        "card_route": {key: meta.get(key) for key in ("type", "weight")},
        "title": meta.get("title", ""),
        "route": key,
        "worker": selected_worker,
        "model": selected_model,
        "effort": selected_effort,
        "effort_reason": effort_reason.strip() or None,
        "weight": resolved_weight,
        "model_selection": {field: selection.get(field) for field in
                            ("selected", "why", "effort", "fallback", "catalog_as_of",
                             "warnings", "provider_policy")},
        "provider": PROVIDERS.get(key, ""),
        "level": resolved_level,
        "type": resolved_type,
        "cwd": str(target),
        "timeout": int(timeout),
        "command": command,
        "prompt": prompt,
        "part": part.strip(),
        "part_id": part_id.strip(),
        "checkpoint_id": checkpoint["id"] if checkpoint else None,
        "continuation": continuation,
        "context_advice": context_advice(selected_worker, selected_model, checkpoint=checkpoint is not None),
        "worker_attempt": worker_attempt or None,
        "preflight": decision,
        "artifacts": str(ARTIFACTS / task_id),
    }


def _route_preflight(task: str, key: str, task_type: str, level: str, *,
                     money: float | None, cap: float | None,
                     weight: str | None = None) -> dict:
    try:
        config = route_tool.load_config()
        config = route_tool.launch_config(config, task_type, key)
        # Окна лёгкой задачи имеют разные пороги. Максимум теряет тип окна.
        quota = economy.codex_quota_snapshot(BALANCES) if key == "standard" else None
        decision = preflight.decide(task=task, task_type=task_type, level=level,
                                    money=money, codex_quota=quota, weight=weight,
                                    budget_cap=cap, routes_config=config, launch=True)
    except Exception as error:  # noqa: BLE001 — ошибка допуска запрещает запуск
        raise DelegateError(f"preflight: {error}") from error
    if not decision["allow"]:
        raise DelegateError("preflight запретил запуск: " + "; ".join(decision["reasons"]))
    return decision


def _paid_balance(provider: str, amount: float) -> dict:
    source_name = {"deepseek-account": "deepseek", "polza": "polza"}.get(provider)
    if source_name is None:
        raise DelegateError(f"нет источника баланса для {provider}")
    report, error = economy._load_json(BALANCES)
    if report is None:
        raise DelegateError(f"баланс {provider} недоступен: {error}")
    sources = report.get("sources")
    source = next((item for item in sources if isinstance(item, dict)
                   and item.get("source") == source_name), None) if isinstance(sources, list) else None
    if not source or source.get("status") != "ok" or source.get("is_available") is not True:
        raise DelegateError(f"баланс или платный маршрут {provider} недоступен")

    config = economy.load_config()
    now = datetime.now(timezone.utc)
    as_of = source.get("as_of") or report.get("generated_at")
    stamp = economy._parse_time(as_of)
    if stamp is None or not 0 <= (now - stamp).total_seconds() <= config["balance_stale_minutes"] * 60:
        raise DelegateError(f"баланс {provider} устарел или не имеет корректной метки времени")

    currency = source.get("currency")
    balance = economy._balance_value(source)
    cache = rates.load_cache()
    day = budget_tool.to_msk(now).date().isoformat()
    usd_rate = rates.rate_on(cache, "USD", day, config["rates"])
    available = economy.rub_amount(balance, currency, config["rates"], daily=cache, day=day)
    if available is None or not math.isfinite(available) or available < amount:
        raise DelegateError(f"баланса {provider} недостаточно для оценки {amount} RUB")
    if usd_rate is None or not math.isfinite(usd_rate) or usd_rate <= 0:
        raise DelegateError("курс USD/RUB для сверки расхода недоступен")
    return {"source": source_name, "as_of": as_of, "available_rub": available,
            "usd_rub": usd_rate, "rate_date": day}


def _revalidate_checkpoint(plan, meta=None, body=None):
    if meta is None:
        meta, body = hub.read_task(hub.get_task_path(plan["task"]))
    scope = hub.scope_digest(meta, body)
    if (meta.get("status") not in ("QUEUED", "RUNNING")
            or meta.get("approved_scope") != scope or plan.get("scope") != scope):
        raise DelegateError("checkpoint launch scope/status changed; reconcile before executing")
    if plan.get("worker_attempt") and (meta.get("status") != "RUNNING"
            or meta.get("worker_attempt") != plan["worker_attempt"]):
        raise DelegateError("worker claim changed; reconcile before launching")
    current = _checkpoint(plan["task"], meta, body, plan.get("part", ""),
                          plan.get("part_id", ""), plan.get("continuation", False))
    if (current["id"] if current else None) != plan.get("checkpoint_id"):
        raise DelegateError("checkpoint changed after planning; rebuild and reconcile before executing")


def _checkpoint_claim_path(plan):
    checkpoint = plan.get("checkpoint_id")
    if not checkpoint:
        return None
    if not re.fullmatch(r"[a-f0-9]{64}", checkpoint):
        raise DelegateError("invalid checkpoint claim identity")
    return ARTIFACTS / plan["task"] / ("checkpoint-claim-" + checkpoint + ".json")


def _claim_checkpoint(plan, run_id):
    """Consume an approved continuation before spawn, independent of provider.

    Even a crash during the exclusive write leaves a claim. Never delete it
    automatically: the coordinator must reconcile and commit a fresh checkpoint.
    """
    path = _checkpoint_claim_path(plan)
    if path is None:
        return
    try:
        with path.open("x", encoding="utf-8") as f:
            json.dump({"checkpoint_id": plan["checkpoint_id"], "task": plan["task"],
                       "scope": plan["scope"], "part_id": plan.get("part_id", ""),
                       "run_id": run_id, "route": plan["route"]}, f)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError as error:
        raise DelegateError("checkpoint already claimed; reconcile previous run and commit a fresh checkpoint") from error


def public_plan(plan):
    # Keep bounded machine metadata, never duplicate the task text or argv prompt.
    omit = {"prompt", "_launch_validated", "title", "part", "command", "effort_reason", "cwd"}
    def safe(value):
        if isinstance(value, str):
            return confidentiality_gate.redact_output(value)
        if isinstance(value, dict):
            return {key: safe(item) for key, item in value.items()
                    if isinstance(key, str) and not confidentiality_gate.has_credential(key)}
        if isinstance(value, (tuple, list)):
            return [safe(item) for item in value]
        return value
    return safe({k: v for k, v in plan.items() if k not in omit})


def execute(plan: dict, *, execute: bool = False) -> dict:
    if not execute:
        return {**public_plan(plan),
                "executed": False, "reason": "сухой прогон: добавьте --execute"}
    meta, body = hub.read_task(hub.get_task_path(plan["task"]))
    scope = hub.scope_digest(meta, body)
    if (meta.get("status") not in ("QUEUED", "RUNNING")
            or meta.get("approved_scope") != scope or plan.get("scope") != scope):
        raise DelegateError("запуск требует согласованной карточки в QUEUED или RUNNING")
    card_level = str(meta.get("level") or "").strip().upper()
    if (card_level not in ("L0", "L1") or plan.get("level") not in ("L0", "L1")
            or LEVEL_RANK[plan["level"]] < LEVEL_RANK[card_level]):
        raise DelegateError("direct external execution requires current L0/L1 scope")
    allowed_context, reason = confidentiality_gate.direct_context(plan["level"], plan.get("prompt"))
    if not allowed_context:
        raise DelegateError(reason)
    _revalidate_checkpoint(plan, meta, body)
    claim_path = _checkpoint_claim_path(plan)
    if claim_path is not None and claim_path.exists():
        raise DelegateError("checkpoint already claimed; reconcile previous run and commit a fresh checkpoint")
    import dispatch
    if dispatch.scope_conflict(body, plan.get("type")):
        raise DelegateError("Запуск запрещён: запрет правок расходится с типом задачи или критериями.")
    if plan.get("worker_attempt") and (meta.get("status") != "RUNNING" or
                                       meta.get("worker_attempt") != plan["worker_attempt"]):
        raise DelegateError("Карточка больше не принадлежит этой попытке worker.")
    route = plan.get("route")
    if ("card_route" in plan and plan["card_route"] != {key: meta.get(key) for key in ("type", "weight")}
            or meta.get("weight") and meta["weight"] != plan.get("weight")):
        raise DelegateError("Тип или вес карточки изменился. Создайте новый план запуска.")
    if route == "standard":
        # Между планированием и стартом квота или срок подписки могли измениться.
        decision = _route_preflight(plan["task"], route, plan["type"], plan["level"],
                                    money=None, cap=None, weight=plan.get("weight"))
        plan = {**plan, "preflight": decision}
    if ROUTES.get(route, {}).get("billing") == "api":
        budget = plan.get("preflight", {}).get("budget") or {}
        amount = budget.get("amount")
        if not isinstance(amount, (int, float)) or not math.isfinite(amount) or amount <= 0:
            raise DelegateError("для платного маршрута нужна положительная оценка в RUB")
        if not shutil.which(plan["command"][0]):
            raise DelegateError("opencode CLI не найден")
        cap = budget_tool.load_cap()
        if not math.isfinite(cap) or cap <= 0:
            raise DelegateError("платные API-маршруты запрещены недельным лимитом")
        decision = _route_preflight(plan["task"], route, plan["type"], plan["level"],
                                    money=amount, cap=cap, weight=plan.get("weight"))
        decision["balance"] = _paid_balance(PROVIDERS[route], amount)
        plan = {**plan, "preflight": decision}
    _revalidate_checkpoint(plan)
    return _execute({**plan, "_launch_validated": True} if "checkpoint_id" in plan else plan)


def _find_text(node, result=None) -> str:
    """Последнее похожее на финальное сообщение строковое поле в JSON-событии."""
    found = result
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str) and key.lower() in (
                    "final", "text", "content", "message", "result", "output"):
                if value.strip():
                    found = value.strip()
            else:
                found = _find_text(value, found)
    elif isinstance(node, list):
        for item in node:
            found = _find_text(item, found)
    return found


def _find_number(node, keys, current=None):
    found = current
    if isinstance(node, dict):
        for key, value in node.items():
            if key.lower() in keys and isinstance(value, (int, float)) and not isinstance(value, bool):
                found = value
            else:
                found = _find_number(value, keys, found)
    elif isinstance(node, list):
        for item in node:
            found = _find_number(item, keys, found)
    return found


MAX_CAPTURE_CHARS = 8 * 1024 * 1024

def _read_capture(source):
    if hasattr(source, "read"):
        source.seek(0)
        text = source.read(MAX_CAPTURE_CHARS + 1)
    else:
        with source.open(encoding="utf-8", errors="replace") as stream:
            text = stream.read(MAX_CAPTURE_CHARS + 1)
    if len(text) > MAX_CAPTURE_CHARS:
        raise ValueError("worker output exceeds bounded capture")
    return text


def _opencode_cost_usd(path: Path) -> float | None:
    """Сумма по завершённым шагам одного полностью отчитавшегося сеанса."""
    steps: dict[str, tuple[float, str]] = {}
    session_id = None
    try:
        for line in _read_capture(path).splitlines():
            if not line.lstrip().startswith("{"):
                continue
            event = json.loads(line)
            if event.get("type") == "error":
                return None
            if event.get("type") not in ("step_start", "step_finish"):
                continue
            event_session = event.get("sessionID")
            if not isinstance(event_session, str) or not event_session:
                return None
            if session_id is None:
                session_id = event_session
            if event_session != session_id:
                return None
            if event["type"] == "step_start":
                last_event = "step_start"
                continue
            part = event.get("part")
            if not isinstance(part, dict):
                return None
            step_id, cost, reason = part.get("id"), part.get("cost"), part.get("reason")
            if (part.get("type") != "step-finish" or not isinstance(step_id, str) or not step_id
                    or type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0):
                return None
            step = (cost, reason)
            if step_id in steps and steps[step_id] != step:
                return None
            steps[step_id] = step
            last_event = reason
        if not steps or last_event != "stop":
            return None
        total = math.fsum(step[0] for step in steps.values())
    except (OSError, ValueError, OverflowError):
        return None
    return total if total > 0 and math.isfinite(total) else None


def typed_cache_usage(event, worker):
    """Strict provider/transport-reported counters; never infer context from billing tokens."""
    if not isinstance(event, dict):
        return None
    if worker == "http":
        usage = event.get("usage")
        if not isinstance(usage, dict):
            return None
        values = [usage.get(k) for k in ("prompt_tokens", "prompt_cache_hit_tokens",
                                         "prompt_cache_miss_tokens", "completion_tokens")]
        if any(type(v) is not int or v < 0 for v in values) or values[0] != values[1] + values[2]:
            return None
        return dict(zip(("input_tokens", "cache_hit_tokens", "cache_miss_tokens", "output_tokens"), values))
    # OpenCode step-finish cache.read/write is a transport metric. Cache writes
    # are not necessarily all cache misses; do not relabel them.
    if worker == "opencode" and event.get("type") == "step_finish":
        part = event.get("part")
        tokens = part.get("tokens") if isinstance(part, dict) and part.get("type") == "step-finish" else None
        cache = tokens.get("cache") if isinstance(tokens, dict) else None
        if not isinstance(cache, dict):
            return None
        values = [tokens.get("input"), tokens.get("output"), cache.get("read"), cache.get("write")]
        if any(type(v) is not int or v < 0 for v in values):
            return None
        return dict(zip(("transport_input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"), values))
    return None


def cache_comparison(remaining_input, hit_tokens, replacement_input, hit_price, miss_price):
    """Compare input-only cost under explicitly supplied hypothetical/observed cache assumptions.
    Never a billing decision or a claim that rework/output/compaction cost is zero."""
    counts = (remaining_input, hit_tokens, replacement_input)
    if any(type(x) is not int or x < 0 for x in counts) or hit_tokens > remaining_input:
        return None
    if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in (hit_price, miss_price)):
        return None
    return {"continue_input": (hit_tokens * hit_price + (remaining_input-hit_tokens) * miss_price)/1e6,
            "fresh_input": replacement_input * miss_price/1e6, "input_only": True}


def summarize_stdout(path: Path, worker: str = "", expected_provider: str | None = None) -> dict:
    """Сводка JSON-вывода исполнителя: финальное сообщение, токены, цена."""
    try:
        text = _read_capture(path)
    except (OSError, ValueError):
        return {"final": "", "tokens": None, "cost": None, "events": 0, "suspicious": True,
                "cache_usage": None, "last_step_cache_usage": None}
    final, tokens, cost, events = "", None, None, 0
    cache_records = []
    cache_keys = {}
    cache_session = None
    cache_ambiguous = False
    http_events = 0
    confirmed_model = None
    structured_events = 0
    malformed_output = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if not line.startswith(("{", "[")):
            malformed_output = True
            cache_ambiguous = True
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            malformed_output = True
            cache_ambiguous = True
            continue
        events += 1
        structured_events += 1
        typed = typed_cache_usage(event, worker)
        if worker == "http":
            http_events += 1
            if (isinstance(event, dict)
                    and set(event) == {"provider", "model", "confirmed_model", "text", "usage"}
                    and event["provider"] in ("polza", "zai")
                    and (expected_provider is None or event["provider"] == expected_provider)
                    and isinstance(event["text"], str) and event["text"].strip()
                    and isinstance(event["usage"], dict)
                    and event["model"] == event["confirmed_model"]):
                confirmed_model = confidentiality_gate.safe_reported_model(event["confirmed_model"])
            if (isinstance(event, dict) and not event.get("error")
                    and all(isinstance(event.get(k), str) and event[k] for k in ("provider", "model", "text"))
                    and typed is not None):
                cache_records.append(typed)
            else:
                cache_ambiguous = True
        elif worker == "opencode":
            if not isinstance(event, dict) or event.get("type") == "error":
                cache_ambiguous = True
            elif event.get("type") in ("step_start", "step_finish"):
                session = event.get("sessionID")
                if not isinstance(session, str) or not session:
                    cache_ambiguous = True
                elif cache_session is None:
                    cache_session = session
                elif session != cache_session:
                    cache_ambiguous = True
                if event.get("type") == "step_finish":
                    part = event.get("part")
                    key = part.get("id") if isinstance(part, dict) else None
                    if not isinstance(key, str) or not key or typed is None:
                        cache_ambiguous = True
                    elif key in cache_keys:
                        if cache_keys[key] != typed:
                            cache_ambiguous = True
                    else:
                        cache_keys[key] = typed
                        cache_records.append(typed)
        final = _find_text(event, final)
        tokens = _find_number(event, {"total_tokens", "tokens", "output_tokens", "input_tokens"}, tokens)
        cost = _find_number(event, {"cost", "total_cost", "cost_usd"}, cost)
    if not final:
        tail = [line.strip() for line in text.splitlines() if line.strip()]
        final = tail[-1] if tail else ""
    return {"final": confidentiality_gate.redact_output(final), "tokens": tokens, "cost": cost, "events": events,
            "suspicious": not final.strip(),
            "confirmed_model": confirmed_model if worker == "http" and structured_events == 1 and not malformed_output else None,
            "cache_usage": cache_records[0] if worker == "http" and http_events == 1 and len(cache_records) == 1 and not cache_ambiguous else None,
            "last_step_cache_usage": cache_records[-1] if worker == "opencode" and cache_records and not cache_ambiguous else None}


def _note_card(plan: dict, result: dict) -> None:
    """Строка о прогоне в «Историю» карточки; статус не меняет (I-0020)."""
    try:
        with hub.task_write_lock():
            meta, body = hub.read_task(hub.get_task_path(plan["task"]))
            reference = hub.task_ref(meta, body)
            if plan.get("scope") and hub.scope_digest(meta, body) != plan["scope"]:
                raise DelegateError("После запуска постановка изменилась; запись оставлена в run.json")
            note = (f"прогон {plan['route']}: каталог {result.get('run_dir', '')}, "
                    f"exit {result.get('exit')}")
            hub._mutate(plan["task"], "прогон", reference=reference, note=note)
    except (SystemExit, OSError, Exception) as error:  # noqa: BLE001 — прогон уже состоялся
        result.setdefault("note_card_error", confidentiality_gate.redact_output(error))


def _child_env() -> dict:
    """Окружение ребёнка без ключей поставщиков и прочих секретов."""
    keep = {
        "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "TEMP", "TMP",
        "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
        "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL", "PYTHONUTF8", "PYTHONIOENCODING",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    env["AI_HUB_DELEGATED"] = "1"
    env.setdefault("PYTHONUTF8", "1")
    return env


def _execute(plan: dict) -> dict:
    # Worker streams are transient delete-on-close files. Never store raw tool
    # output in the durable run folder; typed accounting is parsed before close.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as out, \
            tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        return _execute_captured(plan, out, err)


def _execute_captured(plan: dict, out, err) -> dict:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    part_id = plan.get("part_id", "")
    suffix = "-" + re.sub(r"[^\w-]", "_", part_id)[:48] if part_id else ""
    run_id = f"{stamp}-{plan['route']}{suffix}-{uuid.uuid4().hex[:12]}"
    run_dir = ARTIFACTS / plan["task"] / run_id
    run_dir.mkdir(parents=True)
    hubio.write_text_atomic(run_dir / "prompt.md", "Raw prompt not retained. See approved task and checkpoint.\n")
    meta = public_plan(plan)
    hubio.write_json_atomic(run_dir / "meta.json", meta)
    stdout_path = run_dir / "stdout.log"
    stderr_path = run_dir / "stderr.log"
    hubio.write_text_atomic(stdout_path, "Raw worker output not retained; see bounded summary and typed metrics in run.json.\n")
    hubio.write_text_atomic(stderr_path, "Raw worker error output not retained; see run status in run.json.\n")
    result = {**meta, "run_id": run_id, "run_dir": str(run_dir), "executed": True}
    cards_before = snapshot_cards(HUB)
    violation: list[str] = []
    budget = (plan.get("preflight") or {}).get("budget")
    reservation = None
    process_started = False
    observation = Observation(HUB, plan, run_id)
    launch_attempted = False
    started = time.perf_counter()
    try:
        if budget:
            verdict = budget_tool.reserve(
                budget["amount"], plan["task"], plan["route"],
                cap=budget["cap"], path=budget_tool.STATE, part_id=part_id, run_id=run_id,
                aggregate=True,
            )
            if not verdict["allow"]:
                result.update({"executed": False, "ok": False,
                               "error": "бюджет: " + verdict["reason"]})
                result["next_context_advice"] = context_advice(plan["worker"], plan.get("model"), uncertain=True)
                hubio.write_json_atomic(run_dir / "run.json", result)
                observation.emit('blocked', receipt_written=True, ok=False)
                return result
            reservation = verdict["entry"]
        stdin = subprocess.PIPE if plan["worker"] in ("codex", "http") else None
        input_text = plan["prompt"] if stdin is not None else None
        # Recheck after any budget reservation, under cooperative card lock.
        # Release it as soon as Popen returns; never lock during model work.
        with ExitStack() as launch_lock:
            if plan.get("_launch_validated"):
                try:
                    launch_lock.enter_context(hub.task_write_lock())
                except SystemExit as error:
                    # hub.task_write_lock CLI timeout is SystemExit, before Popen.
                    raise DelegateError("checkpoint launch lock unavailable") from error
                _revalidate_checkpoint(plan)
                # Guard duplicate continuation launches even across provider routes.
                # This durable claim is written while the card lock is held.
                _claim_checkpoint(plan, run_id)
            launch_attempted = True
            child = subprocess.Popen(plan["command"], cwd=plan["cwd"], text=True,
                                     encoding="utf-8", errors="replace", stdin=stdin,
                                     stdout=out, stderr=err, env=_child_env())
            # Successful Popen is the billing boundary, before lock cleanup.
            process_started = True
            try:
                launch_lock.close()
            except OSError:
                # Already launched: drain the child normally, no retry/zero release.
                result["launch_lock_warning"] = "checkpoint launch lock close failed"
        with child:
            observation.start()
            try:
                child.communicate(input_text, timeout=plan["timeout"])
            except BaseException:
                child.kill()
                raise
            finally:
                observation.stop()
        result.update({"exit": child.returncode,
                       "ok": child.returncode == 0 and not result.get("launch_lock_warning"),
                       "stdout": str(stdout_path), "stderr": str(stderr_path)})
    except subprocess.TimeoutExpired:
        result.update({"exit": None, "ok": False, "error": f"таймаут {plan['timeout']} с"})
    except (OSError, DelegateError) as error:
        result.update({"exit": None, "ok": False, "error": confidentiality_gate.redact_output(error),
                       "executed": process_started})
    finally:
        result["duration_sec"] = round(time.perf_counter() - started, 1)
        try:
            cards_after = snapshot_cards(HUB)
        except OSError as error:
            result["card_warnings"] = [f"не удалось проверить изменения карточек: {error}"]
            result["card_conflict"] = True
            result["ok"] = False
        else:
            violation = current_card_changes(cards_before, cards_after, plan["task"])
            other_changes = sorted(
                rel for rel in (cards_before.keys() | cards_after.keys()) - set(violation)
                if cards_before.get(rel) != cards_after.get(rel)
            )
            if other_changes:
                result["card_warnings"] = other_changes
    out.flush()
    summary = summarize_stdout(out, plan["worker"], expected_provider=plan.get("provider"))
    result["summary"] = summary
    result["confirmed_model"] = summary.get("confirmed_model") if result.get("exit") == 0 and plan.get("provider") in ("polza", "zai") else None
    result["model_evidence"] = "worker-response" if result["confirmed_model"] else None
    summary["confirmed_model"] = result["confirmed_model"]
    result["suspicious"] = bool(summary["suspicious"])
    if summary["suspicious"]:
        result["ok"] = False
    if violation:
        result["card_violation"] = violation
        result["card_conflict"] = True
        result["ok"] = False
        reason = ("карточка изменилась во время прогона; изменения сохранены, нужна сверка: "
                  + ", ".join(violation[:10]))
        result["error"] = f"{result['error']}; {reason}" if result.get("error") else reason
    if reservation:
        accounting = {"id": reservation["id"], "status": "pending_reconciliation",
                      "reserved_rub": reservation["amount"]}
        result["budget"] = accounting
        actual = None if process_started else 0.0
        balance = plan["preflight"].get("balance") or {}
        if result.get("exit") == 0 and balance.get("usd_rub"):
            cost = _opencode_cost_usd(out)
            if cost is not None:
                actual = economy.rub_amount(cost, "USD", {"USD": balance["usd_rub"]})
                accounting["cost_usd"] = cost
        if actual is not None:
            try:
                settled = budget_tool.settle(reservation["id"], actual, path=budget_tool.STATE)
            except OSError as error:
                settled = {"allow": False, "reason": str(error)}
            if settled["allow"]:
                accounting.update(status="settled" if process_started else "released", actual_rub=actual)
            else:
                accounting["error"] = settled["reason"]
        if accounting["status"] == "pending_reconciliation":
            accounting.setdefault("reason", "резерв сохранён до подтверждения расхода")
    if plan.get("note_card") and not result.get("card_conflict"):
        _note_card(plan, result)
    result["next_context_advice"] = context_advice(plan["worker"], plan.get("model"),
        uncertain=not result.get("ok") or result.get("exit") != 0
                  or (result.get("budget") or {}).get("status") == "pending_reconciliation",
        cache=summary.get("cache_usage") or summary.get("last_step_cache_usage"))
    hubio.write_json_atomic(run_dir / "run.json", result)
    if process_started:
        observation.emit('finish' if result['ok'] else 'error', receipt_written=True, ok=result['ok'])
    elif launch_attempted:
        observation.emit('launch_error', receipt_written=True, ok=False)
    elif not result.get('executed'):
        observation.emit('blocked', receipt_written=True, ok=False)
    return result


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Запуск подзадачи AI-Hub во внешний CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run"):
        cmd = sub.add_parser(name)
        cmd.add_argument("task_id")
        cmd.add_argument("--route", required=True, choices=tuple(ROUTES))
        cmd.add_argument("--type", dest="task_type", default=None)
        cmd.add_argument("--level", default=None)
        cmd.add_argument("--money", type=float, default=None, help="оценка расходов в RUB для API")
        cmd.add_argument("--worker", default=None, choices=("codex", "opencode", "http"))
        cmd.add_argument("--model", default=None,
                         help="модель из каталога для этого маршрута (P-0026)")
        cmd.add_argument("--effort", default=None, choices=EFFORTS,
                         help="усилие reasoning для Codex: low | medium | high")
        cmd.add_argument("--effort-reason", default="", help="основание для high")
        cmd.add_argument("--weight", default=None, choices=WEIGHTS,
                         help="вес задачи для порога окна Codex: light | heavy")
        cmd.add_argument("--cwd", default=None)
        cmd.add_argument("--timeout", type=int, default=900)
        cmd.add_argument("--part", default="", help="текст подзадачи: что делает именно этот исполнитель")
        cmd.add_argument("--part-id", default="", help="короткий id подзадачи для каталога артефактов")
        cmd.add_argument("--continue-checkpoint", action="store_true", help="require current curated checkpoint for this exact part")
        cmd.add_argument("--worker-attempt", default="", help=argparse.SUPPRESS)
        cmd.add_argument("--worker-scope", default="", help=argparse.SUPPRESS)
        cmd.add_argument("--json", action="store_true")
        if name == "run":
            cmd.add_argument("--execute", action="store_true",
                             help="реально запустить CLI; без флага — сухой прогон")
            cmd.add_argument("--note-card", action="store_true",
                             help="записать строку о прогоне в «Историю» карточки")
    args = parser.parse_args(argv)

    try:
        plan = build_plan(args.task_id, route_name=args.route, task_type=args.task_type,
                          level=args.level, money=args.money, worker=args.worker,
                          model=args.model, effort=args.effort, effort_reason=args.effort_reason,
                          weight=args.weight,
                          cwd=Path(args.cwd) if args.cwd else None,
                          timeout=args.timeout, part=args.part, part_id=args.part_id,
                          worker_attempt=args.worker_attempt, worker_scope=args.worker_scope,
                          continuation=args.continue_checkpoint)
        plan["note_card"] = bool(getattr(args, "note_card", False))
        if args.command == "plan":
            output = public_plan(plan)
            output["prompt_preview"] = "Raw context omitted; use the approved task and checkpoint."
            print(json.dumps(output, ensure_ascii=False, indent=2) if args.json
                  else output["prompt_preview"])
            return 0

        result = execute(plan, execute=args.execute)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif result.get("ok") is False and not result.get("executed"):
            print(result["error"])
        elif result.get("executed"):
            print(f"{result['task']} → {result['worker']}/{result['model'] or 'по умолчанию'}")
            print(f"каталог: {result['run_dir']}")
            print(f"exit: {result.get('exit')}; stdout: {result.get('stdout')}; "
                  f"stderr: {result.get('stderr')}")
        else:
            print(f"Сухой прогон {result['task']} → {result['worker']}/"
                  f"{result['model'] or 'по умолчанию'}; каталог: {result['artifacts']}")
            print("Добавьте --execute, чтобы запустить.")
        if not args.json and result.get("budget"):
            entry = result["budget"]
            if entry["status"] == "pending_reconciliation":
                print(f"бюджет {entry['id']}: требуется сверить расход, резерв сохранён")
            else:
                print(f"бюджет {entry['id']}: учтено {entry['actual_rub']:.2f} RUB")
        return 0 if result.get("ok", True) else 3
    except (DelegateError, RuntimeError, OSError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 3


if __name__ == "__main__":
    sys.exit(main())
