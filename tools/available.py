#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Что доступно прямо сейчас: провайдеры, подписки и маршруты (P-9000, T-9000).

Отвечает на вопрос «чем хаб может работать в эту минуту» без сети и без чтения
секретов: статусы из config/providers.yaml, наличие ключей в .env (проверяются
только имена переменных), срок подписки Codex из config/routes.yaml, окно Codex
из storage/balances.json и локальные CLI (codex, opencode).

Маршрут из config/routes.yaml описывает, кто исполняет; доступность описывает,
возможен ли он сейчас. Решение о замене маршрута принимает координатор (brief),
модуль только объясняет причину и предлагает действие.

Важное правило: модуль ничего не утверждает сам. Провайдер, которого нет в
`approved_providers`, для L1 остаётся недоступным — это решение владельца.

Использование:
    py -3 -B tools/available.py            # провайдеры и маршруты
    py -3 -B tools/available.py --json     # машинный вывод (панель, brief)
    py -3 -B tools/available.py --level L0 # проверка для другого уровня
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))

import catalog  # noqa: E402  — минимальный YAML-разбор, без PyYAML
import route as route_tool  # noqa: E402

PROVIDERS = HUB / "config" / "providers.yaml"
ROUTES = HUB / "config" / "routes.yaml"
ENV_FILE = HUB / ".env"
BALANCES = HUB / "storage" / "balances.json"

LEVEL_RANK = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4}
SCHEMA = 1

# Провайдер -> переменные окружения, любой из которых даёт доступ. Значания
# переменных модуль не читает: ему достаточно факта «ключ вписан».
PROVIDER_KEYS = {
    "deepseek-account": ("DEEPSEEK_API_KEY",),
    "polza": ("POLZA_API_KEY",),
    "zai": ("ZAI_PLAN_API_KEY", "ZAI_API_KEY"),
    "openai-api": ("OPENAI_API_KEY", "OPENAI_ADMIN_KEY"),
}

# Провайдер -> имена CLI в PATH (порядок не важен).
PROVIDER_CLI = {
    "openai-codex": ("codex",),
    "opencode": ("opencode",),
}


def read_env_names(path: Path = ENV_FILE) -> set[str]:
    """Имена непустых переменных из .env. Значения не покидают функцию."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError:
        return set()
    names: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        value = value.strip().strip('"').strip("'")
        if name and value:
            names.add(name)
    return names


def _default_cli(name: str) -> bool:
    """Есть ли CLI: для Codex — через шим AI-Hub."""
    if name == "codex":
        try:
            import codexbin
            return codexbin.find_codex() is not None
        except Exception:  # noqa: BLE001 — доступность не должна падать
            pass
    return shutil.which(name) is not None


def provider_entry(name: str, spec: dict, *, env: set[str],
                   cli=_default_cli, codex: dict | None = None,
                   today: date | None = None) -> dict:
    """Доступность одного провайдера: статус, ключ/CLI, подписка и окно."""
    entry = {
        "name": name,
        "kind": (spec.get("kind") or "").strip() or None,
        "billing": (spec.get("billing") or "").strip() or None,
        "level_cap": (spec.get("level_cap") or "").strip() or None,
        "status": (spec.get("status") or "").strip() or None,
        "checked_at": spec.get("checked_at"),
        "available": False,
        "reason": "",
        "action": "",
    }
    status = entry["status"] or ""
    if status != "active":
        entry["reason"] = f"статус «{status or 'не задан'}»"
        entry["action"] = ("проверить доступ у провайдера и поставить status: active"
                           if status != "pending-verification"
                           else "владелец подтверждает доступ, лимиты и уровень")
        return entry

    kind = entry["kind"] or ""
    if kind in ("api", "aggregator"):
        wanted = PROVIDER_KEYS.get(name, ())
        present = [item for item in wanted if item in env]
        if wanted and not present:
            entry["reason"] = "нет ключа " + " / ".join(wanted) + " в .env"
            entry["action"] = "вписать ключ в .env (модуль значения не читает)"
            return entry
        entry["key"] = present[0] if present else None
        entry["available"] = True
        entry["reason"] = f"ключ {present[0]} на месте" if present else "ключ не требуется"
        entry["action"] = "наличие ключа/статуса подтверждено; отдельно проверить маршрут"
        return entry

    if kind == "cli":
        if name == "openai-codex":
            state = codex or {}
            sub = state.get("subscription") or {}
            if sub.get("error"):
                entry["reason"] = sub["error"]
                entry["action"] = "сверить подтверждённую дату оплаты Codex"
                return entry
            if sub.get("expired"):
                entry["reason"] = f"подписка Codex истекла {sub.get('paid_until')}"
                entry["action"] = "продлить подписку или перевести правки кода на другой маршрут"
                return entry
            if state.get("blocked"):
                entry["reason"] = f"окно Codex занято {state.get('used_percent'):g}%"
                entry["action"] = "дождаться сброса окна или взять fallback"
                return entry
            if not cli("codex"):
                entry["reason"] = "Codex CLI не найден"
                entry["action"] = "установить ChatGPT/Codex CLI или взять fallback"
                return entry
            entry["available"] = True
            until = sub.get("paid_until")
            left = sub.get("days_left")
            entry["reason"] = (f"подписка до {until} (осталось {left} дн.)"
                               if until and isinstance(left, int) else "подписка активна")
            entry["action"] = "маршрут standard доступен"
            return entry
        if name == "opencode":
            entry["available"] = bool(cli("opencode"))
            entry["reason"] = ("бесплатный тир (только L0)" if entry["available"]
                               else "opencode CLI не найден")
            entry["action"] = "для L0/фона" if entry["available"] else "установить opencode"
            return entry
    entry["reason"] = "нет правила проверки для kind «" + kind + "»"
    entry["action"] = "дополнить tools/available.py"
    return entry


def route_entry(name: str, spec: dict, providers: dict, *, level: str = "L1",
                approved: list[str] | None = None, cli=_default_cli) -> dict:
    """Локальный допуск маршрута: провайдер и известный CLI — разные проверки."""
    worker = str(spec.get("worker") or "").strip().lower()
    provider = providers.get(str(spec.get("provider")))
    transport_available = None
    transport_reason = "транспорт не проверяется этой локальной CLI-диагностикой"
    if worker in ("codex", "opencode"):
        label = "Codex" if worker == "codex" else "OpenCode"
        try:
            transport_available = bool(cli(worker))
        except Exception:  # noqa: BLE001 — ошибка проверки не подтверждает CLI
            transport_available = False
        transport_reason = (f"{label} CLI найден" if transport_available
                            else f"{label} CLI не найден или недоступен")
    entry = {
        "route": name,
        "provider": spec.get("provider"),
        "model": spec.get("model"),
        "billing": (spec.get("billing") or "").strip() or None,
        "max_level": spec.get("max_level"),
        "worker": worker or None,
        "provider_available": bool(provider.get("available")) if provider is not None else None,
        "transport_available": transport_available,
        "transport_status": ("not_checked" if transport_available is None else
                             "present" if transport_available else "unavailable"),
        "transport_reason": transport_reason,
        "available": False,
        "reason": "",
        "action": "",
    }
    if not spec:
        entry["reason"] = "маршрут не описан в config/routes.yaml"
        entry["action"] = "описать маршрут или выбрать другой тип задачи"
        return entry

    rank = LEVEL_RANK.get((level or "").upper(), 99)
    cap = LEVEL_RANK.get(str(spec.get("max_level") or "").upper(), 99)
    if rank == 99 or cap == 99:
        entry["reason"] = "unknown classification or route limit"
        entry["action"] = "check classification policy"
        return entry
    if rank > cap:
        entry["reason"] = f"уровень {level} выше допустимого {spec.get('max_level')}"
        entry["action"] = "взять маршрут с подходящим уровнем"
        return entry

    if provider is not None and not provider.get("available"):
        entry["reason"] = f"провайдер {provider['name']}: {provider['reason']}"
        entry["action"] = provider.get("action") or "взять другой маршрут"
        return entry

    approved_list = [item for item in (approved or []) if item]
    if (rank >= LEVEL_RANK["L1"] and entry["billing"] != "free"
            and approved_list and entry["provider"] not in approved_list):
        entry["reason"] = "провайдер не утверждён для L1 (approved_providers)"
        entry["action"] = ("решение владельца: добавить провайдера в "
                           "config/routes.yaml approved_providers")
        return entry

    if worker in ("codex", "opencode") and provider is None:
        entry["reason"] = f"провайдер {entry['provider']}: доступ не подтверждён"
        entry["action"] = "сверить описанный провайдер и его доступность"
        return entry
    if transport_available is False:
        entry["reason"] = "исполнитель: " + transport_reason
        entry["action"] = ("проверить доступность Codex CLI" if worker == "codex"
                           else "проверить установку OpenCode CLI и PATH или выбрать разрешённый маршрут")
        return entry
    entry["available"] = True
    entry["reason"] = ("локальные проверки пройдены; " + transport_reason
                       if transport_available is True else
                       ("проверки провайдера/уровня пройдены; " if provider is not None else
                        "провайдер не подтверждён; ") + transport_reason)
    entry["action"] = ("можно выбирать; фактический запуск проверяется отдельно"
                       if transport_available is True else "доступность транспорта проверяется отдельно")
    return entry


def providers_report(providers: dict, *, env: set[str], cli=_default_cli,
                     codex: dict | None = None, today: date | None = None) -> list[dict]:
    return [provider_entry(name, spec, env=env, cli=cli, codex=codex, today=today)
            for name, spec in (providers or {}).items()]


def routes_report(routes: dict, providers: dict, *, level: str = "L1",
                  approved: list[str] | None = None, cli=_default_cli) -> list[dict]:
    order = ["standard", "fast", "free", "deep"]
    names = [name for name in order if name in routes]
    names += [name for name in routes if name not in order]
    return [route_entry(name, routes.get(name) or {}, providers, level=level,
                        approved=approved, cli=cli)
            for name in names]


def route_map(**kwargs) -> dict[str, dict]:
    """Короткая карта маршрут -> доступность: нужна dispatch/brief."""
    result = snapshot(**kwargs)
    return {item["route"]: item for item in result["routes"]}


import gate


def snapshot(*, level: str = "L1", env_path: Path = ENV_FILE,
             providers_path: Path = PROVIDERS, routes_path: Path = ROUTES,
             subscriptions_path: Path | None = None,
             balances_path: Path = BALANCES, today: date | None = None,
             now: datetime | None = None, cli=_default_cli) -> dict:
    """Снимок доступности: провайдеры, маршруты и сводка."""
    env = read_env_names(env_path)
    try:
        providers = catalog._parse(Path(providers_path)).get("providers") or {}
    except (catalog.CatalogError, OSError):
        providers = {}
    try:
        routes_config = route_tool.load_config(Path(routes_path))
    except (route_tool.RoutesError, OSError):
        routes_config = {"routes": {}, "approved_providers": [], "codex_paid_until": None}

    moment = today or date.today()
    subscription = route_tool.codex_subscription(routes_config, today, path=subscriptions_path)
    try:
        window = route_tool.codex_status(Path(balances_path), now=now)
    except (route_tool.RoutesError, OSError):
        window = {}
    codex = {
        "subscription": subscription,
        "blocked": bool(window.get("blocked")),
        "used_percent": window.get("used_percent"),
        "stale": window.get("stale"),
        "as_of": window.get("as_of"),
    }

    # One local probe per executable per snapshot: provider and route cannot
    # disagree because they checked the same CLI at different times.
    checked_cli = {}
    def local_cli(name):
        if name not in checked_cli:
            try:
                checked_cli[name] = bool(cli(name))
            except Exception:  # noqa: BLE001 — unknown is not available
                checked_cli[name] = False
        return checked_cli[name]
    providers_list = providers_report(providers, env=env, cli=local_cli, codex=codex, today=moment)
    by_name = {item["name"]: item for item in providers_list}
    routes_list = routes_report(routes_config.get("routes") or {}, by_name, level=level,
                                approved=routes_config.get("approved_providers") or [], cli=local_cli)
    return {
        "schema": SCHEMA,
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "level": (level or "").upper(),
        "env_file": str(env_path),
        "providers": providers_list,
        "routes": routes_list,
        "codex": codex,
        "dlp": gate.dictionary_status(Path(os.environ.get("DLP_DICTIONARY") or (HUB / "security/dictionary-ru.txt"))),
        "summary": {
            "providers_available": sum(1 for item in providers_list if item.get("available")),
            "providers_total": len(providers_list),
            "routes_available": sum(1 for item in routes_list if item.get("available")),
            "routes_total": len(routes_list),
            "routes_transport_unchecked": sum(1 for item in routes_list if item.get("available")
                                              and item.get("transport_status") == "not_checked"),
        },
    }


def render(result: dict) -> str:
    summary = result.get("summary") or {}
    lines = [
        f"Доступность на {result.get('checked_at', '')} (уровень {result.get('level')})",
        f"Провайдеры {summary.get('providers_available', 0)}/{summary.get('providers_total', 0)}:",
    ]
    for item in result.get("providers") or []:
        mark = "ok" if item.get("available") else "--"
        lines.append(f"  [{mark}] {item['name']}: {item.get('reason') or ''}"
                     + (f" → {item['action']}" if item.get("action") else ""))
    lines.append(f"Маршруты {summary.get('routes_available', 0)}/{summary.get('routes_total', 0)}:")
    for item in result.get("routes") or []:
        mark = ("?" if item.get("available") and item.get("transport_status") == "not_checked"
                else "ok" if item.get("available") else "--")
        lines.append(f"  [{mark}] {item['route']}: {item.get('reason') or ''}"
                     + (f" → {item['action']}" if item.get("action") else ""))
    if summary.get("routes_transport_unchecked"):
        lines.append("  [?] локальный транспорт не проверен; допуск провайдера не подтверждает запуск")
    codex = result.get("codex") or {}
    sub = codex.get("subscription") or {}
    if sub.get("paid_until"):
        lines.append(f"Codex: подписка до {sub['paid_until']} "
                     f"(осталось {sub.get('days_left')} дн.)")
    dlp = result.get("dlp") or {}
    lines.append(f"DLP dictionary: {dlp.get('dictionary', 'unknown')}; runtime not verified; direct CLI not covered")
    return "\n".join(lines)


def _utf8() -> None:
    """Консоль Windows по умолчанию cp1251 — иначе «→» роняет печать."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 — печать не должна падать
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = argparse.ArgumentParser(description="Что доступно прямо сейчас")
    parser.add_argument("--json", action="store_true", help="машинный вывод")
    parser.add_argument("--level", default="L1", choices=sorted(LEVEL_RANK))
    args = parser.parse_args(argv)
    result = snapshot(level=args.level)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
