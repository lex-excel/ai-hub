"""Детерминированный маршрутизатор Фазы 1: тип задачи -> маршрут исполнителя.

Правило, а не мнение модели: тип берётся из постановки карточки, маршрут — из
config/routes.yaml, допустимость уровня данных проверяет tools/gate.py до
любого вызова исполнителя. Неизвестный тип или уровень — отказ (fail-closed).

Контракт приёмки и ссылки на проверку маршрута задаются в config/routes.yaml.

Использование:
    py -3 -B tools/route.py --type code-change --level L1
    py -3 -B tools/route.py --type summary --level L1
    py -3 -B tools/route.py --type code-change --level L1 --codex-used 98
    py -3 -B tools/route.py --list

Код возврата: 0 — маршрут разрешён, 3 — запрещён (нет маршрута, уровень данных
или ресурс не позволяют). Решение печатается JSON-строкой.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
ROUTES = HUB / "config" / "routes.yaml"
SUBSCRIPTIONS = HUB / "config" / "subscriptions.yaml"

CLOUD = "cloud"
LOCAL = "local"

EXECUTOR_ROUTES = {"codex": CLOUD, "model": CLOUD, "local": LOCAL}


class RoutesError(RuntimeError):
    """routes.yaml не разобран или не содержит нужного типа."""


def _split_list(value: str) -> list[str]:
    value = value.strip()
    if not (value.startswith("[") and value.endswith("]")):
        return []
    return [item.strip().strip('"').strip("'") for item in value[1:-1].split(",") if item.strip()]


def _scalar(value: str):
    value = value.strip().strip('"').strip("'")
    if value in ("null", "~"):
        return ""
    if value.startswith("[") and value.endswith("]"):
        return _split_list(value)
    return value


def load_config(path: Path = ROUTES) -> dict:
    """Читает routes.yaml минимальным разбором без PyYAML.

    Поддерживаемый формат (см. config/routes.yaml):
        approved_providers: [a, b]
        codex_pause_percent: 95
        routes:
          fast:
            worker: opencode
            match: [deepseek-flash]
        types:
          code-change:
            executor: codex
            provider: openai-codex
    """
    if not path.is_file():
        raise RoutesError(f"не найден файл маршрутов: {path}")

    config: dict = {"approved_providers": [], "billing_priority": [],
                    "codex_pause_percent": 95,
                    "codex_light_percent": 70,
                    "codex_light_week_percent": 90,
                    "codex_paid_until": "",
                    "routes": {}, "types": {}}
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
            if stripped in ("types:", "routes:"):
                section = stripped[:-1]
                continue
            if ":" in stripped:
                key, value = stripped.split(":", 1)
                key, value = key.strip(), value.strip()
                if key == "approved_providers":
                    config[key] = _split_list(value)
                elif key == "billing_priority":
                    config[key] = _split_list(value)
                elif key == "codex_paid_until":
                    config[key] = value.strip().strip('"').strip("'")
                elif key in ("codex_pause_percent", "codex_light_percent",
                             "codex_light_week_percent"):
                    try:
                        config[key] = int(value)
                    except ValueError as error:
                        raise RoutesError(f"{key} не число: {value!r}") from error
            continue

        if section is None:
            continue

        if indent == 2 and stripped.endswith(":"):
            current = stripped[:-1].strip()
            config[section][current] = {}
        elif indent == 4 and current is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            config[section][current][key.strip()] = _scalar(value)

    if not config["types"]:
        raise RoutesError(f"в {path} не найдено ни одного типа задачи")
    return config


CODEX_WINDOW_LABELS = {"five_hour": "5 ч", "week": "неделя"}
CODEX_STALE_MINUTES = 10


def _window_kind(window: dict) -> str | None:
    """Окно Codex: 300 мин — 5 часов, 10080 мин — неделя (I-0014)."""
    minutes = window.get("window_minutes")
    if minutes == 300:
        return "five_hour"
    if minutes == 10080:
        return "week"
    name = window.get("window")
    if name == "primary":
        return "five_hour"
    if name == "secondary":
        return "week"
    return None


def _iso_moment(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def codex_status(balances_path: Path, now: datetime | None = None, *,
                 stale_minutes: int = CODEX_STALE_MINUTES,
                 threshold_percent: int | None = None) -> dict:
    """Единый сигнал квоты Codex по ОБОИМ окнам (5 ч и неделя).

    Один расчёт для route/preflight/brief/economy: блокировка наступает при
    заполнении любого окна не ниже порога (решение владельца 06.12.2026).
    `stale` — снимок `as_of` старше `stale_minutes`; сам по себе он не блокирует,
    но caller обязан показать его рядом с решением.
    """
    moment = now or datetime.now(timezone.utc)
    if threshold_percent is None:
        try:
            threshold_percent = load_config()["codex_pause_percent"]
        except (RoutesError, OSError):
            threshold_percent = 95
    status = {
        "available": False,
        "source_status": None,
        "as_of": None,
        "age_minutes": None,
        "stale": True,
        "stale_after_minutes": int(stale_minutes),
        "threshold_percent": int(threshold_percent),
        "blocked": False,
        "blocked_window": None,
        "used_percent": None,
        "five_hour": None,
        "week": None,
        "windows": [],
    }
    try:
        report = json.loads(Path(balances_path).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return status

    source = next((item for item in report.get("sources", [])
                   if item.get("source") == "codex-plan"), None)
    if not source:
        return status
    status["source_status"] = source.get("status")
    as_of = source.get("as_of") or report.get("generated_at")
    status["as_of"] = as_of
    stamp = _iso_moment(as_of)
    if stamp is not None:
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = int(round((moment - stamp).total_seconds() / 60))
        status["age_minutes"] = age
        status["stale"] = age < -1 or age > int(stale_minutes)
    status["stale"] = status["stale"] or stamp is None

    windows = fresh_windows(source.get("windows") or [], moment)
    status["windows"] = windows
    max_used = None
    max_kind = None
    for window in windows:
        kind = _window_kind(window)
        if kind is None:
            continue
        used = window.get("used_percent")
        used = float(used) if isinstance(used, (int, float)) else None
        block = {
            "used_percent": used,
            "resets_at": window.get("resets_at"),
            "reset_expired": bool(window.get("reset_expired")),
        }
        status[kind] = block
        if used is not None and (max_used is None or used > max_used):
            max_used, max_kind = used, kind
    if max_used is not None:
        status["used_percent"] = max_used
        status["available"] = status["source_status"] == "ok"
        if status["available"] and max_used >= int(threshold_percent):
            status["blocked"] = True
            status["blocked_window"] = max_kind
    return status


def load_codex_used(balances_path: Path, now: datetime | None = None) -> int | None:
    """Заполнение Codex — максимум по 5-часовому и недельному окнам.

    Раньше читалось только окно `primary` (5 ч), поэтому недельное переполнение
    не останавливало запуск. Теперь порог `codex_pause_percent` проверяется по
    любому окну (решение владельца 06.12.2026, T-9000).
    """
    status = codex_status(balances_path, now)
    if not status["available"]:
        return None
    used = status["used_percent"]
    return int(round(used)) if isinstance(used, (int, float)) else None


def fresh_windows(windows: list[dict], now: datetime | None = None) -> list[dict]:
    """Окна Codex с учётом resets_at: сброшенное окно считается новым (I-0014)."""
    moment = now or datetime.now(timezone.utc)
    fresh = []
    for window in windows or []:
        item = dict(window)
        resets = item.get("resets_at")
        if isinstance(resets, str):
            try:
                if datetime.fromisoformat(resets.replace("Z", "+00:00")) <= moment:
                    item["used_percent"] = 0
                    item["reset_expired"] = True
            except ValueError:
                pass
        fresh.append(item)
    return fresh


def subscription_state(paid_until: str | None, today: date | None = None) -> dict:
    """Состояние оплаченной подписки Codex по дате `codex_paid_until`.

    Подписка действует по последний оплаченный день включительно. Пустая или
    битая дата — «неизвестно»: маршрут не блокируется, иначе опечатка в конфиге
    остановила бы всю работу, но и подписка не продлевается молча — панель
    показывает дату, а решение об оплате принимает владелец.
    """
    moment = today or date.today()
    try:
        until = date.fromisoformat(str(paid_until or "").strip())
    except ValueError:
        return {"paid_until": None, "days_left": None, "expired": False}
    return {
        "paid_until": until.isoformat(),
        "days_left": (until - moment).days,
        "expired": moment > until,
    }


def codex_subscription(config: dict, today: date | None = None, *,
                       path: Path | None = None) -> dict:
    """Срок доступа, подтверждённый локальной записью об оплате."""
    from balances import parse_subscriptions

    moment = today or datetime.now(timezone(timedelta(hours=3))).date()
    path = path if path is not None else SUBSCRIPTIONS
    dates = [config.get("codex_paid_until")]
    try:
        rows = parse_subscriptions(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        rows = []
    except (OSError, UnicodeError):
        return {"paid_until": None, "expired": False, "error": "срок Codex не читается"}
    dates.extend(row.get("paid_until") for row in rows
                 if str(row.get("provider") or "").lower() in ("openai", "openai-codex", "codex"))
    values = {str(value).strip() for value in dates if value}
    for value in values:
        if not subscription_state(value, moment)["paid_until"]:
            return {"paid_until": None, "expired": False, "error": "некорректная дата оплаты Codex"}
    if len(values) != 1:
        error = "конфликт дат оплаты Codex" if values else "срок оплаты Codex неизвестен"
        return {"paid_until": None, "expired": False, "error": error}
    return subscription_state(values.pop(), moment)


def launch_config(config: dict, task_type: str, name: str) -> dict:
    """Правило типа для выбранного маршрута, включая явно указанный резерв."""
    rule = config["types"].get(task_type) or {}
    spec = config["routes"].get(name) or {}
    sharing = rule.get("provider") == spec.get("provider")
    same_model = spec.get("model", "").split("/")[-1] == rule.get("model")
    preferred = sharing and (same_model or (name == "standard" and rule.get("executor") == "codex"))
    if (not rule or not spec or rule.get("executor") not in ("codex", "model")
            or not (preferred or name == rule.get("fallback") or name in (rule.get("alternatives") or []))):
        raise RoutesError(f"маршрут {name} не предусмотрен для типа {task_type}")
    return {**config, "types": {**config["types"], task_type: {
        **rule, "executor": "codex" if name == "standard" else "model",
        "provider": spec["provider"], "billing": spec["billing"], "model": spec["model"],
    }}}


def decide(
    task_type: str,
    level: str,
    *,
    codex_used: int | None = None,
    codex_quota: dict | None = None,
    weight: str | None = None,
    gate_module=None,
    config: dict | None = None,
    today: date | None = None,
    launch: bool = False,
) -> dict:
    """Возвращает решение по маршруту: allow, причина, исполнитель и приёмка.

    `weight` — вес задачи для окна подписки (light | heavy). Явное значение из
    карточки важнее веса типа; неизвестный вес — heavy (P-9000).
    `today` — дата проверки окончания подписки (по умолчанию сегодняшняя);
    подписка действует по `codex_paid_until` включительно.
    """
    cfg = config if config is not None else load_config()
    key = (task_type or "").strip().lower()
    decision = {
        "type": key,
        "level": (level or "").strip().upper(),
        "executor": None,
        "provider": None,
        "model": None,
        "billing": None,
        "fallback": None,
        "acceptance": None,
        "evidence": None,
        "weight": None,
        "thresholds": None,
        "subscription": None,
        "allow": False,
        "reason": "",
    }

    if key not in cfg["types"]:
        decision["reason"] = f"тип {task_type!r} не описан в config/routes.yaml — маршрута нет"
        return decision

    rule = cfg["types"][key]
    executor = (rule.get("executor") or "").strip()
    resolved_weight = (weight or "").strip().lower() or (rule.get("weight") or "").strip().lower()
    if resolved_weight not in ("light", "heavy"):
        resolved_weight = "heavy"
    decision.update({
        "executor": executor or None,
        "provider": rule.get("provider"),
        "model": rule.get("model"),
        "billing": (rule.get("billing") or "").strip() or None,
        "acceptance": rule.get("acceptance"),
        "evidence": rule.get("evidence") or None,
        "weight": resolved_weight,
    })

    # Вторая ступень: маршрут, который остаётся, когда подписка на паузе.
    # Запускается только явным решением координатора (fail-closed), поэтому в
    # решении он описан, но allow не включает.
    fallback_name = (rule.get("fallback") or "").strip()
    if fallback_name:
        fb = cfg["routes"].get(fallback_name) or {}
        decision["fallback"] = {
            "route": fallback_name,
            "provider": fb.get("provider"),
            "model": fb.get("model"),
            "billing": fb.get("billing"),
            "max_level": fb.get("max_level"),
        }

    if executor == "none" or executor not in EXECUTOR_ROUTES:
        decision["reason"] = f"{key}: исполнитель не назначен, маршрут запрещён"
        return decision

    route = EXECUTOR_ROUTES[executor]

    gate = gate_module
    if gate is None:
        import gate  # локальный модуль tools/gate.py

    approved = route == CLOUD and (decision["provider"] or "") in cfg["approved_providers"]
    if route == CLOUD and decision["level"] == "L1" and not approved:
        decision["reason"] = f"{key}: поставщик {decision['provider']!r} не утверждён для L1"
        return decision

    allowed, gate_reason = gate.decide(decision["level"], route, approved_provider=approved)
    if not allowed:
        decision["reason"] = gate_reason
        return decision

    if executor == "codex":
        # Подписка конечна: после оплаченного дня маршрут по подписке запрещён,
        # а не «упадёт на запуске». Решение владельца 2026-12-09 (T-9000):
        # продление отменено, действует до `codex_paid_until` включительно.
        state = (codex_subscription(cfg, today) if launch
                 else subscription_state(cfg.get("codex_paid_until"), today))
        decision["subscription"] = state
        if state.get("error"):
            decision["reason"] = state["error"]
            return decision
        if state["expired"]:
            second = decision["fallback"]
            reason = (f"{key}: оплаченная подписка Codex закончилась "
                      f"{state['paid_until']} — маршрут "
                      f"{executor} недоступен")
            if second:
                reason += (f"; следующая ступень — маршрут {second['route']}"
                           f" ({second.get('billing') or '?'}: {second.get('model') or '—'})"
                           ", запуск только явным решением владельца")
            decision["reason"] = reason
            return decision
        quota = codex_quota or {}
        window_values = [(quota.get(kind) or {}).get("used_percent") for kind in ("five_hour", "week")]
        if launch and (quota.get("stale", True)
                       or quota.get("available") is False
                       or any((quota.get(kind) or {}).get("reset_expired") is True for kind in ("five_hour", "week"))
                       or any(type(value) not in (int, float) or not math.isfinite(value)
                              or not 0 <= value <= 100 for value in window_values)):
            decision["reason"] = "для запуска нужны свежие данные обоих окон Codex"
            return decision
        pause_at = int(cfg["codex_pause_percent"])
        if resolved_weight == "light":
            five_hour_at = int(cfg.get("codex_light_percent") or 70)
            week_at = int(cfg.get("codex_light_week_percent") or 90)
        else:
            five_hour_at = week_at = pause_at
        decision["thresholds"] = {
            "five_hour": five_hour_at,
            "week": week_at,
            "pause_percent": pause_at,
            "light_percent": int(cfg.get("codex_light_percent") or 70),
            "light_week_percent": int(cfg.get("codex_light_week_percent") or 90),
        }
        used = codex_used
        blocked = False
        blocked_used = None
        blocked_kind = None
        blocked_limit = None
        for kind, limit in (("five_hour", five_hour_at), ("week", week_at)):
            block = (codex_quota or {}).get(kind)
            value = block.get("used_percent") if isinstance(block, dict) else None
            if value is None and kind == "five_hour" and not codex_quota and used is not None:
                # Скаляр без окон: сравниваем с порогом пятичасового окна.
                value = used
            if isinstance(value, (int, float)) and value >= limit:
                blocked, blocked_used, blocked_kind, blocked_limit = True, value, kind, limit
                break
        if not blocked and codex_quota and codex_quota.get("blocked"):
            # Снимок уже посчитал паузу по общему порогу — не отменяем её.
            blocked = True
            blocked_used = used
            blocked_kind = codex_quota.get("blocked_window")
            blocked_limit = pause_at
        if blocked:
            label = (f" ({CODEX_WINDOW_LABELS[blocked_kind]})"
                     if blocked_kind in CODEX_WINDOW_LABELS else "")
            shown = f"{blocked_used:g}%" if isinstance(blocked_used, (int, float)) else "—"
            limit_text = blocked_limit if isinstance(blocked_limit, (int, float)) else pause_at
            if resolved_weight == "light":
                reason = (f"окно Codex занято {shown}{label} (порог лёгких задач "
                          f"{limit_text:g}%): пауза подписки")
            else:
                reason = (f"окно Codex занято {shown}{label} (порог {pause_at}%): "
                          "пауза, а не повтор")
            if decision["fallback"]:
                second = decision["fallback"]
                reason += (f"; следующая ступень — маршрут {second['route']}"
                           f" ({second.get('billing') or '?'}: {second.get('model') or '—'})"
                           ", запуск только явным решением")
            decision["reason"] = reason
            return decision

    decision["allow"] = True
    decision["reason"] = f"{key}: маршрут {executor} ({route}) разрешён"
    return decision


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Маршрутизатор тип задачи -> исполнитель")
    parser.add_argument("--type", dest="task_type", help="тип задачи из постановки")
    parser.add_argument("--level", default="UNKNOWN", help="уровень данных L0–L4 или UNKNOWN")
    parser.add_argument("--codex-used", type=int, default=None,
                        help="заполнение окна Codex в процентах (из журнала/панели)")
    parser.add_argument("--balances", default=None,
                        help="путь к storage/balances.json: взять codex primary оттуда")
    parser.add_argument("--list", action="store_true", help="показать таблицу типов")
    args = parser.parse_args(argv)

    try:
        cfg = load_config()
    except RoutesError as error:
        print(json.dumps({"allow": False, "reason": str(error)}, ensure_ascii=False))
        return 3

    if args.list:
        print(json.dumps(cfg["types"], ensure_ascii=False, indent=2))
        return 0

    if not args.task_type:
        print(json.dumps({"allow": False, "reason": "нужен --type или --list"}, ensure_ascii=False))
        return 3

    codex_used = args.codex_used
    codex_quota = None
    if codex_used is None and args.balances:
        codex_quota = codex_status(Path(args.balances),
                                   threshold_percent=cfg["codex_pause_percent"])
        codex_used = codex_quota["used_percent"]

    decision = decide(args.task_type, args.level, codex_used=codex_used,
                      codex_quota=codex_quota, config=cfg)
    print(json.dumps(decision, ensure_ascii=False))
    return 0 if decision["allow"] else 3


if __name__ == "__main__":
    sys.exit(main())
