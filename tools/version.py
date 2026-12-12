#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Версия AI-Hub и проверка обновлений.

Версия хранится в VERSION (SemVer, например 0.1.0). Источник обновлений —
GitHub-репозиторий из config/version.json (поле repo, формат owner/name).
Проверка сначала пробует git-теги локального клона (работает и для приватного
репозитория с сохранёнными учётными данными), затем GitHub API с токеном из
окружения GITHUB_TOKEN/GH_TOKEN. Результат пишется в storage/version.json,
его читает рабочая панель.

Использование:
    py -3 -B tools/version.py show
    py -3 -B tools/version.py check
    py -3 -B tools/version.py check --json
    py -3 -B tools/version.py state
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
VERSION_FILE = HUB / "VERSION"
CONFIG_FILE = HUB / "config" / "version.json"
STATE_FILE = HUB / "storage" / "version.json"
SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def read_current() -> str:
    try:
        text = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"
    match = SEMVER.match(text)
    return text if match else (text or "0.0.0")


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = SEMVER.match(str(text or "").strip())
    return tuple(int(part) for part in match.groups()) if match else None


def read_config() -> dict:
    try:
        payload = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def write_state(payload: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def _git(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    env.setdefault("GCM_INTERACTIVE", "never")
    return subprocess.run(
        ["git", "-C", str(HUB), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=env, check=False,
    )


def latest_from_git() -> dict | None:
    if not (HUB / ".git").exists():
        return None
    remote = _git(["remote", "get-url", "origin"])
    if remote.returncode != 0 or not remote.stdout.strip():
        return None
    fetch = _git(["fetch", "--tags", "--quiet", "--force", "origin"], timeout=30)
    if fetch.returncode != 0:
        return None
    tags = _git(["tag", "--list", "v*", "--sort=-v:refname"])
    if tags.returncode != 0:
        return None
    for line in tags.stdout.splitlines():
        tag = line.strip()
        if parse_version(tag):
            return {"latest": tag.lstrip("v"), "tag": tag, "source": "git",
                    "url": "", "notes": "", "published_at": ""}
    return None


def latest_from_api(repo: str, api: str) -> dict | None:
    if not repo:
        return None
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "ai-hub-version-check"}
    if token:
        headers["Authorization"] = "Bearer " + token
    base = (api or "https://api.github.com").rstrip("/")
    for endpoint, kind in ((f"{base}/repos/{repo}/releases/latest", "release"),
                           (f"{base}/repos/{repo}/tags?per_page=20", "tags")):
        request = urllib.request.Request(endpoint, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError):
            continue
        if kind == "release" and isinstance(data, dict):
            tag = str(data.get("tag_name") or "")
            if parse_version(tag):
                return {"latest": tag.lstrip("v"), "tag": tag, "source": "github",
                        "url": data.get("html_url") or "", "notes": data.get("body") or "",
                        "published_at": data.get("published_at") or ""}
        if kind == "tags" and isinstance(data, list):
            versions = [str(item.get("name") or "") for item in data if isinstance(item, dict)]
            versions = [item for item in versions if parse_version(item)]
            if versions:
                versions.sort(key=lambda item: parse_version(item), reverse=True)
                tag = versions[0]
                return {"latest": tag.lstrip("v"), "tag": tag, "source": "github",
                        "url": f"https://github.com/{repo}/releases/tag/{tag}",
                        "notes": "", "published_at": ""}
    return None


def check() -> dict:
    current = read_current()
    config = read_config()
    latest = latest_from_git() or latest_from_api(str(config.get("repo") or ""),
                                                  str(config.get("api") or ""))
    current_key = parse_version(current)
    state = {
        "schema": 1,
        "current": current,
        "latest": latest["latest"] if latest else current,
        "update_available": bool(latest and current_key and parse_version(latest["latest"]) > current_key),
        "checked_at": now_iso(),
        "source": latest["source"] if latest else "none",
        "url": latest["url"] if latest else "",
        "notes": latest["notes"] if latest else "",
        "published_at": latest["published_at"] if latest else "",
        "error": "" if latest else "не удалось проверить обновления (нет git-remote или доступа к GitHub)",
    }
    write_state(state)
    return state


def cmd_show() -> int:
    print(read_current())
    return 0


def cmd_check(as_json: bool) -> int:
    state = check()
    if as_json:
        print(json.dumps(state, ensure_ascii=False, indent=2))
    else:
        print(f"AI-Hub {state['current']}")
        if state["update_available"]:
            print(f"Доступно обновление: {state['latest']}" + (f" — {state['url']}" if state["url"] else ""))
        elif state["error"]:
            print("Обновления: " + state["error"])
        else:
            print("Обновлений нет")
    return 0


def cmd_state(as_json: bool) -> int:
    try:
        payload = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload.get("current") or read_current())
        if payload.get("update_available"):
            print("доступно " + str(payload.get("latest") or ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Версия AI-Hub и проверка обновлений")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="показать текущую версию")
    check_parser = sub.add_parser("check", help="проверить обновления и записать storage/version.json")
    check_parser.add_argument("--json", action="store_true")
    state_parser = sub.add_parser("state", help="показать последний результат проверки")
    state_parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "show":
        return cmd_show()
    if args.command == "check":
        return cmd_check(args.json)
    return cmd_state(args.json)


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
