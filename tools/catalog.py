"""Каталог возможностей моделей и выбор модели под подзадачу (T-0117).

Маршрут (config/routes.yaml) решает, кто исполняет, чем платим и до какого
уровня данных. Этот модуль решает вторую часть — какую модель взять внутри
допустимого маршрута: по классу подзадачи, профилю модели, свежести карточки и
цене. Имена моделей хранятся в config/model-catalog.yaml, а не в коде.

Правила:
- уровень данных и статус (модель, провайдер, delegable) — жёсткие фильтры;
- карточка старше freshness_days не выбирается автоматически;
- цена берётся из config/prices.yaml, подписка и free считаются нулевой
  предельной ценой (окно подписки — отдельный ресурс, его считает route.py);
- решение всегда объяснимо: кандидаты, причины отказа и why.

Использование:
    py -3 -B tools/catalog.py list [--json]
    py -3 -B tools/catalog.py show gpt-6.2-sol [--json]
    py -3 -B tools/catalog.py choose --type code-change --level L1 --route standard [--json]

Код возврата choose: 0 — модель выбрана, 3 — доступной модели нет.
"""

from __future__ import annotations

import argparse
import json
import sys
import model_economics
from datetime import date, datetime
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
CATALOG = HUB / "config" / "model-catalog.yaml"
PROVIDERS = HUB / "config" / "providers.yaml"
PRICES = HUB / "config" / "prices.yaml"

LEVELS = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4}
SECTIONS = ("models", "providers", "classes", "type_classes")
DEFAULT_FRESHNESS_DAYS = 30


class CatalogError(RuntimeError):
    """Каталог не найден, не разобран или нарушает обязательные поля."""


# ------------------------------------------------------------ разбор данных

def _split_list(value: str) -> list[str]:
    value = value.strip()
    if not (value.startswith("[") and value.endswith("]")):
        return []
    return [item.strip().strip('"').strip("'") for item in value[1:-1].split(",")
            if item.strip()]


def _scalar(value: str):
    value = value.strip().strip('"').strip("'")
    if value in ("null", "~", ""):
        return ""
    if value.startswith("[") and value.endswith("]"):
        return _split_list(value)
    return value


def _parse(path: Path) -> dict:
    """Минимальный разбор YAML-подмножества каталога, без PyYAML.

    Верхний уровень — ключ: значение. Секции models/providers/classes —
    двухуровневая карта, type_classes — плоская карта.
    """
    if not path.is_file():
        raise CatalogError(f"не найден каталог: {path}")
    data: dict = {name: {} for name in SECTIONS}
    section: str | None = None
    current: str | None = None

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))

        if indent == 0:
            section, current = None, None
            if stripped in tuple(f"{name}:" for name in SECTIONS):
                section = stripped[:-1]
                continue
            if ":" in stripped:
                key, value = stripped.split(":", 1)
                data[key.strip()] = _scalar(value)
            continue

        if section is None:
            continue

        if section == "type_classes":
            if indent >= 2 and ":" in stripped:
                key, value = stripped.split(":", 1)
                data[section][key.strip()] = _scalar(value)
            continue

        if indent == 2 and stripped.endswith(":"):
            current = stripped[:-1].strip()
            data[section][current] = {}
        elif indent >= 4 and current is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            data[section][current][key.strip()] = _scalar(value)

    return data


def load_catalog(path: Path = CATALOG, providers_path: Path | None = None) -> dict:
    data = _parse(Path(path))
    data["providers"] = _parse(Path(providers_path or PROVIDERS)).get("providers") or {}
    if not data["models"]:
        raise CatalogError(f"в {path} нет ни одной модели")
    if not data["providers"]:
        raise CatalogError(f"в {providers_path or PROVIDERS} нет ни одного провайдера")
    try:
        data["freshness_days"] = int(data.get("freshness_days") or DEFAULT_FRESHNESS_DAYS)
    except (TypeError, ValueError):
        data["freshness_days"] = DEFAULT_FRESHNESS_DAYS

    for model_id, model in data["models"].items():
        for field in ("provider", "route", "access", "level_cap", "status",
                      "checked_at", "delegable"):
            if not model.get(field):
                raise CatalogError(f"модель {model_id}: нет поля {field}")
        if model["level_cap"] not in LEVELS:
            raise CatalogError(f"модель {model_id}: неизвестный level_cap {model['level_cap']!r}")
    return data


def load_prices(path: Path = PRICES) -> dict:
    """Цены из config/prices.yaml через штатный читатель spend.py."""
    tool_dir = HUB / "tools"
    if str(tool_dir) not in sys.path:
        sys.path.insert(0, str(tool_dir))
    import spend  # noqa: E402 — локальный модуль хаба
    return spend.load_prices(Path(path))


# ------------------------------------------------------------ выбор

def _level_rank(level: str | None) -> int | None:
    return LEVELS.get((level or "").strip().upper())


def _as_bool(value) -> bool:
    return str(value).strip().lower() in ("true", "yes", "1")


def _as_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _price_of(model_id: str, prices: dict) -> dict | None:
    key = model_id.strip().lower()
    if key in prices:
        return prices[key]
    # Exact API alias (without provider prefix), not a substring of another model.
    return prices.get(key.rsplit("/", 1)[-1])


def _quota_weight(model: dict) -> float:
    """Доля окна подписки, которую тратит plan-модель (1.0 — базовая, P-0026)."""
    try:
        value = float(str(model.get("quota_weight") or "").strip() or 1.0)
    except (TypeError, ValueError):
        return 1.0
    return value if value > 0 else 1.0


def _cost_index(model: dict, prices: dict) -> float | None:
    """Предельная цена 1 млн токенов в валюте прайса.

    Подписка платится окном лимита, а не деньгами, поэтому её цена для выбора —
    quota_weight: 0 у бесплатного тира, вес окна у plan-модели, цена у API.
    """
    access = model.get("access")
    if access == "free":
        return 0.0
    if access == "plan":
        return _quota_weight(model)
    table = _price_of(str(model.get("id") or ""), prices)
    if not table:
        return None
    import math
    try:
        inp, out = float(table["input"]), float(table["output"])
    except (KeyError, TypeError, ValueError):
        return None
    return inp + out if math.isfinite(inp) and math.isfinite(out) and inp > 0 and out > 0 else None


EFFORT_BY_CLASS = {
    "read": "low", "review": "low", "extraction": "low", "bulk": "low",
    "code-edit": "low", "diagnostics": "medium", "architecture": "medium",
    "vision": "low", "local-only": "medium",
}


def _effort(catalog: dict, class_id: str, weight: str | None) -> str:
    """Усилие reasoning для класса задачи; лёгкая задача понижается до low."""
    entry = (catalog.get("classes") or {}).get(class_id) or {}
    effort = str(entry.get("effort") or "").strip().lower()
    if effort not in ("low", "medium", "high"):
        effort = EFFORT_BY_CLASS.get(class_id, "low")
    # Автоматическое усилие не поднимается выше medium: только launch_choice
    # с явным --effort high и основанием вправе повысить его.
    if effort == "high":
        effort = "medium"
    if (weight or "").strip().lower() == "light":
        effort = "low"
    return effort


def _quality(model: dict, class_id: str) -> float:
    try:
        score = float(model.get("eval_score"))
    except (TypeError, ValueError):
        score = None
    if score is not None:
        return score
    if class_id in (model.get("strengths") or []):
        return 1.0
    if class_id in (model.get("weaknesses") or []):
        return 0.2
    return 0.6


def _fresh(model: dict, today: date, days: int) -> tuple[bool, str]:
    checked = _as_date(model.get("checked_at"))
    if checked is None:
        return False, "нет даты проверки"
    age = (today - checked).days
    if age > days:
        return False, f"карточка проверена {age} дн. назад (порог {days})"
    return True, ""


def _rank_allowed(allowed):
    # Never normalize API dollars against subscription window weights.
    maxima = {}
    for row in allowed:
        if row["cost_index"] is not None:
            unit = row.get("access")
            maxima[unit] = max(maxima.get(unit, 0.0), row["cost_index"])
    for row in allowed:
        max_cost = maxima.get(row.get("access"), 0.0)
        cost = row["cost_index"]
        cheapness = 0.0 if cost is None else (1 - cost / max_cost if max_cost > 0 else 1.0)
        row["score"] = round(row["quality"] * 3 + cheapness, 2)
    allowed.sort(key=lambda row: (-row["score"],
                                  row["cost_index"] is None,
                                  {"plan":0,"free":1,"api":2}.get(row.get("access"),3),
                                  row["cost_index"] if row["cost_index"] is not None else 0.0,
                                  row["id"]))


def choose(task_type: str, level: str, *, route: str | None = None,
           weight: str | None = None,
           catalog: dict | None = None, prices: dict | None = None,
           now: datetime | date | None = None) -> dict:
    """Выбирает модель под тип задачи, уровень и (если задан) маршрут."""
    cat = catalog if catalog is not None else load_catalog()
    moment = now or datetime.now()
    today = moment.date() if isinstance(moment, datetime) else moment
    days = int(cat.get("freshness_days") or DEFAULT_FRESHNESS_DAYS)
    price_table = prices if prices is not None else load_prices()
    class_id = cat.get("type_classes", {}).get((task_type or "").strip().lower())

    result = {
        "task_type": task_type,
        "class": class_id,
        "level": (level or "").strip().upper(),
        "route": route,
        "selected": None,
        "effort": _effort(cat, class_id, weight) if class_id else None,
        "why": "",
        "fresh": False,
        "catalog_as_of": cat.get("updated"),
        "freshness_days": days,
        "fallback": None,
        "candidates": [],
        "warnings": [],
    }

    if not class_id:
        result["why"] = f"тип {task_type!r} не отображён на класс подзадачи"
        return result

    level_rank = _level_rank(level)
    rows: list[dict] = []
    for model_id, model in cat["models"].items():
        model_route = model.get("route")
        if route and model_route != route:
            continue

        allow, reasons = True, []
        provider = cat["providers"].get(model.get("provider"))
        if provider is None:
            allow = False
            reasons.append("провайдер не описан в providers.yaml")
        elif provider.get("status") != "active":
            allow = False
            reasons.append(f"провайдер {model.get('provider')} в статусе {provider.get('status')}")
        if not _as_bool(model.get("delegable")):
            allow = False
            reasons.append("не делегируется (только чат владельца)")
        if model.get("status") != "active":
            allow = False
            reasons.append(f"статус модели {model.get('status')}")
        if level_rank is None:
            allow = False
            reasons.append("уровень задачи не задан")
        elif LEVELS[model["level_cap"]] < level_rank:
            allow = False
            reasons.append(f"потолок уровня {model['level_cap']} ниже задачи {result['level']}")
        if class_id == "vision" and class_id not in (model.get("strengths") or []):
            allow = False
            reasons.append("визуальная возможность не подтверждена профилем")
        if class_id == "local-only" and model.get("access") != "local":
            allow = False
            reasons.append("задан локальный контур")
        if model.get("route") == "deep" and not route:
            allow = False
            reasons.append("дорогой маршрут требует явного выбора и основания")
        fresh, fresh_reason = _fresh(model, today, days)
        if allow and not fresh:
            allow = False
            reasons.append(fresh_reason)

        rows.append({
            "id": model_id,
            "provider": model.get("provider"),
            "route": model_route,
            "access": model.get("access"),
            "level_cap": model.get("level_cap"),
            "fresh": fresh,
            "fresh_reason": fresh_reason,
            "allow": allow,
            "reason": "; ".join(reasons) if reasons else "",
            "quality": round(_quality(model, class_id), 2),
            "cost_index": _cost_index({**model, "id": model_id}, price_table),
            "cost_unit": {"plan":"window_weight","api":"tariff_index","free":"free"}.get(model.get("access")),
            "quality_basis": "evaluation" if model.get("eval_score") not in (None,"") else "profile",
            "quota_weight": (_quota_weight(model) if model.get("access") == "plan" else 0.0),
            "score": None,
        })

    allowed = [row for row in rows if row["allow"]]
    _rank_allowed(allowed)
    if allowed:
        chosen = allowed[0]
        result.update(selected=chosen["id"], fresh=bool(chosen["fresh"]))
        details = [f"класс {class_id}"]
        if class_id in (cat["models"][chosen["id"]].get("strengths") or []):
            details.append("сильный профиль")
        elif class_id in (cat["models"][chosen["id"]].get("weaknesses") or []):
            details.append("слабый профиль — кандидат на эскалацию")
        else:
            details.append("нейтральный профиль")
        if chosen["access"] == "plan":
            details.append(f"подписка, деньги API не тратятся; вес окна "
                           f"{chosen['quota_weight']:g}")
        elif chosen["access"] == "free":
            details.append("бесплатный тир")
        elif chosen["cost_index"] is not None:
            details.append(f"API индекс входа+выхода {chosen['cost_index']:.2f} USD за 1 млн каждого (не прогноз расхода)")
        else:
            details.append("тариф неизвестен; бонуса дешевизны нет")
        details.append(f"усилие reasoning {result['effort']}")
        details.append(f"карточка свежая ({cat['models'][chosen['id']].get('checked_at')})")
        if len(allowed) > 1:
            details.append(f"лучший из {len(allowed)} доступных")
        result["why"] = (f"{task_type} → {class_id}"
                         + (f", маршрут {route}" if route else "")
                         + f": выбран {chosen['id']} (" + "; ".join(details) + ")")
    else:
        reasons = [f"{row['id']}: {row['reason'] or 'недоступна'}" for row in rows]
        result["why"] = "нет доступной модели" + (": " + "; ".join(reasons) if reasons else
                                                   " на этом маршруте")

    if not rows:
        result["warnings"].append(
            f"на маршруте {route or '—'} нет карточек моделей в каталоге")

    catalog_date = _as_date(cat.get("updated"))
    if catalog_date is not None and (today - catalog_date).days > days:
        result["warnings"].append(
            f"каталог обновлён {(today - catalog_date).days} дн. назад — нужен обзор model-watch")

    if route:
        try:
            import route as route_tool
            spec = route_tool.load_config()["routes"].get(route) or {}
            result["fallback"] = spec.get("model")
        except (route_tool.RoutesError, OSError, ImportError):
            result["fallback"] = None
        if result["selected"] is None and result["fallback"]:
            result["warnings"].append(
                f"модель не выбрана автоматически; маршрут {route} остаётся на {result['fallback']}")

    result["candidates"] = sorted(
        rows, key=lambda row: (not row["allow"], -(row["score"] or 0), row["id"]))
    return result


def launch_choice(task_type: str, level: str, route: str, weight: str, *,
                  effort: str | None = None, effort_reason: str = "") -> dict:
    """Общий выбор для брифа и запуска. При устаревшем каталоге запуск ждёт."""
    try:
        result = choose(task_type, level, route=route, weight=weight)
    except (CatalogError, OSError) as error:
        return {"selected": None, "effort": None, "fresh": False, "candidates": [],
                "why": f"каталог моделей недоступен: {error}", "warnings": []}
    if effort and (route not in ("standard", "fast", "deep") or effort not in ("low", "medium", "high")):
        return {**result, "effort": None, "why": "явное усилие low, medium или high доступно для Codex/DeepSeek"}
    chosen_effort = effort or result["effort"]
    if route == "fast" and not effort:
        chosen_effort = "low"
    if chosen_effort == "high" and not effort_reason.strip():
        return {**result, "effort": None,
                "why": "high требует основания архитектуры или сложной независимой проверки (--effort-reason)"}
    if chosen_effort != result["effort"]:
        result["why"] += f". Явное усилие: {chosen_effort}"
    if chosen_effort == "high":
        result["why"] += f". Основание: {effort_reason.strip()}"
    if route in ("fast", "deep") and result.get("selected"):
        try:
            provider_policy = model_economics.policy(result["selected"], result.get("class") or "", weight, chosen_effort, effort_reason)
        except ValueError as error:
            return {**result, "effort": None, "why": str(error)}
        result["provider_policy"] = provider_policy
        result["why"] += "; DeepSeek: запрошена политика " + provider_policy["desired_mode"] + ", фактический payload OpenCode не подтверждён"
    return {**result, "effort": chosen_effort}


def codex_args(model: str, effort: str) -> list[str]:
    return ["-m", model, "-c", f"model_reasoning_effort={effort}", "-c", 'service_tier="default"']


# ------------------------------------------------------------ CLI

def _format(result: dict) -> str:
    lines = [f"Каталог: {result.get('catalog_as_of') or '—'} "
             f"(свежесть {result.get('freshness_days')} дн.)"]
    lines.append(f"Задача: {result.get('task_type')} · {result.get('class')} · "
                 f"{result.get('level')} · маршрут {result.get('route') or '—'}")
    lines.append(f"Выбрано: {result.get('selected') or '—'}")
    lines.append(f"Усилие: {result.get('effort') or '—'}")
    lines.append(f"Почему: {result.get('why')}")
    if result.get("candidates"):
        lines.append("Кандидаты:")
        for row in result["candidates"]:
            mark = "можно" if row["allow"] else "нельзя"
            score = f", score {row['score']}" if row["score"] is not None else ""
            lines.append(f"  - {row['id']} ({mark}{score}): {row['reason'] or 'проходит фильтры'}")
    for warning in result.get("warnings") or []:
        lines.append(f"! {warning}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Каталог моделей и выбор модели под подзадачу")
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list", help="показать модели каталога")
    list_cmd.add_argument("--catalog", default=str(CATALOG))
    list_cmd.add_argument("--json", action="store_true")

    show_cmd = sub.add_parser("show", help="показать одну модель")
    show_cmd.add_argument("model")
    show_cmd.add_argument("--catalog", default=str(CATALOG))
    show_cmd.add_argument("--json", action="store_true")

    choose_cmd = sub.add_parser("choose", help="выбрать модель под подзадачу")
    choose_cmd.add_argument("--type", dest="task_type", required=True)
    choose_cmd.add_argument("--level", required=True)
    choose_cmd.add_argument("--route")
    choose_cmd.add_argument("--weight", choices=("light", "heavy"), default=None,
                            help="вес задачи: light понижает reasoning до low (P-0026)")
    choose_cmd.add_argument("--catalog", default=str(CATALOG))
    choose_cmd.add_argument("--now", help="дата проверки YYYY-MM-DD (для тестов)")
    choose_cmd.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        catalog = load_catalog(Path(args.catalog))
        if args.command == "list":
            if args.json:
                print(json.dumps({"updated": catalog.get("updated"),
                                  "models": catalog["models"]},
                                 ensure_ascii=False, indent=2))
            else:
                for model_id, model in catalog["models"].items():
                    print(f"{model_id}: {model.get('route')} / {model.get('access')} / "
                          f"{model.get('level_cap')} / {model.get('status')}")
            return 0

        if args.command == "show":
            model = catalog["models"].get(args.model)
            if model is None:
                print(f"модель {args.model!r} не найдена", file=sys.stderr)
                return 3
            if args.json:
                print(json.dumps({"id": args.model, **model}, ensure_ascii=False, indent=2))
            else:
                print(f"{args.model}")
                for key, value in model.items():
                    print(f"  {key}: {value}")
            return 0

        moment = datetime.fromisoformat(args.now) if args.now else None
        result = choose(args.task_type, args.level, route=args.route,
                        weight=getattr(args, "weight", None),
                        catalog=catalog, now=moment)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(_format(result))
        return 0 if result["selected"] else 3
    except (CatalogError, OSError) as error:
        print(f"каталог: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    from hub import _utf8

    _utf8()
    raise SystemExit(main())
