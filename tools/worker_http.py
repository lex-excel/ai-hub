#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Исполнитель OpenAI-совместимых провайдеров для delegate.py (T-0151).

Читает готовый промпт задания из stdin, отправляет его выбранной модели и
печатает одну JSON-строку с ответом. Ключ берётся из .env хаба самим воркером:
дочернее окружение delegate не содержит секретов (см. _child_env).

Провайдеры:
    polza  — https://polza.ai/api/v1/chat/completions, ключ POLZA_API_KEY;
    zai    — https://api.z.ai/api/coding/paas/v4/chat/completions (OpenAI-совместимый
             coding-эндпоинт плана GLM), ключ ZAI_PLAN_API_KEY (T-0165);

Использование:
    py -3 -B tools/worker_http.py --provider polza --model openai/gpt-5.6-sol < prompt.md

Код возврата: 0 — ответ получен, 2 — ошибка (причина в JSON и stderr).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
ENV_FILE = HUB / ".env"
POLZA_URL = "https://polza.ai/api/v1/chat/completions"
ZAI_URL = "https://api.z.ai/api/coding/paas/v4/chat/completions"
# провайдер -> (адрес, имя переменной с ключом в .env)
PROVIDERS = {
    "polza": (POLZA_URL, "POLZA_API_KEY"),
    "zai": (ZAI_URL, "ZAI_PLAN_API_KEY"),
}
DEFAULT_MAX_TOKENS = 8192


class WorkerError(RuntimeError):
    """Запрос к провайдеру не выполнен."""


def read_env(path: Path = ENV_FILE) -> dict[str, str]:
    """KEY=VALUE из .env: значения нужны воркеру, но никогда не печатаются."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise WorkerError(f"не прочитан {path.name}: {error}") from error
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        result[name] = value.strip().strip('"').strip("'")
    return result


def _post_json(url: str, payload: dict, *, headers: dict | None = None,
               timeout: int = 600) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:600]
        raise WorkerError(f"HTTP {error.code}: {detail}") from error
    except urllib.error.URLError as error:
        raise WorkerError(f"сеть недоступна: {error.reason}") from error
    except TimeoutError as error:
        raise WorkerError(f"таймаут {timeout} с") from error
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise WorkerError(f"ответ не JSON: {raw[:200]}") from error
    if not isinstance(data, dict):
        raise WorkerError("ответ не объект JSON")
    return data


def _content(message: dict) -> str:
    content = (message or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [item.get("text") for item in content
                 if isinstance(item, dict) and isinstance(item.get("text"), str)]
        return "\n".join(parts)
    return ""


def call_polza(model: str, prompt: str, env: dict[str, str], *, timeout: int,
               max_tokens: int, provider: str = "polza") -> dict:
    url, key_name = PROVIDERS[provider]
    key = env.get(key_name, "").strip()
    if not key:
        raise WorkerError(f"нет {key_name} в .env")
    data = _post_json(url, {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
    }, headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    if data.get("error"):
        raise WorkerError(f"провайдер: {data['error']}")
    choices = data.get("choices") or []
    message = (choices[0] or {}).get("message") if choices else {}
    text = _content(message)
    if not text.strip():
        reasoning = (message or {}).get("reasoning") or (message or {}).get("reasoning_content")
        if reasoning:
            raise WorkerError("весь лимит ушёл в reasoning; увеличьте --max-tokens")
        raise WorkerError("провайдер вернул пустой ответ")
    return {
        "provider": provider,
        "model": data.get("model") or model,
        "text": text,
        "usage": data.get("usage") or {},
    }


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — печать не должна падать
        pass
    parser = argparse.ArgumentParser(description="OpenAI-совместимый исполнитель")
    parser.add_argument("--provider", required=True, choices=tuple(PROVIDERS))
    parser.add_argument("--model", required=True)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    args = parser.parse_args(argv)

    try:
        prompt = sys.stdin.read()
        if not prompt.strip():
            raise WorkerError("пустой промпт в stdin")
        env = read_env()
        result = call_polza(args.model, prompt, env, timeout=args.timeout,
                            max_tokens=args.max_tokens, provider=args.provider)
    except WorkerError as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        print(f"worker_http: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
