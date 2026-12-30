"""Preflight-гейт: решает, можно ли делать внешний вызов, ДО самого вызова.

Правило — в config/routing.yaml (источник истины) и security/DATA_CLASSIFICATION.md.
Гейт ничего не отправляет: он только отвечает allow/deny, поэтому вызывающий код
обязан обратиться к нему раньше, чем к модели или шлюзу. Неклассифицированное
запрещено наружу (fail-closed).

Использование:
    py -3 -B tools/gate.py --level L2 --route cloud
    py -3 -B tools/gate.py --level L2 --route cloud --transformed
    py -3 -B tools/gate.py --level L1 --route cloud --approved

Код возврата: 0 — разрешено, 3 — запрещено. Решение печатается JSON-строкой.
"""

from __future__ import annotations

import argparse
import re
import json
import sys
from pathlib import Path
from typing import Callable, TypeVar

HUB = Path(__file__).resolve().parent.parent
ROUTING = HUB / "config" / "routing.yaml"

CLOUD = "cloud"
LOCAL = "local"
KNOWN_LEVELS = frozenset(("L0", "L1", "L2", "L3", "L4", "UNKNOWN"))

T = TypeVar("T")


class RoutingError(RuntimeError):
    """routing.yaml не разобран или не содержит нужного уровня."""


def load_levels(path: Path = ROUTING) -> dict[str, dict[str, str]]:
    """Читает блок levels из routing.yaml минимальным разбором без PyYAML.

    Ожидаемый формат (см. config/routing.yaml):
        levels:
          L0:
            cloud: allowed
            local: preferred
    """
    if not path.is_file():
        raise RoutingError(f"не найден файл правил: {path}")

    levels: dict[str, dict[str, str]] = {}
    in_levels = False
    seen_levels = False
    current: str | None = None

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith(" "):
            in_levels = line.strip() == "levels:"
            if in_levels:
                if seen_levels:
                    raise RoutingError("duplicate classification levels section")
                seen_levels = True
            current = None
            continue
        if not in_levels:
            continue
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if indent == 2 and stripped.endswith(":"):
            current = stripped[:-1].strip()
            if current not in KNOWN_LEVELS or current in levels:
                raise RoutingError("unknown or duplicate classification level")
            levels[current] = {}
        elif indent == 4 and current is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            key = key.strip()
            if key in levels[current]:
                raise RoutingError("duplicate classification field")
            levels[current][key] = value.strip()

    if not levels:
        raise RoutingError(f"в {path} не найдено ни одного уровня")
    return levels


def decide(
    level: str,
    route: str,
    *,
    transformed: bool = False,
    approved_provider: bool = False,
    levels: dict[str, dict[str, str]] | None = None,
) -> tuple[bool, str]:
    """Возвращает (разрешено, причина).

    route: "cloud" — внешний поставщик, "local" — локальная модель.
    transformed: вход преобразован (токены/агрегаты/диапазоны), а не сырые данные.
    approved_provider: поставщик входит в утверждённый список для L1.
    """
    if not isinstance(level, str) or type(transformed) is not bool or type(approved_provider) is not bool:
        return False, "invalid classification or permission flag"
    table = levels if levels is not None else load_levels()
    key = level.strip().upper()
    if not isinstance(table, dict) or key not in KNOWN_LEVELS or key not in table:
        return False, f"уровень {level!r} не классифицирован: внешняя передача запрещена"
    if route not in (CLOUD, LOCAL):
        return False, f"неизвестный маршрут {route!r}"

    policy = table[key]
    if key == "L4":
        return False, "L4 — секреты: модели недоступны, ни внешние, ни локальные"

    if not isinstance(policy, dict):
        return False, "invalid classification policy"
    if route == LOCAL:
        if policy.get("local") not in ("allowed", "preferred", "required"):
            return False, f"{key}: локальная обработка запрещена правилом"
        return True, f"{key}: локальный маршрут разрешён"

    cloud = policy.get(CLOUD)
    # Configuration may tighten policy, never relax the classification floor.
    if key in ("L3", "UNKNOWN"):
        return False, "classified local-only data"
    if key == "L1" and cloud != "allowed-approved":
        return False, "L1 requires approved-provider policy"
    if key == "L2" and cloud != "transformed-only":
        return False, "L2 requires transformed-only policy"
    if cloud == "allowed":
        return True, f"{key}: облачный маршрут разрешён"
    if cloud == "allowed-approved":
        if approved_provider:
            return True, f"{key}: поставщик утверждён"
        return False, f"{key}: нужен утверждённый поставщик"
    if cloud == "transformed-only":
        if transformed:
            return True, f"{key}: передан преобразованный вход"
        return False, f"{key}: наружу только токены/агрегаты/диапазоны"
    if cloud == "forbidden":
        return False, f"{key}: внешняя передача запрещена"
    return False, f"{key}: правило облака не задано ({cloud!r}) — запрещено"


DIRECT_CONTEXT_BYTES = 128 * 1024
OUTPUT_PREVIEW_CHARS = 2000
# Shared high-confidence secret scanner from product check; no semantic DLP.
from secret_scan import find_secrets, redact_secrets

def has_credential(text):
    return isinstance(text, str) and bool(find_secrets(text, context=True))

def safe_reported_model(value):
    if (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}", value)
            and not has_credential(value)):
        return value
    return None

def direct_context(level, text):
    if level not in ("L0", "L1"):
        return False, "direct external execution requires L0/L1"
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > DIRECT_CONTEXT_BYTES:
        return False, "direct context empty or exceeds bounded payload"
    if has_credential(text):
        return False, "credential-shaped content in direct context; use a curated safe payload"
    return True, "classified and bounded context; semantic confidentiality not verified"

def redact_output(text):
    text = str(text)
    return redact_secrets(text, context=True)[:OUTPUT_PREVIEW_CHARS]

def dictionary_status(path):
    # Read only bounded config dictionary, return no terms, paths or exception details.
    # This is configuration evidence, NOT proof that gateway is running or using it.
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError("oversized dictionary")
        text = data.decode("utf-8")
        active = any(line.strip() and not line.strip().startswith("#") for line in text.splitlines())
        if active:
            mode = "configured"
        elif "# DLP-PAUSED" in text:
            mode = "paused"
        else:
            mode = "unavailable"
    except (OSError, UnicodeError, TypeError, ValueError):
        mode = "unavailable"
    return {"dictionary": mode, "runtime_verified": False, "direct_cli_covered": False}

def guard(
    level: str,
    route: str,
    action: Callable[[], T],
    *,
    transformed: bool = False,
    approved_provider: bool = False,
    levels: dict[str, dict[str, str]] | None = None,
) -> T:
    """Выполняет action только при разрешённом решении; иначе RoutingError.

    Единственная точка, через которую код идёт к модели или шлюзу: при отказе
    action не вызывается, поэтому внешних запросов не происходит.
    """
    allowed, reason = decide(
        level,
        route,
        transformed=transformed,
        approved_provider=approved_provider,
        levels=levels,
    )
    if not allowed:
        raise RoutingError(reason)
    return action()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preflight-гейт уровня данных")
    parser.add_argument("--level", required=True, help="L0–L4 или UNKNOWN")
    parser.add_argument("--route", required=True, choices=(CLOUD, LOCAL))
    parser.add_argument("--transformed", action="store_true", help="вход преобразован (L2)")
    parser.add_argument("--approved", action="store_true", help="поставщик утверждён (L1)")
    args = parser.parse_args(argv)

    allowed, reason = decide(
        args.level,
        args.route,
        transformed=args.transformed,
        approved_provider=args.approved,
    )
    print(json.dumps({"level": args.level, "route": args.route, "allow": allowed, "reason": reason},
                     ensure_ascii=False))
    return 0 if allowed else 3


if __name__ == "__main__":
    sys.exit(main())
