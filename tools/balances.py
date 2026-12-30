"""Сборщик балансов, лимитов и сроков оплаты для рабочей панели.

Источники:
  deepseek      — GET /user/balance по ключу DEEPSEEK_API_KEY (живой остаток);
  openai        — снимок офиса при --office-openai; иначе опорный остаток из
                  api-credit.json минус расход по Admin API (OPENAI_ADMIN_KEY);
                  без файла — расход за 30 дней: остаток OpenAI по ключу не отдаёт;
  codex-plan    — лимиты подписки Codex: живой снимок codex app-server
                  (account/rateLimits/read), при любом сбое — последний журнал
                  ~/.codex/sessions с прямой пометкой, что живой источник недоступен;
  subscriptions — config/subscriptions.yaml: подписки, сроки и суммы (ручные данные);
  vpn           — слушает ли локальный прокси Happ 127.0.0.1:10809 (без сети наружу):
                  от него зависит только Codex, остальные клиенты ходят напрямую.

Ключи берутся из окружения, при необходимости — из .env хаба (--env-file).
Значения ключей не печатаются, не логируются и не попадают в JSON.

Запуск:
    py -3 -B tools/balances.py
    py -3 -B tools/balances.py --json
    py -3 -B tools/balances.py --env-file .env --openai-credit <путь к api-credit.json>
"""

from __future__ import annotations

import argparse
import json
import math
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

import hubio
import codexbin
from route import CODEX_STALE_MINUTES

HUB = Path(__file__).resolve().parent.parent
SUBSCRIPTIONS = HUB / "config" / "subscriptions.yaml"
CODEX_SESSIONS = Path.home() / ".codex" / "sessions"
VPN_PORT = 10809

# Живой источник лимитов Codex (product check): метод app-server, общий таймаут на
# initialize + account/rateLimits/read и путь к шиму, который проверяет Happ.
CODEX_READ_METHOD = "account/rateLimits/read"
CODEX_LIVE_TIMEOUT = 20
CODEX_LIVE_UNAVAILABLE = "живой источник недоступен, данные из журналов"


def codex_shim() -> Path:
    """Шим Codex CLI: находит свежий codex.exe и проверяет Happ (T-9000)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "AI-Hub" / "bin" / "codex.cmd"


def happ_listening(port: int = VPN_PORT, timeout: float = 0.4) -> bool:
    """Слушает ли локальный прокси Happ. Проверка локальная, наружу не ходит."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


class CodexLiveError(RuntimeError):
    """Живой источник не ответил: вызывающий откатывается на журналы."""


def codex_live_command(config_path: Path | None = None) -> list[str]:
    """Choose only the explicitly configured local Codex route; default is shim."""
    config_path = config_path or HUB / "config" / "economy.yaml"
    try:
        lines = config_path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        lines = []
    except (OSError, UnicodeError) as error:
        raise CodexLiveError("не удалось прочитать настройку codex_live_cli") from error
    values = [line.split(":", 1)[1].split("#", 1)[0].strip().strip('"').strip("'")
              for line in lines if re.match(r"^codex_live_cli\s*:", line)]
    if len(values) > 1 or (values and values[0] not in {"shim", "native"}):
        raise CodexLiveError("некорректная настройка codex_live_cli")
    mode = values[0] if values else "shim"
    if mode == "shim":
        path = codex_shim()
    else:
        cli = codexbin.find_codex()
        if not cli:
            raise CodexLiveError("локальный CLI Codex не найден")
        path = Path(cli)
    if not path.is_absolute() or not path.is_file():
        raise CodexLiveError("настроенный CLI Codex не найден")
    if path.suffix.lower() == ".cmd":
        return ["cmd", "/d", "/c", str(path), "app-server"]
    if path.suffix.lower() == ".exe":
        return [str(path), "app-server"]
    raise CodexLiveError("неподдерживаемый формат CLI Codex")

def zai_enabled(path: Path | None = None) -> bool:
    """Проверять ли Z.ai Coding Plan.

    Пока план не оплачен, `zai_enabled: false` в config/economy.yaml выключает
    сетевую проверку. Модели Z.ai остаются в реестре как потенциальные.
    """
    path = path or (HUB / "config" / "economy.yaml")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return True
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("zai_enabled:"):
            value = line.split(":", 1)[1].strip().strip('"').strip("'").lower()
            return value in ("1", "true", "yes", "on")
    return True


def load_env_file(path: Path) -> dict[str, str]:
    """Читает KEY=VALUE из файла, не раскрывая значения вызывающему коду."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def credential(name: str, env_file: dict[str, str]) -> str | None:
    return os.environ.get(name) or env_file.get(name)


def http_json(url: str, headers: dict[str, str], timeout: int = 20) -> dict:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def deepseek_balance(env_file: dict[str, str]) -> dict:
    key = credential("DEEPSEEK_API_KEY", env_file)
    if not key:
        return {"source": "deepseek", "status": "no-credential", "detail": "нет DEEPSEEK_API_KEY"}
    try:
        payload = http_json("https://api.deepseek.com/user/balance",
                            {"Authorization": f"Bearer {key}", "Accept": "application/json"})
    except Exception as error:  # сеть и отказы API не должны ломать остальные источники
        return {"source": "deepseek", "status": "error", "detail": type(error).__name__}
    infos = payload.get("balance_infos") or []
    if not infos:
        return {"source": "deepseek", "status": "unknown", "detail": "пустой ответ"}
    info = infos[0]
    return {
        "source": "deepseek",
        "status": "ok",
        "currency": info.get("currency", "USD"),
        "balance": float(info.get("total_balance", 0)),
        "is_available": bool(payload.get("is_available", True)),
    }


def polza_balance(env_file: dict[str, str]) -> dict:
    """Баланс Polza.ai: рублёвый кошелёк организации, доступная сумма и резерв."""
    key = credential("POLZA_API_KEY", env_file)
    if not key:
        return {"source": "polza", "status": "no-credential", "detail": "нет POLZA_API_KEY"}
    try:
        payload = http_json("https://polza.ai/api/v2/balance",
                            {"Authorization": f"Bearer {key}", "Accept": "application/json"})
    except Exception as error:
        return {"source": "polza", "status": "error", "detail": type(error).__name__}
    try:
        amount = float(payload.get("amount"))
    except (TypeError, ValueError):
        return {"source": "polza", "status": "unknown", "detail": "в ответе нет amount"}
    available = payload.get("available")
    reserved = payload.get("reservedAmount")
    try:
        available = float(available) if available is not None else amount
    except (TypeError, ValueError):
        available = amount
    try:
        reserved = float(reserved) if reserved is not None else 0.0
    except (TypeError, ValueError):
        reserved = 0.0
    return {
        "source": "polza",
        "status": "ok",
        "currency": "RUB",
        "balance": amount,
        "available": available,
        "is_available": available > 0,
        "reserved": reserved,
        "updated_at": payload.get("updatedAt"),
    }


def zai_status_for(code: int, body: str) -> tuple[str, str]:
    """Переводит ответ Z.ai в статус панели и понятное пояснение."""
    if code == 200:
        return "ok", "пакет активен"
    if code == 429:
        if "1113" in body or "Insufficient balance" in body:
            return "no-package", "пакет не активен или баланс пуст"
        return "limited", "лимит окна исчерпан"
    if code in (401, 403):
        return "bad-key", "ключ отклонён"
    return "error", f"HTTP {code}"


def collector_state_path() -> Path:
    return HUB / "storage" / "collector-state.json"


def load_collector_state() -> dict:
    try:
        data = json.loads(collector_state_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_collector_state(state: dict) -> None:
    hubio.write_json_atomic(collector_state_path(), state)


ZAI_BACKOFF_MINUTES = (2, 15, 60)


def zai_backoff(now: datetime | None = None) -> int | None:
    """Сколько минут ещё ждать; None — можно проверять."""
    state = load_collector_state().get("zai") or {}
    until = state.get("next_attempt")
    if not isinstance(until, str):
        return None
    try:
        moment = datetime.fromisoformat(until)
    except ValueError:
        return None
    until_dt = moment
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    left = (until_dt - moment).total_seconds() / 60
    return max(1, int(left)) if left > 0 else None


def note_zai_result(status: str) -> None:
    """Пауза после отказов: 2 → 15 → 60 минут (I-0015)."""
    state = load_collector_state()
    record = state.get("zai") or {}
    if status in ("ok", "no-credential", "bad-key"):
        record = {"failures": 0}
    else:
        failures = int(record.get("failures") or 0) + 1
        minutes = ZAI_BACKOFF_MINUTES[min(failures - 1, len(ZAI_BACKOFF_MINUTES) - 1)]
        record = {"failures": failures,
                  "next_attempt": (datetime.now(timezone.utc).timestamp() + minutes * 60)}
        record["next_attempt"] = datetime.fromtimestamp(
            record["next_attempt"], timezone.utc).isoformat()
        record["pause_minutes"] = minutes
    state["zai"] = record
    save_collector_state(state)


def zai_plan(env_file: dict[str, str], model: str = "glm-4.6") -> dict:
    """Состояние Coding Plan Z.ai: дешёвая проверка одним токеном.

    Баланса в деньгах Z.ai по API не отдаёт, поэтому проверяем, принимает ли
    пакет запрос: 200 — активен, 429 с кодом 1113 — пакета нет.
    """
    key = credential("ZAI_PLAN_API_KEY", env_file)
    if not key:
        note_zai_result("no-credential")
        return {"source": "zai", "status": "no-credential", "detail": "нет ZAI_PLAN_API_KEY"}
    wait = zai_backoff()
    if wait is not None:
        return {"source": "zai", "status": "paused",
                "detail": f"повторные отказы — следующая проверка через {wait} мин"}
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://api.z.ai/api/coding/paas/v4/chat/completions",
        data=payload,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status, detail = zai_status_for(response.status, "")
    except urllib.error.HTTPError as error:
        body = ""
        try:
            body = error.read().decode("utf-8", "replace")
        except Exception:
            pass
        status, detail = zai_status_for(error.code, body)
    except Exception as error:
        note_zai_result("error")
        return {"source": "zai", "status": "error", "detail": type(error).__name__}
    result = {"source": "zai", "status": status, "detail": detail, "model": model}
    note_zai_result(status)
    if status == "ok":
        result["checked_at"] = datetime.now(timezone.utc).isoformat()
    return result


OPENAI_COSTS = "https://api.openai.com/v1/organization/costs"


def _openai_reason(error: Exception) -> str:
    """Короткая причина, по которой расход OpenAI не прочитан."""
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (401, 403):
            return f"Admin-ключ отклонён (HTTP {error.code})"
        return f"HTTP {error.code}"
    if isinstance(error, LookupError):
        return str(error)
    return type(error).__name__


def openai_spend(env_file: dict[str, str], since_ms: int, *,
                 limit: int = 180, timeout: int = 20) -> tuple[float, bool]:
    """Расход OpenAI в USD с момента since_ms по Admin API.

    Остаток OpenAI по ключу не отдаёт (credit_grants принимает только ключ
    браузерной сессии), поэтому Admin API — единственный автоматический
    источник: /v1/organization/costs. Возвращает (сумма, есть ли ещё страницы).
    """
    key = credential("OPENAI_ADMIN_KEY", env_file) or credential("OPENAI_API_KEY", env_file)
    if not key:
        raise LookupError("нет OPENAI_ADMIN_KEY")
    url = (f"{OPENAI_COSTS}?start_time={int(since_ms // 1000)}"
           f"&bucket_width=1d&limit={limit}")
    data = http_json(url, {"Authorization": f"Bearer {key}"}, timeout=timeout)
    total = 0.0
    for bucket in data.get("data") or []:
        for item in bucket.get("results") or []:
            amount = item.get("amount") or {}
            if str(amount.get("currency") or "usd").lower() != "usd":
                continue
            value = amount.get("value")
            if isinstance(value, (int, float)):
                total += float(value)
    return total, bool(data.get("has_more"))


def _openai_spend_only(env_file: dict[str, str], base: str) -> dict:
    """Без опорного остатка показываем хотя бы расход за 30 дней."""
    if not (credential("OPENAI_ADMIN_KEY", env_file)
            or credential("OPENAI_API_KEY", env_file)):
        return {"source": "openai", "status": "unknown", "detail": base}
    since = int(time.time() * 1000) - 30 * 86_400_000
    try:
        spent, _more = openai_spend(env_file, since)
    except Exception as error:  # noqa: BLE001 — причина уходит в панель
        return {"source": "openai", "status": "unknown",
                "detail": f"{base}; расход не прочитан: {_openai_reason(error)}"}
    return {"source": "openai", "status": "unknown", "spent_30d": round(spent, 2),
            "detail": f"расход ${spent:.2f} за 30 дн.; остаток — только в браузере"}


def openai_credit(path: Path | None, env_file: dict[str, str] | None = None) -> dict:
    """Остаток OpenAI: опорная сумма из api-credit.json минус расход по Admin API.

    OpenAI не отдаёт остаток по API-ключу, поэтому владелец один раз вводит
    сумму, а вычитаем траты с её даты. Без файла показываем расход за 30 дней
    и честную подпись, что остаток виден только в браузере.
    """
    env = env_file or {}
    if path is not None and path.is_file():
        try:
            entry = json.loads(path.read_text(encoding="utf-8")).get("openai") or {}
        except Exception as error:
            return {"source": "openai", "status": "error", "detail": type(error).__name__}
        balance = entry.get("balanceUSD")
        as_of = entry.get("asOf")
        if not isinstance(balance, (int, float)) or not math.isfinite(balance):
            return _openai_spend_only(env, "остаток не введён")
        if not isinstance(as_of, (int, float)) or as_of <= 0:
            return {"source": "openai", "status": "unknown", "detail": "нет даты опорного остатка"}
    else:
        return _openai_spend_only(env, "нет api-credit.json")

    age_days = (datetime.now(timezone.utc)
                - datetime.fromtimestamp(as_of / 1000, timezone.utc)).days
    when = datetime.fromtimestamp(as_of / 1000, timezone.utc).strftime("%d.%m")
    if credential("OPENAI_ADMIN_KEY", env) or credential("OPENAI_API_KEY", env):
        try:
            spent, more = openai_spend(env, int(as_of))
        except Exception as error:  # noqa: BLE001 — остаток показываем и без расхода
            return {
                "source": "openai",
                "status": "manual",
                "currency": "USD",
                "balance": float(balance),
                "age_days": age_days,
                "detail": f"${float(balance):.2f} на {when}; расход не прочитан: {_openai_reason(error)}",
            }
        detail = f"${float(balance):.2f} на {when} − расход ${spent:.2f} по Admin API"
        if more:
            detail += "; учтены последние 180 дн."
        return {
            "source": "openai",
            "status": "ok",
            "currency": "USD",
            "balance": max(0.0, round(float(balance) - spent, 2)),
            "estimated": True,
            "age_days": age_days,
            "detail": detail,
        }
    return {
        "source": "openai",
        "status": "manual",
        "currency": "USD",
        "balance": float(balance),
        "age_days": age_days,
        "detail": "ручной остаток; OpenAI не отдаёт баланс по обычному ключу",
    }


def office_openai_balance(credit_path: Path | None,
                          env_file: dict[str, str] | None = None) -> dict:
    """Использует тот же снимок OpenAI, который показывает локальный офис."""
    try:
        snapshot = http_json("http://127.0.0.1:4949/api/snapshot", {}, timeout=3)
        entry = next(item for item in snapshot["apiBalances"] if item["provider"] == "openai")
        detail = entry.get("detail", "")
        fetched_at = entry["fetchedAt"]
        if not isinstance(detail, str) or type(fetched_at) not in (float, int):
            raise ValueError("неверный формат снимка")
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        detail = "офис недоступен или не отдал баланс OpenAI"
    else:
        now = datetime.now(timezone.utc).timestamp() * 1000
        amount = entry.get("amount")
        if not 0 <= now - fetched_at <= 10 * 60_000:
            detail = "снимок OpenAI в офисе устарел"
        elif entry.get("status") == "ok" and type(amount) in (int, float) and math.isfinite(amount):
            estimated = entry.get("estimated") is True
            result = {
                "source": "openai",
                "status": "ok",
                "balance": amount,
                "currency": entry.get("currency") or "USD",
                "estimated": estimated,
                "detail": detail,
            }
            # Только успешный расчёт текущего офиса указывает источник расхода.
            if estimated and not detail.endswith(" по Admin API"):
                result["status"] = "manual"
                as_of = entry.get("asOf")
                if type(as_of) in (int, float) and 0 < as_of <= now:
                    result["age_days"] = int((now - as_of) // 86_400_000)
            return result

    fallback = openai_credit(credit_path, env_file)
    fallback["detail"] = f"{detail}; {fallback['detail']}"
    return fallback


def parse_codex_limits(text: str) -> dict | None:
    """Возвращает последние rate_limits из журнала сессии Codex."""
    latest = None
    for line in text.splitlines():
        if "rate_limits" not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload") or {}
        limits = payload.get("rate_limits")
        if isinstance(limits, dict):
            latest = limits
    return latest


def windows_of(limits: dict, now: datetime | None = None) -> list[dict]:
    """Окна лимитов из записи rate_limits; пустой список, если их не передали.

    Окно с прошедшим `resets_at` считается новым: `used_percent` обнуляется, а
    `reset_expired` помечает сброс. Экономика сбрасывает окна в
    `route.fresh_windows`, но панель читает снимок `storage/balances.json`
    напрямую, поэтому старый процент не должен уходить в снимок (T-9000).
    """
    moment = now or datetime.now(timezone.utc)
    windows = []
    for name in ("primary", "secondary"):
        window = limits.get(name)
        if not isinstance(window, dict):
            continue
        resets = window.get("resets_at")
        item = {
            "window": name,
            "used_percent": window.get("used_percent"),
            "window_minutes": window.get("window_minutes"),
            "resets_at": datetime.fromtimestamp(resets, timezone.utc).isoformat() if resets else None,
        }
        resets_at = _iso_moment(item["resets_at"])
        if resets_at is not None and resets_at <= moment:
            item["used_percent"] = 0
            item["reset_expired"] = True
        windows.append(item)
    return windows


def _iso_moment(value: object) -> datetime | None:
    """Момент из ISO-строки; None, если строка пустая или битая."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def codex_age(as_of: str | None, now: datetime | None = None,
              stale_minutes: int = CODEX_STALE_MINUTES) -> dict:
    """Возраст снимка Codex: `age_minutes`, `stale` и сам порог.

    Порог общий с `route.CODEX_STALE_MINUTES`: маршрут и панель должны считать
    устаревший снимок одинаково. Без метки времени снимок считается устаревшим.
    """
    moment = now or datetime.now(timezone.utc)
    stamp = _iso_moment(as_of)
    result = {"age_minutes": None, "stale": True, "stale_after_minutes": int(stale_minutes)}
    if stamp is None:
        return result
    age = int(round((moment - stamp).total_seconds() / 60))
    result["age_minutes"] = age
    result["stale"] = age > int(stale_minutes)
    return result


def codex_live_report(result: dict, now: datetime | None = None) -> dict | None:
    """Чистый разбор `GetAccountRateLimitsResponse` в снимок `codex-plan`.

    Без сети и запуска процессов: годится для тестов. Бакет
    `rateLimitsByLimitId.codex` приоритетнее общего `rateLimits` — он относится
    именно к подписке Codex. `accountId`, токены и прочие служебные поля в снимок
    не попадают; окна переводятся в общий формат `windows_of`, поэтому панель,
    `route.codex_status` и экономика читают живой снимок так же, как журнальный.
    """
    if not isinstance(result, dict):
        return None
    moment = now or datetime.now(timezone.utc)
    snapshot = None
    buckets = result.get("rateLimitsByLimitId")
    if isinstance(buckets, dict):
        bucket = buckets.get("codex")
        if isinstance(bucket, dict):
            snapshot = bucket
    if snapshot is None:
        snapshot = result.get("rateLimits")
    if not isinstance(snapshot, dict):
        return None
    limits: dict[str, dict] = {}
    for name in ("primary", "secondary"):
        raw = snapshot.get(name)
        if not isinstance(raw, dict):
            continue
        resets = raw.get("resetsAt")
        limits[name] = {
            "used_percent": raw.get("usedPercent"),
            "window_minutes": raw.get("windowDurationMins"),
            "resets_at": resets if type(resets) in (int, float) else None,
        }
    windows = windows_of(limits, moment)
    if not windows:
        return None
    as_of = moment.isoformat()
    report = {
        "source": "codex-plan",
        "status": "ok",
        "mode": "app-server",
        "windows": windows,
        "as_of": as_of,
        **codex_age(as_of, moment),
    }
    plan = snapshot.get("planType")
    if isinstance(plan, str) and plan:
        report["plan"] = plan
        report["detail"] = f"живой источник: codex app-server, подписка {plan}"
    else:
        report["detail"] = "живой источник: codex app-server"
    ordinary = result.get("ordinaryUsageAllowed")
    if isinstance(ordinary, bool):
        report["ordinary_usage_allowed"] = ordinary
    return report


def codex_journal_plan(sessions: Path, scan: int = 40, now: datetime | None = None) -> dict:
    """Лимиты подписки Codex из журналов сессий — запасной источник.

    Свежие сессии иногда приходят с пустыми окнами (`primary`/`secondary` = null),
    поэтому идём по журналам от новых к старым и берём первый, где окна заполнены.
    Возраст снимка считается от времени последнего журнала: панель показывает его
    рядом с процентами, чтобы устаревшее значение не выглядело текущим (T-9000).
    """
    moment = now or datetime.now(timezone.utc)
    if not sessions.is_dir():
        return {"source": "codex-plan", "status": "unknown", "detail": "нет каталога журналов",
                **codex_age(None, moment)}
    files = sorted(sessions.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    fallback: dict | None = None
    for path in files[:scan]:
        try:
            limits = parse_codex_limits(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        if not limits:
            continue
        windows = windows_of(limits, moment)
        if windows:
            as_of = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            return {
                "source": "codex-plan",
                "status": "ok",
                "windows": windows,
                "as_of": as_of,
                **codex_age(as_of, moment),
            }
        if fallback is None:
            as_of = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            fallback = {
                "source": "codex-plan",
                "status": "ok",
                "windows": [],
                "credits": limits.get("credits"),
                "as_of": as_of,
                "detail": "свежая сессия не передала проценты окон",
                **codex_age(as_of, moment),
            }
    if fallback is not None:
        return fallback
    return {"source": "codex-plan", "status": "unknown", "detail": "в журналах нет rate_limits",
            **codex_age(None, moment)}


def _stop_codex(proc: subprocess.Popen) -> None:
    """Гасит app-server деревом: cmd → шим → codex.exe (T-9000)."""
    try:
        if proc.stdin is not None:
            proc.stdin.close()
    except Exception:  # noqa: BLE001 — закрытие канала не должно прятать результат
        pass
    try:
        # pythonw has no console to inherit: taskkill needs its own no-window flag.
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:  # noqa: BLE001 — без taskkill гасим сам процесс
        if proc.poll() is None:
            proc.kill()
    try:
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001 — процесс уже мог завершиться
        pass


def _live_failure(reason: str, proc: subprocess.Popen, stderr_tail: list[str]) -> str:
    """Причина сбоя живого пути: коды шима и последняя строка stderr."""
    code = proc.poll()
    if code == 9003:
        return "Happ выключен: шим codex.cmd не запускает Codex"
    if code == 9009:
        return "шим не нашёл codex.exe"
    tail = next((line for line in reversed(stderr_tail) if line.strip()), "")
    text = f"{reason} (код {code})" if code is not None else reason
    return f"{text}: {tail[:200]}" if tail else text


def codex_app_limits(now: datetime | None = None, timeout: int = CODEX_LIVE_TIMEOUT) -> dict:
    """Спросить у codex app-server текущие лимиты: `account/rateLimits/read`.

    По умолчанию — через шим `codex.cmd`; только в отдельном контуре с явной
    настройкой native используется уже выбранный локальный CLI.
    Проверка Happ обязательна для обоих режимов. Глобальные прокси не
    задаются, `auth.json` и токены не читаются. Ответ JSON-RPC отдаётся как есть
    (`result`), разбирает его чистый `codex_live_report`. Любая ошибка — это
    `CodexLiveError`: вызывающий обязан откатиться на журналы. `now` оставлен для
    симметрии с `codex_plan`: время снимка ставит разбор ответа.
    """
    command = codex_live_command()
    if not happ_listening():
        raise CodexLiveError("Happ выключен: нет прокси 127.0.0.1:10809")
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(Path.home()),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as error:
        raise CodexLiveError(f"app-server не запустился: {type(error).__name__}") from error

    lines: queue.Queue = queue.Queue()
    stderr_tail: list[str] = []
    eof = {"count": 0}

    def pump(stream, kind: str) -> None:
        try:
            for raw in stream:
                text = raw.rstrip()
                if kind == "err" and text:
                    stderr_tail.append(text)
                    del stderr_tail[:-20]
                lines.put((kind, text))
        except Exception:  # noqa: BLE001 — поток закрылся вместе с процессом
            pass
        finally:
            lines.put(("eof", kind))

    for stream, kind in ((proc.stdout, "out"), (proc.stderr, "err")):
        threading.Thread(target=pump, args=(stream, kind), daemon=True).start()

    deadline = time.monotonic() + max(1, int(timeout))

    def send(payload: dict) -> None:
        if proc.stdin is None:
            raise CodexLiveError("нет stdin у app-server")
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def wait_for(want_id: int) -> dict | None:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                kind, line = lines.get(timeout=min(0.5, left))
            except queue.Empty:
                if proc.poll() is not None and eof["count"] >= 2:
                    return None
                continue
            if kind == "eof":
                eof["count"] += 1
                continue
            if kind != "out" or not line.startswith("{"):
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict) or message.get("id") != want_id:
                continue
            if message.get("error"):
                raise CodexLiveError(
                    "app-server вернул ошибку: "
                    + json.dumps(message["error"], ensure_ascii=False)[:300])
            return message

    try:
        send({"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "ai-hub-balances", "version": "0.1"}, "capabilities": {}}})
        if wait_for(1) is None:
            raise CodexLiveError(_live_failure("initialize не ответил", proc, stderr_tail))
        send({"id": 2, "method": CODEX_READ_METHOD, "params": {"excludeResetCreditDetails": True}})
        reply = wait_for(2)
        if reply is None:
            raise CodexLiveError(_live_failure(f"{CODEX_READ_METHOD} не ответил", proc, stderr_tail))
        result = reply.get("result")
        if not isinstance(result, dict):
            raise CodexLiveError("app-server не вернул result лимитов")
        return result
    except (OSError, ValueError) as error:
        raise CodexLiveError(f"{type(error).__name__}: {error}"[:300]) from error
    finally:
        _stop_codex(proc)


def codex_journal_fallback(report: dict, reason: str) -> dict:
    """Журнальный снимок с прямой пометкой, что живой источник не ответил."""
    result = dict(report)
    result["mode"] = "journal"
    base = str(report.get("detail") or "").strip()
    result["detail"] = f"{CODEX_LIVE_UNAVAILABLE}: {reason}" + (f"; {base}" if base else "")
    return result


def codex_plan(sessions: Path, scan: int = 40, now: datetime | None = None, *,
               live: bool = False) -> dict:
    """Лимиты подписки Codex: живой app-server, при сбое — журналы.

    По умолчанию (`live=False`) читаются только журналы: так тесты остаются
    герметичными, без сети и запуска процессов. Сборщик `collect` передаёт
    `live=True` и получает снимок `mode=app-server` (`as_of` = сейчас,
    `age_minutes` = 0, `stale=false`); если app-server не ответил, откат на
    журналы виден по `mode=journal` и `detail` «живой источник недоступен».
    """
    moment = now or datetime.now(timezone.utc)
    journal = codex_journal_plan(sessions, scan, moment)
    journal.setdefault("mode", "journal")
    if not live:
        return journal
    try:
        result = codex_app_limits(moment)
    except CodexLiveError as error:
        return codex_journal_fallback(journal, str(error))
    except Exception as error:  # noqa: BLE001 — живой путь не должен ломать сборку
        return codex_journal_fallback(journal, f"{type(error).__name__}: {error}"[:200])
    report = codex_live_report(result, moment)
    if report is None:
        return codex_journal_fallback(journal, "app-server не вернул окна лимитов")
    return report


def parse_subscriptions(text: str) -> list[dict]:
    """Минимальный разбор списка записей YAML без внешних зависимостей."""
    items: list[dict] = []
    current: dict | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            current = {}
            items.append(current)
            stripped = stripped[2:]
        if current is None or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        value = value.strip()
        if value in ("", "null", "~"):
            current[key.strip()] = None
        else:
            current[key.strip()] = value.strip('"').strip("'")
    return items


def parse_frontmatter(text: str) -> dict[str, str]:
    """Поля frontmatter карточки задачи между первыми двумя строками ---."""
    # Единый парсер хаба (I-0036): BOM, кавычки и пустые значения — как в hubio.
    return hubio.parse_frontmatter(text)[0]


def card_section(text: str, heading: str, limit: int = 200) -> str:
    """Первый непустой пункт раздела карточки «## heading» одной строкой.

    Нужно панели, чтобы показать, что ждёт от владельца и какой следующий шаг
    записан в карточке плана. Заголовок ищется целиком, чтобы «Следующий шаг» не
    совпал с «Следующие шаги».
    """
    if not heading:
        return ""
    heading_re = re.compile(rf"^##\s+{re.escape(heading)}\s*$")
    collecting = False
    for raw in text.splitlines():
        line = raw.strip()
        if not collecting:
            if heading_re.match(line):
                collecting = True
            continue
        if line.startswith("## "):
            break
        if not line:
            continue
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
        return line[:limit].strip()
    return ""


CARD_TIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})")
CLOSE_ACTIONS = ("завершена", "завершена с ошибкой", "отменена",
                 "статус → COMPLETED", "статус → CANCELLED", "статус → FAILED")


def card_timestamp(text: str) -> int | None:
    """Локальная метка карточки «YYYY-MM-DD HH:MM» в секундах."""
    if not isinstance(text, str):
        return None
    match = CARD_TIME_RE.match(text.strip())
    if not match:
        return None
    try:
        return int(datetime.strptime(f"{match.group(1)} {match.group(2)}", "%Y-%m-%d %H:%M").timestamp())
    except ValueError:
        return None


def closed_dates(journal: Path | None = None) -> dict[str, dict]:
    """Закрытие задач из журнала команд: {T-XXXX: {"ts", "at"}}."""
    path = journal or (HUB / "storage" / "journal.jsonl")
    result: dict[str, dict] = {}
    if not path.is_file():
        return result
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        action = str(record.get("action") or "")
        task = str(record.get("task") or "")
        if not task.startswith("T-") or not any(key in action for key in CLOSE_ACTIONS):
            continue
        stamp = card_timestamp(str(record.get("ts") or ""))
        if stamp:
            result[task] = {"ts": stamp, "at": str(record.get("ts") or "")}
    return result


def recent_tasks(tasks_dir: Path, limit: int = 0, closed: dict | None = None,
                 cards: list | None = None) -> dict:
    """Карточки задач для панели; limit <= 0 отдаёт все, чтобы кнопка «все» искала по архиву."""
    if not tasks_dir.is_dir():
        return {"status": "unknown", "detail": "нет каталога tasks", "items": []}
    closed = close_map(closed)
    cards = _read_cards(tasks_dir) if cards is None else cards
    items = [task_item(meta, path, closed) for meta, path in cards if meta.get("id")]
    items.sort(key=lambda item: (item.get("created") or "", item.get("id") or ""), reverse=True)
    shown = items if limit <= 0 else items[:limit]
    return {"status": "ok", "items": shown, "total": len(items)}


def _read_cards(tasks_dir: Path) -> list[tuple[dict, Path]]:
    """Один проход по карточкам: и свежий список, и открытые берутся отсюда."""
    cards: list[tuple[dict, Path]] = []
    for path in tasks_dir.glob("T-*.md"):
        try:
            meta = parse_frontmatter(path.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        if meta.get("id"):
            cards.append((meta, path))
    return cards


def close_map(closed: dict | None) -> dict:
    return closed if closed is not None else closed_dates()


def task_item(meta: dict, path: Path, closed: dict) -> dict:
    task = meta.get("id", "")
    shut = closed.get(task) or {}
    return {
        "id": task,
        "title": meta.get("title", ""),
        "status": meta.get("status", ""),
        "project": meta.get("project", ""),
        "assignee": meta.get("assignee", ""),
        "created": meta.get("created", ""),
        "closed": shut.get("at", ""),
        "closed_ts": shut.get("ts"),
        "path": f"tasks/{path.name}",
        "open": f"task context {task}",
        **({"wait": {"kind": "event", "reason": meta["wait_reason"],
                     "since": meta.get("wait_since", ""), "until": meta.get("wait_due", "")}}
           if meta.get("status") == "RUNNING" and meta.get("wait_reason") else {}),
    }


OPEN_STATUSES = (
    "BLOCKED", "WAITING_APPROVAL", "REVIEW", "RUNNING", "QUEUED", "PLANNING", "DEFERRED",
)


def open_tasks(tasks_dir: Path, limit: int = 30, closed: dict | None = None,
               cards: list | None = None) -> dict:
    """Незавершённые карточки: всё, что ещё ждёт решения, проверки или работы."""
    if not tasks_dir.is_dir():
        return {"status": "unknown", "detail": "нет каталога tasks", "items": []}
    closed = close_map(closed)
    order = {status: index for index, status in enumerate(OPEN_STATUSES)}
    cards = _read_cards(tasks_dir) if cards is None else cards
    items = []
    for meta, path in cards:
        status = meta.get("status", "")
        if status not in order:
            continue
        items.append(task_item(meta, path, closed))
    # Сначала свежие сверху, затем устойчиво группируем по важности статуса.
    items.sort(key=lambda item: (item.get("created") or "", item.get("id") or ""), reverse=True)
    items.sort(key=lambda item: order[item["status"]])
    return {"status": "ok", "items": items[:limit], "total": len(items)}


PLAN_STATUSES_OPEN = ("DRAFT", "ACTIVE")
# Отложенные планы не смешиваются с очередью решений: у них своя секция панели,
# иначе семь старых PAUSED вытесняют живые DRAFT/ACTIVE (product check, указание владельца).
PLAN_STATUSES_PAUSED = ("PAUSED",)
# Закрытые планы не занимают очередь решений, но должны быть видны в архиве:
# вкладка «Последние» показывает их рядом с живыми, свежими сверху.
PLAN_STATUSES_CLOSED = ("DONE", "REJECTED", "CANCELLED")

# Кого ждёт план, если карточка не уточняет это сама:
# кто («owner» — владелец, «agent» — агент) и что от него нужно.
PLAN_WAITING = {
    "DRAFT": ("owner", "решение: согласовать план, отложить или отклонить"),
    "ACTIVE": ("agent", "выполнить следующую задачу плана"),
    "PAUSED": ("owner", "решение: возобновить, отклонить или оставить на паузе"),
}


def plan_waiting(meta: dict, text: str) -> dict:
    """Чего ждёт план: раздел «Нужно от владельца» сильнее вывода из статуса.

    Раздел нужен для случаев, которых нет в статусе: выдать ключ, включить
    доступ, запустить команду. Если его нет — работаем по статусу.
    """
    note = card_section(text, "Нужно от владельца")
    if note:
        return {"on": "owner", "text": note}
    if meta.get("status") == "ACTIVE" and meta.get("wait_reason"):
        return {"on": "event", "text": meta["wait_reason"]}
    status = meta.get("status", "")
    who, what = PLAN_WAITING.get(status, ("agent", ""))
    return {"on": who, "text": what}


def first_unchecked_step(text: str, limit: int = 200) -> str:
    """Первый невыполненный пункт раздела «Шаги» одной строкой."""
    collecting = False
    for raw in text.splitlines():
        line = raw.strip()
        if line == "## Шаги":
            collecting = True
            continue
        if collecting and line.startswith("## "):
            break
        if collecting and re.match(r"^-\s*\[ \]\s*", line):
            return re.sub(r"^-\s*\[ \]\s*", "", line)[:limit].strip()
    return ""


# План и его задачи — одно дело: если задачу плана уже ведут, план нельзя
# показывать черновиком или отложенным (product check, замечание владельца 10.12.2026).
# Здесь считается фактическая работа по плану, а карточка плана остаётся как есть:
# согласование статуса — решение владельца, панель только показывает правду.
PLAN_WORK_LABELS = {
    "running": "выполняется",
    "waiting": "в ожидании события",
    "review": "на приёмке",
    "approval": "ждёт согласования",
    "blocked": "заблокировано",
    "queued": "поставлено, работа не начата",
    "done": "задачи выполнены",
}


def plan_work(task_status: dict, ids: list[str]) -> dict:
    """Факт работы по плану: статусы связанных задач и что показать владельцу.

    `task_status` — id задачи → статус карточки. `running` и `review` важнее
    собственного статуса плана: начатая работа и приёмка результата — это
    текущая ситуация, а `DRAFT`/`PAUSED` в карточке часто устарели.
    """
    groups = {"running": [], "waiting": [], "review": [], "approval": [], "blocked": [], "queued": []}
    done = 0
    for task_id in ids:
        stage = task_status.get(task_id)
        if stage == "COMPLETED":
            done += 1
        elif stage == "RUNNING":
            groups["running"].append(task_id)
        elif stage == "WAITING_EVENT":
            groups["waiting"].append(task_id)
        elif stage == "REVIEW":
            groups["review"].append(task_id)
        elif stage == "WAITING_APPROVAL":
            groups["approval"].append(task_id)
        elif stage == "BLOCKED" or stage == "FAILED":
            groups["blocked"].append(task_id)
        elif stage in ("QUEUED", "PLANNING"):
            groups["queued"].append(task_id)
    if groups["running"]:
        state = "running"
    elif groups["review"]:
        state = "review"
    elif groups["waiting"]:
        state = "waiting"
    elif groups["approval"]:
        state = "approval"
    elif groups["blocked"]:
        state = "blocked"
    elif groups["queued"]:
        state = "queued"
    elif done:
        state = "done"
    else:
        state = ""
    work = {
        "state": state,
        "running": groups["running"],
        "review": groups["review"],
        "waiting": groups["waiting"],
        "approval": groups["approval"],
        "blocked": groups["blocked"],
        "queued": groups["queued"],
        "done": done,
        "total": len(ids),
    }
    if state:
        shown = groups[state] if groups.get(state) else []
        work["label"] = (f"{PLAN_WORK_LABELS[state]} {', '.join(shown)}".strip()
                         if shown else PLAN_WORK_LABELS[state])
    return work


def plan_effective_status(status: str, work: dict) -> str:
    """Статус для показа: начатая работа и приёмка перекрывают DRAFT/PAUSED."""
    state = work.get("state") if work else ""
    if status in ("DONE", "CANCELLED", "REJECTED"):
        return status
    if state == "running":
        return "ACTIVE"
    if state == "review":
        return "REVIEW"
    return status


def open_plans(plans_dir: Path, limit: int = 20, tasks_dir: Path | None = None,
               task_status: dict | None = None) -> dict:
    """Планы, которые ещё ждут решения или работы (D-033), и архив последних.

    В `items` — DRAFT и ACTIVE: они занимают верх панели. Закрытые (DONE),
    отклонённые (REJECTED) и отменённые (CANCELLED) в очередь не попадают, но
    отдаются в `recent` вместе с живыми: вкладка «Последние» показывает все
    планы свежими сверху (T-9000), как «Последние» у задач. Отложенные (PAUSED)
    идут отдельным списком `paused`: владелец должен видеть, какие планы стоят
    и ждут его решения, но они не должны вытеснять живые (T-9000). У каждого
    плана отдаётся, кого он ждёт (`waiting`), первый невыполненный шаг и
    фактическая работа по связанным задачам (`work`). Если задача плана уже в
    работе или на приёмке, план показывается по ней (`effective`), а не по
    устаревшему `DRAFT`/`PAUSED` (T-9000).
    """
    if not plans_dir.is_dir():
        return {"status": "unknown", "detail": "нет каталога plans", "items": [],
                "paused": {"items": [], "total": 0},
                "recent": {"items": [], "total": 0}}
    if task_status is None and tasks_dir is not None and Path(tasks_dir).is_dir():
        task_status = {meta.get("id", ""): ("WAITING_EVENT" if meta.get("status") == "RUNNING" and meta.get("wait_reason") else meta.get("status", ""))
                       for meta, _path in _read_cards(Path(tasks_dir))}
    task_status = task_status or {}
    order = {status: index for index, status in enumerate(PLAN_STATUSES_OPEN)}
    items = []
    paused = []
    recent = []
    for path in plans_dir.glob("P-*.md"):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        meta = parse_frontmatter(text)
        status = meta.get("status", "")
        if not meta.get("id"):
            continue
        linked = [value for value in re.findall(
            r"(?<![\w-])T-\d+(?![\w-])", meta.get("tasks", ""))]
        work = plan_work(task_status, linked)
        event_wait = status == "ACTIVE" and bool(meta.get("wait_reason")) and not card_section(text, "Нужно от владельца")
        effective = "WAITING" if event_wait else plan_effective_status(status, work)
        if status in order or effective in order:
            target = items
        elif status in PLAN_STATUSES_PAUSED or effective in PLAN_STATUSES_PAUSED:
            target = paused
        else:
            target = None
        closed = status in PLAN_STATUSES_CLOSED
        waiting = plan_waiting(meta, text)
        # Идущая работа важнее устаревшего «нужно от владельца»: пока задачу
        # ведут, от владельца ничего не требуется. У закрытого плана нечего
        # ждать и нечего предлагать следующим шагом — это архив, а не очередь.
        if closed:
            waiting = {"on": "", "text": ""}
        elif event_wait:
            pass
        elif work["state"] == "running":
            waiting = {"on": "agent", "text": work["label"]}
        elif work["state"] == "review":
            waiting = {"on": "owner", "text": f"принять результат: {', '.join(work['review'])}"}
        item = {
            "id": meta.get("id", ""),
            "title": meta.get("title", ""),
            "status": status,
            # Статус для показа: работа по задачам плана перекрывает карточку.
            "effective": effective,
            "project": meta.get("project", ""),
            "level": meta.get("level", ""),
            "created": meta.get("created", ""),
            "path": f"plans/{path.name}",
            "open": f"plan show {meta.get('id')}",
            # Связанные задачи в порядке поля `tasks:`: вкладка «Проекты» строит
            # из них эпик и показывает первый невыполненный шаг.
            "tasks": linked,
            "next_step": "" if closed else first_unchecked_step(text),
            "waiting": waiting,
            **({"wait": {"kind": "event", "reason": meta["wait_reason"],
                         "since": meta.get("wait_since", ""), "until": meta.get("wait_due", "")}}
               if event_wait else {}),
            # Фактическая работа: что из плана уже делают.
            "work": work,
            # Расхождение карточки и факта — показываем, а не прячем.
            "status_note": (f"в карточке {status}" if effective != status else ""),
        }
        if target is not None:
            target.append(item)
        recent.append(item)
    # Сначала те, что стоят из-за владельца; внутри — старые сверху, затем по статусу.
    items.sort(key=lambda item: (item.get("created") or "", item.get("id") or ""))
    items.sort(key=lambda item: order.get(item["effective"], len(order)))
    items.sort(key=lambda item: 0 if item["waiting"]["on"] == "owner" else 1)
    # Отложенные: сначала те, что ждут владельца, внутри — самые давние.
    paused.sort(key=lambda item: (item.get("created") or "", item.get("id") or ""))
    paused.sort(key=lambda item: 0 if item["waiting"]["on"] == "owner" else 1)
    # Последние: все планы, включая закрытые, — новые сверху, как у задач.
    recent.sort(key=lambda item: (item.get("created") or "", item.get("id") or ""), reverse=True)
    return {
        "status": "ok",
        "items": items[:limit],
        "total": len(items),
        "owner_total": sum(1 for item in items if item["waiting"]["on"] == "owner"),
        "paused": {"items": paused[:limit], "total": len(paused)},
        "recent": {"items": recent, "total": len(recent)},
    }


def days_until(day: str | None, today: date | None = None) -> int | None:
    if not day:
        return None
    try:
        target = date.fromisoformat(str(day))
    except ValueError:
        return None
    return (target - (today or date.today())).days


def subscriptions(path: Path) -> dict:
    if not path.is_file():
        return {"source": "subscriptions", "status": "unknown", "detail": "нет config/subscriptions.yaml"}
    items = parse_subscriptions(path.read_text(encoding="utf-8"))
    result = []
    for item in items:
        renewal = (item.get("renewal") or "auto").strip().lower()
        result.append({
            "name": item.get("name"),
            "provider": item.get("provider"),
            "plan": item.get("plan"),
            "paid_until": item.get("paid_until"),
            "paid_days_left": days_until(item.get("paid_until")),
            "next_payment": item.get("next_payment"),
            "renewal": renewal,
            "cancelled_on": item.get("cancelled_on"),
            "amount": float(item["amount"]) if item.get("amount") else None,
            "currency": item.get("currency"),
            "note": item.get("note"),
            "days_left": days_until(item.get("next_payment")),
        })
    return {"source": "subscriptions", "status": "manual", "items": result}


def vpn_status(port: int = VPN_PORT, timeout: float = 0.4) -> dict:
    """Состояние локального прокси Happ: слушает ли порт.

    Проверка локальная (TCP-подключение к 127.0.0.1), наружу ничего не уходит.
    Happ нужен только Codex: клиент OpenAI ходит через 10809, остальные клиенты
    хаба (DSH, шлюз, офис, скрипты) работают напрямую и от VPN не зависят.
    """
    listening = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            listening = True
    except OSError:
        listening = False
    return {
        "happ": {
            "port": port,
            "listening": listening,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "codex_available": listening,
        }
    }


def collect(env_file_path: Path, openai_credit_path: Path | None,
            tasks_limit: int = 0, open_limit: int = 30,
            plans_limit: int = 20, *, office_openai: bool = False) -> dict:
    env_file = load_env_file(env_file_path)
    closed = closed_dates()
    collectors = (
        ("deepseek", lambda: deepseek_balance(env_file)),
        ("polza", lambda: polza_balance(env_file)),
    )
    if zai_enabled():
        collectors += (("zai", lambda: zai_plan(env_file)),)
    if office_openai:
        read_openai = lambda path: office_openai_balance(path, env_file)
    else:
        read_openai = lambda path: openai_credit(path, env_file)
    collectors += (
        ("openai", lambda: read_openai(openai_credit_path)),
        ("codex-plan", lambda: codex_plan(CODEX_SESSIONS, live=True)),
        ("subscriptions", lambda: subscriptions(SUBSCRIPTIONS)),
    )
    sources, errors = [], []
    for name, func in collectors:
        try:
            sources.append(func())
        except Exception as error:  # noqa: BLE001 — один источник не роняет сборку
            detail = f"{type(error).__name__}: {error}"[:300]
            sources.append({"source": name, "status": "error", "detail": detail})
            errors.append({"source": name, "error": detail})
    health = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": {item["source"]: {"status": item.get("status"),
                                     "detail": item.get("detail", "")} for item in sources},
        "errors": errors,
    }
    save_json_atomic(HUB / "storage" / "panel-health.json", health)
    return {
        "generated_at": health["generated_at"],
        "sources": sources,
        "collector_errors": errors,
        "vpn": vpn_status(),
        "tasks": recent_tasks(HUB / "tasks", tasks_limit, closed),
        "open_tasks": open_tasks(HUB / "tasks", open_limit, closed),
        "plans": open_plans(HUB / "plans", plans_limit, tasks_dir=HUB / "tasks"),
    }


def save_json_atomic(path: Path, data: dict) -> None:
    hubio.write_json_atomic(path, data)


def render_table(report: dict) -> str:
    lines = [f"собрано: {report['generated_at']}", ""]
    if "sources" not in report:
        tasks = report.get("tasks", {})
        opened = report.get("open_tasks", {})
        plans = report.get("plans", {})
        lines.append(f"Задачи: показано {len(tasks.get('items', []))} из {tasks.get('total', 0)}, "
                     f"незавершённых {opened.get('total', 0)}")
        if plans:
            lines.append(f"Планы: ждут решения или работы {plans.get('total', 0)}, "
                         f"из них владельца {plans.get('owner_total', 0)}")
        return "\n".join(lines)
    vpn = report.get("vpn") or {}
    happ = vpn.get("happ") or {}
    if happ:
        state = "включён, Codex доступен" if happ.get("listening") else "выключен, Codex недоступен"
        lines.append(f"Happ (127.0.0.1:{happ.get('port')}): {state}")
        lines.append("")
    for item in report["sources"]:
        source = item["source"]
        status = item["status"]
        if source == "deepseek":
            lines.append(f"DeepSeek API: {item.get('balance', '—')} {item.get('currency', '')} ({status})")
        elif source == "polza":
            if status == "ok":
                lines.append(f"Polza.AI: доступно {item.get('available')} RUB из {item.get('balance')} RUB"
                             f" (резерв {item.get('reserved')})")
            else:
                lines.append(f"Polza.AI: {item.get('detail', status)}")
        elif source == "zai":
            lines.append(f"Z.ai Coding Plan: {item.get('detail', status)} ({status})")
        elif source == "openai":
            detail = item.get("detail") or status
            if status in ("ok", "manual"):
                prefix = "≈ " if status == "ok" and item.get("estimated") else ""
                amount = f"{prefix}{item['balance']} {item['currency']}"
                lines.append(f"OpenAI API: {amount} ({detail})")
            else:
                lines.append(f"OpenAI API: {detail}")
        elif source == "codex-plan":
            if status != "ok":
                lines.append(f"Codex подписка: {item.get('detail', status)}")
            else:
                origin = "живой app-server" if item.get("mode") == "app-server" else "журналы"
                lines.append(f"Codex подписка: {origin}, данные от {item.get('as_of') or '—'}")
                for window in item["windows"]:
                    lines.append(f"Codex {window['window']}: занято {window['used_percent']}%"
                                 f" из {window['window_minutes']} мин, сброс {window['resets_at']}")
        elif source == "subscriptions":
            for entry in item.get("items", []):
                left = entry.get("days_left")
                when = f"осталось {left} дн." if left is not None else "срок уточнить"
                lines.append(f"Подписка {entry.get('name')}: {when}, оплата {entry.get('next_payment') or '—'}")
    return "\n".join(lines)


def tasks_report(root: Path | None = None, tasks_limit: int = 0, open_limit: int = 30,
                 plans_limit: int = 20) -> dict:
    """Список задач, открытых планов и архива последних — без сетевых запросов.

    Один сборщик для задания «AI-Hub tasks» и для hub.py: после смены статуса
    карточки hub.py пересобирает storage/tasks.json сразу, не дожидаясь
    минутного тика Планировщика.
    """
    hub = Path(root) if root else HUB
    tasks_dir = hub / "tasks"
    closed = closed_dates(hub / "storage" / "journal.jsonl")
    cards = _read_cards(tasks_dir) if tasks_dir.is_dir() else None
    task_status = {meta.get("id", ""): ("WAITING_EVENT" if meta.get("status") == "RUNNING" and meta.get("wait_reason") else meta.get("status", "")) for meta, _path in cards or []}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tasks": recent_tasks(tasks_dir, tasks_limit, closed, cards=cards),
        "open_tasks": open_tasks(tasks_dir, open_limit, closed, cards=cards),
        # Планы показываются по факту: начатая задача перекрывает DRAFT/PAUSED.
        "plans": open_plans(hub / "plans", plans_limit, task_status=task_status),
    }


def write_tasks_cache(target: Path, root: Path | None = None) -> Path:
    """Атомарно переписать storage/tasks.json в том же формате, что у задания."""
    target = Path(target)
    report = tasks_report(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    hubio.write_json_atomic(target, report)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Балансы, лимиты и сроки оплаты")
    parser.add_argument("--json", action="store_true", help="вывести JSON вместо таблицы")
    parser.add_argument("--out", default=None, help="записать JSON в файл (например, storage/balances.json)")
    parser.add_argument("--env-file", default=str(HUB / ".env"), help="файл с ключами (значения не печатаются)")
    parser.add_argument("--office-openai", action="store_true",
                        help="брать OpenAI из снимка локального офиса")
    parser.add_argument("--openai-credit", default=None, help="путь к api-credit.json локального офиса")
    parser.add_argument("--tasks-limit", type=int, default=0,
                        help="сколько карточек задач отдавать панели (0 — все)")
    parser.add_argument("--open-limit", type=int, default=30, help="сколько незавершённых карточек отдавать панели")
    parser.add_argument("--plans-limit", type=int, default=20, help="сколько планов, ждущих решения или работы, отдавать панели")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tasks-only", action="store_true",
                        help="только карточки задач и открытые планы, без сетевых запросов (для частого обновления)")
    mode.add_argument("--local-only", action="store_true",
                      help="карточки и сроки подписок без чтения ключей и сетевых запросов")
    args = parser.parse_args(argv)

    if args.tasks_only or args.local_only:
        report = tasks_report(None, args.tasks_limit, args.open_limit, args.plans_limit)
        if args.local_only:
            report["sources"] = [subscriptions(SUBSCRIPTIONS)]
    else:
        credit_path = Path(args.openai_credit) if args.openai_credit else (
            HUB / "storage" / "habblaud-home" / "api-credit.json")
        report = collect(Path(args.env_file), credit_path, args.tasks_limit, args.open_limit,
                         args.plans_limit, office_openai=args.office_openai)

    if args.out:
        target = Path(args.out)
        if not target.is_absolute():
            target = HUB / target
        hubio.write_json_atomic(target, report)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render_table(report))
    return 1 if report.get("collector_errors") else 0


if __name__ == "__main__":
    sys.exit(main())
