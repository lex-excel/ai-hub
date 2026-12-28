#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Мастер первой настройки AI-Hub: знакомство с пользователем и подключение проектов.

Что делает:
1. Проверяет окружение (Python, Git, Node.js, pnpm, профили DeepSeek Harness).
2. Собирает ответы пользователя: имя, язык, роль, детализация, название
   рабочего пространства, каталоги с проектами, каталог резервных копий.
3. Находит проекты в указанных каталогах (Git, package.json, pyproject и т. п.),
   определяет стек и remote без учётных данных и создаёт паспорта
   ``projects/<slug>/PROJECT.md`` по шаблону ``projects/_TEMPLATE``.
4. Пишет личные значения только в личный слой: ``storage/onboarding.json``,
   ``knowledge/facts/owner-profile.md``, ``config/branding.json``.
5. Показывает, что доступно сейчас (провайдеры и маршруты через
   ``tools/available.py``) и что ввести дальше.

Правила:
- секреты не читаются и не печатаются: из ``.env`` берутся только имена переменных;
- повторный запуск идемпотентен: файл перезаписывается только при изменении;
- есть неинтерактивный режим ``--answers``/``--yes`` для установки и тестов;
- без сети и без правок политик безопасности.

Использование:
    py -3 -B tools/onboard.py                     # диалог
    py -3 -B tools/onboard.py --answers me.json   # ответы из файла
    py -3 -B tools/onboard.py --yes               # значения по умолчанию
    py -3 -B tools/onboard.py --check             # проверить, что уже настроено
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HUB = Path(os.environ.get("AI_HUB_ROOT") or Path(__file__).resolve().parent.parent).resolve()
if str(HUB / "tools") not in sys.path:
    sys.path.insert(0, str(HUB / "tools"))

import hubio  # noqa: E402  — атомарная запись и чтение JSON

SCHEMA = 1
STATE_FILE = Path("storage") / "onboarding.json"
PROFILE_FILE = Path("knowledge") / "facts" / "owner-profile.md"
BRAND_FILE = Path("config") / "branding.json"
PROJECTS_DIR = Path("projects")
TEMPLATE_DIR = PROJECTS_DIR / "_TEMPLATE"

LANGUAGES = {"ru": "по-русски", "en": "in English"}
DETAILS = {"short": "кратко", "full": "подробно, с обоснованием"}
LEVELS = ("L0", "L1", "L2", "L3", "L4")

# Каталоги, в которые скан не заходит: это не проекты пользователя.
SKIP_DIRS = {
    "node_modules", "dist", "build", "out", "bin", "obj", "target", "coverage",
    "venv", ".venv", "env", "__pycache__", ".idea", ".vscode", ".next", ".nuxt",
    "tmp", "temp", ".tmp", "storage", "backups", "artifacts", ".pytest_cache",
}
# Файлы, по которым каталог считается проектом.
PROJECT_FILES = (
    "package.json", "pyproject.toml", "setup.py", "requirements.txt", "go.mod",
    "Cargo.toml", "composer.json", "pom.xml", "build.gradle", "Makefile",
    "AGENTS.md", "PROJECT.md", "cordis.yml", "docker-compose.yml",
)
PROJECT_SUFFIXES = (".csproj", ".sln", ".xcodeproj", ".uproject")

TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}

DEFAULT_BRAND = {"name": "AI-Hub", "mark": "aihub"}


class AnswersError(ValueError):
    """Ответы не годятся: лучше остановиться до записи файлов."""


def _clean(value, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def slugify(text, limit: int = 40, fallback: str = "project") -> str:
    """Идентификатор проекта: строчные латинские буквы, цифры, дефисы."""
    plain = "".join(TRANSLIT.get(char, char) for char in str(text or "").lower())
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
    return (slug[:limit].strip("-") or fallback)


def normalize_answers(data) -> dict:
    """Проверить и привести ответы к одному виду (плоский и вложенный формат)."""
    if not isinstance(data, dict):
        raise AnswersError("Ответы должны быть объектом JSON")
    person = data.get("person") or {}
    brand = data.get("brand") or {}
    projects = data.get("projects") or {}
    if not isinstance(person, dict) or not isinstance(brand, dict) or not isinstance(projects, dict):
        raise AnswersError("Поля person, brand и projects должны быть объектами")
    language = _clean(person.get("language") or data.get("language") or "ru", 8)
    if language not in LANGUAGES:
        raise AnswersError("Язык: ru или en")
    detail = _clean(person.get("detail") or data.get("detail") or "full", 8)
    if detail not in DETAILS:
        raise AnswersError("Детализация: short или full")
    level = _clean(data.get("level") or "L1", 2).upper()
    if level not in LEVELS:
        raise AnswersError("Уровень: L0…L4")
    roots = projects.get("roots")
    if roots is None:
        roots = data.get("roots") or data.get("scan") or []
    if isinstance(roots, str):
        roots = [part for part in re.split(r"[;\n]+", roots) if part.strip()]
    if not isinstance(roots, list):
        raise AnswersError("projects.roots должен быть списком путей")
    backup = _clean(data.get("backup_root") or projects.get("backup_root") or "", 400)
    mark = _clean(brand.get("mark") or data.get("mark") or "", 30)
    return {
        "schema": SCHEMA,
        "person": {
            "name": _clean(person.get("name") or data.get("name") or "", 80),
            "language": language,
            "detail": detail,
            "role": _clean(person.get("role") or data.get("role") or "", 200),
        },
        "brand": {
            "name": _clean(brand.get("name") or data.get("brand_name") or "", 60) or DEFAULT_BRAND["name"],
            "mark": slugify(mark or brand.get("name") or "", 20, fallback="") or DEFAULT_BRAND["mark"],
        },
        "roots": [str(Path(_clean(item, 400)).expanduser()) for item in roots if _clean(item, 400)],
        "include": [slugify(item, 40) for item in (projects.get("include") or []) if _clean(item, 60)],
        "skip": [slugify(item, 40) for item in (projects.get("skip") or []) if _clean(item, 60)],
        "backup_root": str(Path(backup).expanduser()) if backup else "",
        "level": level,
    }


def default_roots(home: Path | None = None) -> list[str]:
    """Обычные каталоги с проектами: только существующие."""
    home = home or Path.home()
    candidates = [home / "Projects", home / "projects", home / "dev", home / "source",
                  home / "Documents" / "Projects", home / "work"]
    return [str(path) for path in candidates if path.is_dir()]


# ------------------------------------------------------------------ окружение

def _node_version() -> str:
    node = shutil.which("node")
    if not node:
        return ""
    try:
        result = subprocess.run([node, "--version"], capture_output=True, text=True,
                                timeout=5, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    return (result.stdout or "").strip()


def detect_environment(hub: Path | None = None, home: Path | None = None) -> dict:
    """Что есть на машине. Секреты не читаются: только наличие файлов и программ."""
    hub = Path(hub or HUB)
    home = home or Path.home()
    dsh_home = Path(os.environ.get("DSH_HOME") or home / ".dsh")
    profiles = []
    profiles_dir = dsh_home / "profiles"
    if profiles_dir.is_dir():
        profiles = sorted(path.name for path in profiles_dir.iterdir() if path.is_dir())
    return {
        "python": sys.version.split()[0],
        "git": shutil.which("git") is not None,
        "node": _node_version(),
        "pnpm": shutil.which("pnpm") is not None,
        "dsh_home": str(dsh_home),
        "dsh_profiles": profiles,
        "env_file": (hub / ".env").exists(),
    }


def provider_report(hub: Path | None = None, level: str = "L1") -> dict:
    """Доступность провайдеров и маршрутов через tools/available.py (без сети)."""
    hub = Path(hub or HUB)
    empty = {"providers": [], "routes": [], "summary": {}, "error": ""}
    try:
        import available
        snapshot = available.snapshot(
            level=level,
            env_path=hub / ".env",
            providers_path=hub / "config" / "providers.yaml",
            routes_path=hub / "config" / "routes.yaml",
            balances_path=hub / "storage" / "balances.json",
        )
    except Exception as exc:  # noqa: BLE001 — мастер не должен падать из-за реестра
        empty["error"] = f"реестр недоступен: {type(exc).__name__}"
        return empty
    providers = []
    for item in snapshot.get("providers") or []:
        providers.append({
            "name": item.get("name", ""),
            "available": bool(item.get("available")),
            "status": item.get("status") or "",
            "billing": item.get("billing") or "",
            "reason": item.get("reason") or "",
            "action": item.get("action") or "",
        })
    routes = [{"route": item.get("route", ""), "available": bool(item.get("available")),
               "reason": item.get("reason") or ""}
              for item in snapshot.get("routes") or []]
    return {"providers": providers, "routes": routes,
            "summary": snapshot.get("summary") or {}, "error": ""}


# ------------------------------------------------------------------ проекты

def _has_git(path: Path) -> bool:
    return (path / ".git").exists()


def is_project(path: Path) -> bool:
    """Похоже ли, что каталог — самостоятельный проект, а не папка внутри него."""
    if not path.is_dir():
        return False
    try:
        if _has_git(path):
            return True
        if any((path / name).exists() for name in PROJECT_FILES):
            return True
        for item in path.iterdir():
            if item.is_file() and item.suffix in PROJECT_SUFFIXES:
                return True
    except OSError:
        return False
    return False


def _readme_summary(path: Path, limit: int = 240) -> str:
    """Первое осмысленное предложение из README: назначение проекта."""
    for name in ("README.md", "readme.md", "Readme.md", "README.rst", "README.txt"):
        candidate = path / name
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")[:8000]
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "!", "<", "|", "```", "[!", ">", "[_")):
                continue
            line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
            line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
            line = re.sub(r"[*_`]+", "", line).strip()
            if len(line) >= 20:
                return line[:limit]
    return ""


def sanitize_remote(url: str) -> str:
    """URL remote без учётных данных: токен из https://user:token@host не сохраняется."""
    return re.sub(r"(://)[^/@]*@", r"\1", str(url or "").strip())[:300]


def _git_remote(path: Path) -> str:
    """remote.origin.url без учётных данных: токены из URL не сохраняются."""
    git = shutil.which("git")
    if not git:
        return ""
    try:
        result = subprocess.run([git, "-C", str(path), "config", "--get", "remote.origin.url"],
                                capture_output=True, text=True, timeout=5,
                                encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    return sanitize_remote(result.stdout)


def _stack(path: Path) -> list[str]:
    """Короткий список технологий по файлам в корне проекта."""
    checks = [
        ("package.json", "Node.js"), ("pyproject.toml", "Python"), ("requirements.txt", "Python"),
        ("setup.py", "Python"), ("go.mod", "Go"), ("Cargo.toml", "Rust"),
        ("composer.json", "PHP"), ("pom.xml", "Java"), ("build.gradle", "Java/Kotlin"),
        ("docker-compose.yml", "Docker"), ("Makefile", "Make"),
    ]
    stack = [label for name, label in checks if (path / name).exists()]
    items = path.iterdir() if path.is_dir() else []
    for item in items:
        if not item.is_file():
            continue
        if item.suffix == ".csproj" and ".NET" not in stack:
            stack.append(".NET")
        if item.suffix == ".sln" and "Visual Studio" not in stack:
            stack.append("Visual Studio")
    return stack


def describe_project(path: Path) -> dict:
    """Что известно о проекте по его каталогу: имя, стек, remote, назначение."""
    return {
        "slug": slugify(path.name),
        "name": path.name,
        "path": str(path),
        "stack": _stack(path),
        "remote": _git_remote(path),
        "purpose": _readme_summary(path),
        "git": _has_git(path),
    }


def discover_projects(roots, limit: int = 20, depth: int = 2) -> list[dict]:
    """Найти проекты в каталогах пользователя. Внутрь проекта скан не заходит."""
    found: list[dict] = []
    seen: set[str] = set()

    used: set[str] = set()

    def unique_slug(base: str) -> str:
        slug, index = base, 2
        while slug in used:
            slug = f"{base}-{index}"
            index += 1
        used.add(slug)
        return slug

    def walk(path: Path, level: int) -> None:
        if len(found) >= limit:
            return
        try:
            resolved = path.resolve()
        except OSError:
            return
        if str(resolved) in seen:
            return
        seen.add(str(resolved))
        if is_project(path):
            candidate = describe_project(path)
            candidate["slug"] = unique_slug(candidate["slug"])
            found.append(candidate)
            return
        if level >= depth:
            return
        try:
            children = sorted(child for child in path.iterdir()
                              if child.is_dir() and child.name not in SKIP_DIRS
                              and not child.name.startswith((".", "_")))
        except OSError:
            return
        for child in children:
            walk(child, level + 1)

    for root in roots or []:
        base = Path(root).expanduser()
        if base.is_dir():
            walk(base, 0)
    return found[:limit]


# ------------------------------------------------------------------ запись

def _template_text(name: str, slug: str) -> str:
    path = TEMPLATE_DIR / name
    try:
        return path.read_text(encoding="utf-8-sig").replace("<PROJECT_NAME>", slug)
    except OSError:
        return ""


def passport_text(project: dict, when: str) -> str:
    """Паспорт проекта: шапка с рабочей папкой (её читает панель) и факты."""
    purpose = project.get("purpose") or "Опишите, что делает проект и зачем он нужен."
    stack = project.get("stack") or []
    lines = [
        f"# PROJECT.md — {project['slug']}",
        "",
        f"- Рабочая папка: `{project['path']}`",
        "",
        "## Назначение",
        purpose,
        "",
        "## Границы",
        "- Входит: работа по этому проекту.",
        "- Не входит: (уточните по мере задач).",
        "",
        "## Ключевые документы",
        "- STATE.md — текущее состояние и контрольные точки",
        "- DECISIONS.md — принятые решения",
        "",
    ]
    if stack:
        lines += ["## Стек инструментов", "- " + ", ".join(stack), ""]
    lines += [
        "## Как подключён",
        f"- Обнаружен мастером первой настройки {when}.",
        f"- Git: {'есть' if project.get('git') else 'нет'}",
    ]
    if project.get("remote"):
        lines.append(f"- Remote: `{project['remote']}`")
    lines.append("")
    return "\n".join(lines)


def _profile_text(data: dict, when: str) -> str:
    person = data["person"]
    rows = [f"- Имя: {person['name']}" if person["name"] else "- Имя: (не указано)",
            f"- Язык общения: {LANGUAGES[person['language']]}",
            f"- Детализация ответов: {DETAILS[person['detail']]}"]
    if person["role"]:
        rows.append(f"- Чем занимается: {person['role']}")
    rows.append(f"- Название пространства: {data['brand']['name']}")
    if data.get("backup_root"):
        rows.append(f"- Каталог резервных копий: {data['backup_root']}")
    if data.get("projects"):
        rows.append("- Подключённые проекты: " + ", ".join(
            f"{item['slug']} (`{item['path']}`)" for item in data["projects"]))
    return "\n".join([
        "---",
        "title: Профиль владельца — первая настройка",
        "type: fact",
        f"updated: {when[:10]}",
        "source: мастер первой настройки tools/onboard.py; ответы владельца",
        "---",
        "Личные предпочтения, полученные при первой настройке. Их читают агенты,",
        "чтобы не переспрашивать одно и то же. Секретов здесь нет.",
        "",
        *rows,
        "",
    ])


def _brand_text(data: dict) -> dict:
    return {"schema": 1, "name": data["brand"]["name"], "mark": data["brand"]["mark"]}


def _read_state(hub: Path) -> dict:
    data = hubio.read_json_or(hub / STATE_FILE, None)
    return data if isinstance(data, dict) else {}


def _merge_projects(existing: list, found: list) -> list:
    """Старые проекты не теряются: скан только добавляет и обновляет пути."""
    by_slug = {item.get("slug"): dict(item) for item in existing if item.get("slug")}
    for item in found:
        slug = item.get("slug")
        if not slug:
            continue
        if slug in by_slug:
            by_slug[slug].update({"path": item.get("path") or by_slug[slug].get("path")})
        else:
            by_slug[slug] = dict(item)
    return [by_slug[slug] for slug in sorted(by_slug)]


def _write_if_changed(hub: Path, relative: Path, content: str, changed: list) -> None:
    if _content_differs(hub, relative, content):
        hubio.write_text_atomic(hub / relative, content)
        changed.append(relative.as_posix())


def _content_differs(hub: Path, relative: Path, content: str) -> bool:
    try:
        current = (hub / relative).read_text(encoding="utf-8-sig")
    except OSError:
        return True
    return current != content


def _json_text(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _write_json_if_changed(hub: Path, relative: Path, data: dict, changed: list) -> None:
    _write_if_changed(hub, relative, _json_text(data), changed)


def plan_files(hub: Path, answers: dict, found: list[dict]) -> dict:
    """Какие файлы и с каким содержимым должен получить личный слой."""
    state = _read_state(hub)
    when = datetime.now().astimezone().isoformat(timespec="seconds")
    projects = _merge_projects(state.get("projects") or [], found)
    data = {
        "schema": SCHEMA,
        "created": state.get("created") or when,
        "updated": when,
        "completed": True,
        "person": answers["person"],
        "brand": answers["brand"],
        "backup_root": answers["backup_root"],
        "level": answers["level"],
        "projects": [{"slug": item["slug"], "path": item["path"], "passport":
                      f"projects/{item['slug']}/PROJECT.md"} for item in projects],
    }
    return {"state": data, "projects": projects, "when": when}


def apply(hub: Path | None = None, answers: dict | None = None,
          found: list[dict] | None = None) -> dict:
    """Записать личный слой. Возвращает отчёт: что изменилось и что уже было.

    Идемпотентность: содержимое сравнивается с текущим, поэтому повторный запуск
    с теми же ответами не переписывает файлы и не двигает отметку времени.
    """
    hub = Path(hub or HUB)
    if answers is None:
        answers = normalize_answers({})
    if found is None:
        found = discover_projects(answers["roots"])
    plans = plan_files(hub, answers, found)
    when = plans["when"]
    existing = _read_state(hub)

    state = dict(plans["state"])
    if existing.get("completed"):
        state["updated"] = existing.get("updated") or state["created"]

    pending: list[tuple[Path, str]] = [
        (PROFILE_FILE, _profile_text(plans["state"], when)),
    ]
    skipped: list[str] = []
    brand = _brand_text(answers)
    if brand["name"] == DEFAULT_BRAND["name"] and (hub / BRAND_FILE).exists():
        skipped.append(BRAND_FILE.as_posix())  # имя по умолчанию не затирает своё
    else:
        pending.append((BRAND_FILE, _json_text(brand)))
    for project in plans["projects"]:
        target = PROJECTS_DIR / project["slug"] / "PROJECT.md"
        if (hub / target).exists():
            skipped.append(target.as_posix())  # паспорт пользователя не перезаписываем
            continue
        for name in ("AGENTS.md", "STATE.md", "DECISIONS.md"):
            text = _template_text(name, project["slug"])
            if text:
                pending.append((PROJECTS_DIR / project["slug"] / name, text))
        pending.append((target, passport_text(project, when)))

    changed = [relative.as_posix() for relative, content in pending
               if _content_differs(hub, relative, content)]
    if changed or _content_differs(hub, STATE_FILE, _json_text(state)):
        state["updated"] = when
        _write_json_if_changed(hub, STATE_FILE, state, changed)
    for relative, content in pending:
        if relative.as_posix() in changed:
            hubio.write_text_atomic(hub / relative, content)

    return {
        "state": state,
        "projects": plans["projects"],
        "changed": changed,
        "skipped": skipped,
        "environment": detect_environment(hub),
        "providers": provider_report(hub, answers["level"]),
    }


# ------------------------------------------------------------------ отчёт

def render(report: dict) -> str:
    state = report.get("state") or {}
    env = report.get("environment") or {}
    person = state.get("person") or {}
    brand = state.get("brand") or {}
    providers = report.get("providers") or {}
    projects = report.get("projects") or []

    dsh = ", ".join(env.get("dsh_profiles") or []) or "не найден"
    lines = [
        f"AI-Hub — первая настройка ({datetime.now().astimezone().strftime('%d.%m.%Y %H:%M')})",
        "",
        "Окружение:",
        f"  Python {env.get('python', '?')} · Git {'есть' if env.get('git') else 'НЕТ'} · "
        f"Node {env.get('node') or 'НЕТ'} · pnpm {'есть' if env.get('pnpm') else 'нет'}",
        f"  DeepSeek Harness: профили {dsh}",
        f"  .env: {'есть' if env.get('env_file') else 'нет — создайте из .env.example'}",
        "",
        "Пользователь:",
        f"  {person.get('name') or 'имя не указано'} · "
        f"{LANGUAGES.get(person.get('language'), '?')} · "
        f"{DETAILS.get(person.get('detail'), '?')}"
        + (f" · {person['role']}" if person.get("role") else ""),
        f"  Пространство: {brand.get('name') or DEFAULT_BRAND['name']}",
    ]
    if state.get("backup_root"):
        lines.append(f"  Резервные копии: {state['backup_root']}")
    lines.append("")
    lines.append(f"Проекты подключены ({len(projects)}):")
    if projects:
        for item in projects:
            lines.append(f"  {item['slug']}: {item['path']}")
    else:
        lines.append("  нет — укажите каталоги с проектами (--scan или в ответах)")
    lines.append("")
    if providers.get("error"):
        lines.append(f"Доступность: {providers['error']}")
    else:
        summary = providers.get("summary") or {}
        lines.append(f"Доступность (уровень {state.get('level') or 'L1'}): "
                     f"провайдеры {summary.get('providers_available', 0)}/"
                     f"{summary.get('providers_total', 0)}, "
                     f"маршруты {summary.get('routes_available', 0)}/"
                     f"{summary.get('routes_total', 0)}")
        for item in providers.get("providers") or []:
            mark = "ok" if item.get("available") else "--"
            tail = item.get("action") or item.get("reason") or ""
            lines.append(f"  [{mark}] {item['name']}: {tail}".rstrip())
    lines.append("")
    changed = report.get("changed") or []
    skipped = report.get("skipped") or []
    lines.append("Записано: " + (", ".join(changed) if changed else "изменений нет"))
    if skipped:
        lines.append("Уже было (не тронуто): " + ", ".join(skipped))
    lines += [
        "",
        "Дальше:",
        "  1. Core работает без API-ключей и без профиля Harness.",
        "  2. Проверка: python tools\\hub.py doctor --core",
        "  3. Панель: python -B integrations/web-panel/server.py --root . --port 8765",
        "     Откройте http://127.0.0.1:8765/ (только локально).",
        "     По желанию подключите один ИИ-клиент; ключи в .env нужны только для выбранного API.",
        "     Harness-профиль только по явному выбору: setup-home.ps1 -InstallProfile (см. docs/INSTALL.md).",
        "  4. Задачи: python tools\\hub.py task new \"...\" --project "
        + (projects[0]["slug"] if projects else "general"),
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ диалог

def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        return default
    return answer or default


def interview(hub: Path | None = None, home: Path | None = None) -> dict:
    """Диалог знакомства. Пустой ответ принимает значение по умолчанию."""
    hub = Path(hub or HUB)
    home = home or Path.home()
    existing = _read_state(hub)
    old = existing.get("person") or {}
    print("Мастер первой настройки AI-Hub. Enter — принять значение в квадратных скобках.")
    name = _ask("Как вас зовут", old.get("name") or "")
    language = _ask("Язык общения (ru/en)", old.get("language") or "ru").lower()
    role = _ask("Чем занимаетесь (кратко)", old.get("role") or "")
    detail = _ask("Показывать результат (short/full)", old.get("detail") or "full").lower()
    brand = _ask("Название рабочего пространства", (existing.get("brand") or {}).get("name") or "AI-Hub")
    roots = _ask("Каталоги с проектами через ;", ";".join(
        existing.get("roots") or default_roots(home)))
    backup = _ask("Каталог резервных копий (можно пропустить)",
                  existing.get("backup_root") or str(home / "AI-Hub-backups"))
    answers = normalize_answers({
        "person": {"name": name, "language": language, "role": role, "detail": detail},
        "brand": {"name": brand},
        "roots": roots,
        "backup_root": backup,
    })
    found = discover_projects(answers["roots"])
    if found:
        print(f"\nНайдено проектов: {len(found)}")
        for index, item in enumerate(found, 1):
            stack = f" ({', '.join(item['stack'])})" if item["stack"] else ""
            print(f"  {index}. {item['name']}{stack} — {item['path']}")
        choice = _ask("Подключить все? (да / номера через запятую / нет)", "да").lower()
        if choice in ("нет", "no", "n"):
            answers["include"] = []
            found = []
        elif choice not in ("да", "yes", "y", "все", ""):
            keep = {int(part) for part in re.findall(r"\d+", choice)}
            found = [item for index, item in enumerate(found, 1) if index in keep]
    return {"answers": answers, "found": found}


# ------------------------------------------------------------------ CLI

def run(argv=None, hub: Path | None = None) -> int:
    """Точка входа: используется и из CLI, и из hub.py setup, и из тестов."""
    hub = Path(hub or HUB)
    parser = argparse.ArgumentParser(description="Мастер первой настройки AI-Hub")
    parser.add_argument("--answers", help="файл JSON с ответами (неинтерактивный режим)")
    parser.add_argument("--yes", action="store_true", help="принять значения по умолчанию")
    parser.add_argument("--check", action="store_true", help="только проверить настройку")
    parser.add_argument("--json", action="store_true", help="машинный вывод")
    parser.add_argument("--scan", action="append", default=[], help="каталог с проектами")
    parser.add_argument("--name", default="", help="имя пользователя")
    parser.add_argument("--role", default="", help="чем занимается пользователь")
    parser.add_argument("--brand", default="", help="название рабочего пространства")
    parser.add_argument("--language", default="", choices=["", "ru", "en"])
    parser.add_argument("--detail", default="", choices=["", "short", "full"])
    parser.add_argument("--backup-root", default="", help="каталог резервных копий")
    parser.add_argument("--level", default="L1", choices=list(LEVELS))
    parser.add_argument("--no-projects", action="store_true", help="не искать проекты")
    parser.add_argument("--quiet", action="store_true", help="только итог")
    args = parser.parse_args(argv)

    try:
        if args.check:
            return _check(hub, args)
        if args.answers:
            try:
                data = json.loads(Path(args.answers).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                raise AnswersError(f"Не читаются ответы: {exc}")
            answers = normalize_answers(data)
            answers["level"] = args.level
            found = [] if args.no_projects else discover_projects(answers["roots"])
        elif args.yes or not sys.stdin.isatty():
            answers = normalize_answers({
                "person": {"name": args.name, "role": args.role,
                           "language": args.language or "ru", "detail": args.detail or "full"},
                "brand": {"name": args.brand},
                "roots": args.scan or default_roots(),
                "level": args.level,
                "backup_root": args.backup_root,
            })
            found = [] if args.no_projects else discover_projects(answers["roots"])
        else:
            answers = normalize_answers({
                "person": {"name": args.name, "role": args.role,
                           "language": args.language, "detail": args.detail},
                "brand": {"name": args.brand},
                "roots": args.scan,
                "level": args.level,
                "backup_root": args.backup_root,
            })
            if not args.name and not args.scan:
                dialog = interview(hub)
                answers = dialog["answers"]
                found = dialog["found"]
            else:
                found = [] if args.no_projects else discover_projects(answers["roots"])
    except AnswersError as exc:
        print(f"Ошибка ответов: {exc}", file=sys.stderr)
        return 2

    report = apply(hub, answers, found)
    report["answers"] = answers
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print(render(report))
    else:
        print("Настройка сохранена: " + (", ".join(report["changed"]) or "изменений нет"))
    return 0


def _check(hub: Path, args) -> int:
    """Проверка без записи: настроено ли, на месте ли файлы, что доступно."""
    state = _read_state(hub)
    env = detect_environment(hub)
    providers = provider_report(hub, args.level)
    missing = [path for path, relative in (
        ("state", STATE_FILE), ("профиль", PROFILE_FILE)) if not (hub / relative).exists()]
    data = {
        "configured": bool(state.get("completed")) and not missing,
        "missing": missing,
        "person": (state.get("person") or {}).get("name", ""),
        "projects": len(state.get("projects") or []),
        "environment": env,
        "providers": providers,
    }
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        mark = "ok" if data["configured"] else "нет"
        print(f"Первая настройка: {mark}")
        if missing:
            print("  не хватает: " + ", ".join(missing))
        print(f"  пользователь: {data['person'] or 'не указан'}; проектов: {data['projects']}")
        print(f"  Python {env['python']}, Git {'есть' if env['git'] else 'НЕТ'}, "
              f"профили DSH: {', '.join(env['dsh_profiles']) or 'нет'}")
        print(f"  .env: {'есть' if env['env_file'] else 'нет'}")
        if not providers.get("error"):
            summary = providers.get("summary") or {}
            print(f"  провайдеры {summary.get('providers_available', 0)}/"
                  f"{summary.get('providers_total', 0)}, маршруты "
                  f"{summary.get('routes_available', 0)}/{summary.get('routes_total', 0)}")
    return 0 if data["configured"] else 1


def _utf8() -> None:
    """Консоль Windows по умолчанию cp1251 — иначе кириллица и «·» ломают печать."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 — печать не должна падать
            pass


def main(argv=None) -> int:
    _utf8()
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
