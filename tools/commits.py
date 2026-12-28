#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Автоматические коммиты после завершения задач AI-Hub.

Зачем: закрытая задача должна сама оставлять след в истории Git — с номером,
заголовком, результатом и списком файлов. Сообщение собирается из карточки,
проверки безопасности выполняются до `git commit`, push не делается никогда.

Правила:
- сообщение — `T-XXXX: заголовок`, тело — результат и файлы, трейлеры `Task/Type/Level/Files`;
- секреты, runtime-каталоги и пути из `blocked_paths` в коммит не попадают;
- ошибка коммита не отменяет закрытие задачи: причина печатается и пишется в журнал;
- хуки `pre-commit` и `commit-msg` ставятся командой `install-hooks`.

Примеры:
  python tools/commits.py status
  python tools/commits.py auto T-0090 --dry-run
  python tools/commits.py auto T-0090 --paths tools/hub.py docs/COMMITS.md
  python tools/commits.py check
  python tools/commits.py install-hooks
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import hubio

HUB = Path(os.environ.get("AI_HUB_ROOT") or Path(__file__).resolve().parent.parent)
CONFIG_FILE = HUB / "config" / "commits.json"
TASKS_DIR = HUB / "tasks"
HOOK_MARKER = "# managed by AI-Hub tools/commits.py"

SUBJECT_RE = re.compile(
    r"^(?:T-\d{4,}(?:[–-]T-\d{4,})?|"
    r"feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(?:\([^)]+\))?!?\s*[:：]\s+\S|^Merge\b|^Revert\b"
)
TASK_TRAILER_RE = re.compile(r"^Task:\s+T-\d{4,}\s*$", re.M)

DEFAULT_CONFIG = {
    "version": 1,
    "enabled": True,
    "auto_after_complete": True,
    "auto_after_fail": False,
    "scope": "all",          # all | staged | paths
    "prefer_staged": True,
    "subject_limit": 96,
    "max_files": 300,
    "max_body_chars": 1200,
    "max_listed_files": 25,
    "secret_scan": True,
    "blocked_paths": [
        ".env", ".venv/", "storage/", "backups/", "artifacts/", ".obsidian/",
        "input/", "config/auto-reserve.json",
        ".zcode/", "node_modules/", "__pycache__/", ".tmp/", ".git/",
    ],
    "blocked_suffixes": [".pem", ".key", ".pfx", ".p12", ".kdbx", ".db",
                         ".sqlite", ".log", ".pyc"],
    "blocked_names": ["id_rsa", "id_ed25519", ".netrc", "credentials"],
    "allow_paths": [],
}

# Machine-local input and paid-reserve state are never shareable, including
# when a local config replaces blocked_paths or supplies allow_paths.
HARD_BLOCKED_PATHS = ("input/", "config/auto-reserve.json")

# Высокоточные признаки секретов. Общие словари вроде "password=" сюда не входят:
# они дают ложные срабатывания на тестах и документации. Совпадения маскируются.
SECRET_PATTERNS = [
    ("приватный ключ", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("ключ OpenAI/DeepSeek", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("токен GitHub", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("токен GitHub", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}")),
    ("токен Slack", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}")),
    ("ключ AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("ключ Google", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("токен GitLab", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("токен Hugging Face", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("токен npm", re.compile(r"\bnpm_[A-Za-z0-9]{30,}")),
]


class GitError(RuntimeError):
    pass


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def _utf8_console() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_config(root: Path | None = None) -> dict:
    path = (root or HUB) / "config" / "commits.json"
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return cfg
    if isinstance(data, dict):
        for key, value in data.items():
            if key in cfg and isinstance(value, list) and isinstance(cfg[key], list):
                cfg[key] = value
            elif key in cfg:
                cfg[key] = value
            else:
                cfg[key] = value
    return cfg


def _root(root: Path | str | None) -> Path:
    return Path(root).resolve() if root else HUB.resolve()


def find_task_file(task_id: str, root: Path | None = None) -> Path | None:
    if not re.fullmatch(r"T-[0-9]{4,}", task_id or ""):
        return None
    matches = sorted(_root(root).joinpath("tasks").glob(f"{task_id}-*.md"))
    matches += sorted(_root(root).joinpath("tasks").glob(f"{task_id}.md"))
    return matches[0] if len(matches) == 1 else None


def read_card(path: Path) -> tuple[dict, str]:
    # Единый reader хаба (I-0036): BOM, кавычки и пустые значения.
    return hubio.read_card(path)


def section(body: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}[ \t]*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1).strip() if m else ""


def run_git(root: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    command = ["git", "-C", str(root), *args]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return subprocess.CompletedProcess(command, 127, "", "git не найден в PATH")
    if check and result.returncode:
        raise GitError((result.stderr or result.stdout).strip() or f"git {' '.join(args)}")
    return result


def repo_root(root: Path) -> Path | None:
    result = run_git(root, "rev-parse", "--show-toplevel")
    if result.returncode:
        return None
    text = result.stdout.strip()
    return Path(text).resolve() if text else None


def same_path(a: Path | str, b: Path | str) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def rules_start(root: Path) -> str:
    """Первый коммит с трейлером `Task:` — с него действуют правила D-032.

    Более ранняя история не проверяется: исправить её можно только перезаписью,
    а amend/rebase инструмент не делает.
    """
    log = run_git(root, "log", "--format=%H%x00%B%x00%x1e")
    if log.returncode:
        return ""
    boundary = ""
    for record in [item for item in log.stdout.split("\x1e") if item.strip()]:
        fields = record.split("\0")
        if len(fields) >= 2 and TASK_TRAILER_RE.search(fields[1]):
            boundary = fields[0].strip()
    return boundary


def git_dir(root: Path) -> Path | None:
    result = run_git(root, "rev-parse", "--absolute-git-dir")
    if result.returncode:
        return None
    text = result.stdout.strip()
    return Path(text) if text else None


def hooks_path(root: Path) -> Path | None:
    directory = git_dir(root)
    if not directory:
        return None
    configured = run_git(root, "config", "--get", "core.hooksPath")
    if configured.returncode == 0 and configured.stdout.strip():
        custom = Path(configured.stdout.strip())
        return custom if custom.is_absolute() else (root / custom)
    return directory / "hooks"


def split_nul(text: str) -> list[str]:
    return [item for item in text.split("\0") if item]


def _letter(code: str) -> str:
    for char in code:
        if char not in " ?!":
            return char
    return "?"


def changed_entries(root: Path) -> list[dict]:
    result = run_git(root, "status", "--porcelain=v1", "-z", "-uall")
    if result.returncode:
        raise GitError(result.stderr.strip() or "git status")
    items = result.stdout.split("\0")
    entries: list[dict] = []
    i = 0
    while i < len(items):
        item = items[i]
        if not item:
            i += 1
            continue
        code, path = item[:2], item[3:]
        old = None
        if "R" in code or "C" in code:
            old = items[i + 1] if i + 1 < len(items) else None
            i += 2
        else:
            i += 1
        letter = "A" if code == "??" else _letter(code)
        entries.append({"code": code, "path": path, "old": old, "letter": letter})
    return entries


def staged_paths(root: Path, *pathspec: str) -> list[str]:
    # Include both sides of a rename; a prohibited old path must not vanish.
    args = ["--literal-pathspecs", "diff", "--cached", "--no-renames", "--name-only", "-z"]
    if pathspec:
        args.extend(["--", *pathspec])
    result = run_git(root, *args)
    if result.returncode:
        raise GitError(result.stderr.strip() or "git diff --cached")
    return split_nul(result.stdout)


def ignored_paths(root: Path, paths: list[str]) -> set[str]:
    """Пути, которые Git не отслеживает по правилам `.gitignore`.

    С выпуска 0.2.0 карточки задач, планы и знания — личный слой вне Git.
    Такой файл нельзя добавлять в индекс: `git add` отказывается, и закрытие
    задачи печатало ошибку автокоммита (найдено в T-0175).

    `core.quotepath=false` обязателен: иначе Git цитирует пути с кириллицей
    и сравнение с исходным путём не срабатывает.
    """
    if not paths:
        return set()
    result = run_git(root, "-c", "core.quotepath=false", "check-ignore", "--", *paths)
    if result.returncode not in (0, 1):
        return set()
    return {line.strip() for line in (result.stdout or "").splitlines() if line.strip()}


def hard_blocked_reason(rel: str) -> str | None:
    low = rel.replace("\\", "/").removeprefix("./").lower()
    for prefix in HARD_BLOCKED_PATHS:
        item = prefix.rstrip("/")
        if low == item or low.startswith(item + "/"):
            return f"локальный путь {prefix} запрещён без исключений"
    return None


def blocked_reason(rel: str, cfg: dict) -> str | None:
    hard = hard_blocked_reason(rel)
    if hard:
        return hard
    path = rel.replace("\\", "/")
    if path.startswith("./"):
        path = path[2:]
    low = path.lower()
    for allow in cfg.get("allow_paths") or []:
        allowed = str(allow).replace("\\", "/").lower().rstrip("/")
        if low == allowed or low.startswith(allowed + "/"):
            return None
    for prefix in cfg.get("blocked_paths") or []:
        item = str(prefix).replace("\\", "/").lower().rstrip("/")
        if low == item or low.startswith(item + "/"):
            return f"запрещённый путь {prefix}"
    name = low.rsplit("/", 1)[-1]
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "файл окружения (.env)"
    for suffix in cfg.get("blocked_suffixes") or []:
        if name.endswith(str(suffix).lower()):
            return f"запрещённое расширение {suffix}"
    for blocked_name in cfg.get("blocked_names") or []:
        if name == str(blocked_name).lower():
            return f"запрещённое имя файла {blocked_name}"
    return None


def _mask(fragment: str) -> str:
    head = fragment[:8]
    return f"{head}…({len(fragment)} симв.)"


def secret_findings(text: str) -> list[str]:
    findings = []
    for label, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            findings.append(f"{label}: {_mask(match.group(0))}")
    return findings


def _added_lines(diff_text: str) -> list[str]:
    lines = []
    for line in diff_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            lines.append(line[1:])
    return lines


def staged_diff(root: Path, *pathspec: str) -> str:
    args = ["--literal-pathspecs", "diff", "--cached", "--unified=0", "--no-color", "--no-ext-diff"]
    if pathspec:
        args.extend(["--", *pathspec])
    result = run_git(root, *args)
    if result.returncode:
        raise GitError(result.stderr.strip() or "git diff --cached")
    return result.stdout


def _clean_result_text(body: str, limit: int) -> str:
    text = section(body, "Результат")
    if not text:
        return ""
    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    compact: list[str] = []
    for line in lines:
        if not line and compact and not compact[-1]:
            continue
        compact.append(line)
    text = "\n".join(compact)
    if len(text) > limit:
        cut = text[:limit].rsplit("\n", 1)[0].rstrip()
        text = (cut or text[:limit].rstrip()) + "\n…"
    return text


def build_subject(meta: dict, cfg: dict) -> str:
    task_id = str(meta.get("id") or "").strip()
    title = " ".join(str(meta.get("title") or "").split())
    limit = int(cfg.get("subject_limit") or 96)
    subject = f"{task_id}: {title}".strip(": ")
    if len(subject) > limit:
        room = max(12, limit - len(task_id) - 3)
        cut = title[:room].rstrip(" ,.;:—–-")
        subject = f"{task_id}: {cut}…"
    return subject


def build_message(meta: dict, body: str, entries: list[dict], cfg: dict) -> str:
    subject = build_subject(meta, cfg)
    result = _clean_result_text(body, int(cfg.get("max_body_chars") or 1200))
    parts = [subject, ""]
    if result:
        parts.extend([result, ""])
    listed = int(cfg.get("max_listed_files") or 25)
    parts.append(f"Файлы ({len(entries)}):")
    for entry in entries[:listed]:
        parts.append(f"{entry['letter']} {entry['path']}")
    if len(entries) > listed:
        parts.append(f"… ещё {len(entries) - listed}")
    parts.append("")
    trailers = [f"Task: {meta.get('id', '')}"]
    if meta.get("type"):
        trailers.append(f"Type: {meta['type']}")
    if meta.get("level"):
        trailers.append(f"Level: {meta['level']}")
    trailers.append(f"Files: {len(entries)}")
    parts.extend(trailers)
    return "\n".join(parts).rstrip() + "\n"


def check_message(text: str, subject_limit: int = 100) -> list[str]:
    problems: list[str] = []
    stripped = text.strip()
    if not stripped:
        return ["пустое сообщение коммита"]
    lines = stripped.splitlines()
    subject = lines[0].rstrip()
    if len(subject) > subject_limit:
        problems.append(f"заголовок длиннее {subject_limit} символов ({len(subject)})")
    if not SUBJECT_RE.search(subject):
        problems.append(
            "заголовок должен начинаться с номера задачи (T-XXXX: …) "
            "или типа (feat/fix/docs/chore): …")
    if subject.endswith("."):
        problems.append("уберите точку в конце заголовка")
    if len(lines) > 1 and lines[1].strip():
        problems.append("между заголовком и телом нужна пустая строка")
    findings = secret_findings(text)
    problems.extend(f"похоже на секрет — {item}" for item in findings)
    return problems


def _commit_environment() -> dict:
    env = {**os.environ, "GIT_EDITOR": "true", "GIT_TERMINAL_PROMPT": "0"}
    env.pop("GIT_INDEX_FILE", None)
    return env


def _operation_in_progress(root: Path) -> str | None:
    directory = git_dir(root)
    if not directory:
        return None
    markers = {
        "MERGE_HEAD": "незавершённый merge",
        "CHERRY_PICK_HEAD": "незавершённый cherry-pick",
        "REVERT_HEAD": "незавершённый revert",
        "BISECT_LOG": "идёт bisect",
    }
    for name, label in markers.items():
        if (directory / name).exists():
            return label
    for name in ("rebase-merge", "rebase-apply"):
        if (directory / name).is_dir():
            return "незавершённый rebase"
    lock = directory / "index.lock"
    if lock.exists():
        return "занят индекс Git (index.lock) — повторите позже"
    return None


HOOK_FAILURE_MARKERS = (
    "couldn't create signal pipe", "cannot spawn", "failed to run hook",
    "sh.exe", "win32 error 5", "permission denied", "eprem", "eperm",
)


def _hook_infrastructure_failure(output: str) -> bool:
    """Хук не смог запуститься (например, песочница запрещает pipe в sh.exe)."""
    low = output.lower()
    if "коммит остановлен проверкой" in low or "коммит отклонён" in low:
        return False
    return any(marker in low for marker in HOOK_FAILURE_MARKERS)


def _commit_command(root: Path, message_file: str, targets: list[str],
                    no_verify: bool = False) -> list[str]:
    command = ["git", "-C", str(root), "--literal-pathspecs", "commit", "--file", message_file]
    if no_verify:
        command.append("--no-verify")
    command.extend(["--", *targets])
    return command


def log_commit(root: Path, record: dict, cfg: dict) -> None:
    try:
        folder = root / "storage"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "commits.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def auto_commit(task_id: str, *, root: Path | str | None = None,
                meta: dict | None = None, body: str | None = None,
                task_file: Path | str | None = None, paths: list[str] | None = None,
                dry_run: bool = False, event: str = "complete") -> dict:
    """Собрать сообщение из карточки и создать коммит. Задачу не меняет."""
    base = _root(root)
    cfg = load_config(base)
    result = {"status": "skipped", "commit": "", "subject": "", "files": 0,
              "reason": "", "paths": [], "message": "", "warnings": []}

    if not cfg.get("enabled", True):
        result["reason"] = "автокоммиты выключены в config/commits.json"
        return result
    if event == "fail" and not cfg.get("auto_after_fail", False):
        result["reason"] = "автокоммит после FAILED выключен"
        return result
    if not shutil.which("git"):
        result["reason"] = "git не найден в PATH"
        return result

    actual_root = repo_root(base)
    if actual_root is None:
        result["reason"] = "каталог хаба не является git-репозиторием"
        return result
    if not same_path(actual_root, base):
        result["reason"] = f"git-репозиторий выше каталога хаба: {actual_root}"
        return result

    busy = _operation_in_progress(actual_root)
    if busy:
        result["reason"] = busy
        return result

    branch = run_git(actual_root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch.returncode:
        result["reason"] = "detached HEAD — коммит не создаётся"
        return result

    card = Path(task_file) if task_file else find_task_file(task_id, actual_root)
    if meta is None or body is None:
        if card is None or not card.exists():
            result["reason"] = f"карточка {task_id} не найдена"
            return result
        card_meta, card_body = read_card(card)
        meta = meta or card_meta
        body = body if body is not None else card_body
    meta = dict(meta)
    meta.setdefault("id", task_id)
    body = body or ""

    entries_all = changed_entries(actual_root)
    letter_by_path = {entry["path"]: entry["letter"] for entry in entries_all}
    old_by_path = {entry["path"]: entry["old"] for entry in entries_all if entry.get("old")}
    old_paths = set(old_by_path.values())

    # Reject forced staged paths before any git add/reset, including when the
    # caller selects another path. Do not touch the user's index on refusal.
    staged = staged_paths(actual_root)
    prohibited_staged = [path for path in staged if hard_blocked_reason(path)]
    if prohibited_staged:
        result["status"] = "blocked"
        result["reason"] = "локальные пути в индексе: " + ", ".join(prohibited_staged[:5])
        return result

    if paths:
        normalized = []
        for item in paths:
            candidate = Path(item)
            absolute = candidate if candidate.is_absolute() else (actual_root / candidate)
            try:
                normalized.append(absolute.resolve().relative_to(actual_root.resolve()).as_posix())
            except ValueError:
                result["status"] = "blocked"
                result["reason"] = f"путь вне репозитория: {item}"
                return result
        targets = normalized
    else:
        if cfg.get("prefer_staged", True) and staged:
            targets = list(staged)
        elif cfg.get("scope") == "staged":
            result["reason"] = "в индексе нет подготовленных изменений"
            return result
        else:
            targets = [entry["path"] for entry in entries_all]

    # Переименование хранится двумя путями: старый нужно тоже добавить,
    # иначе коммит оставит дубль файла.
    for path in list(targets):
        old = old_by_path.get(path)
        if old:
            targets.append(old)

    if card is not None and card.exists():
        relative_card = card.resolve().relative_to(actual_root.resolve()).as_posix()
        if relative_card not in targets:
            targets.append(relative_card)
    targets = list(dict.fromkeys(targets))
    if not targets:
        result["reason"] = "нет изменений для коммита"
        return result

    # Check literal path targets and changed descendants of a selected folder
    # before ignoring paths or modifying the index (including tracked files).
    selected = {p.lower().rstrip("/") for p in targets}
    candidates = set(targets)
    for entry in entries_all:
        for path in (entry["path"], entry.get("old")):
            if path and any(p == "." or path.lower() == p or path.lower().startswith(p + "/")
                            for p in selected):
                candidates.add(path)
    hard = sorted(path for path in candidates if hard_blocked_reason(path))
    if hard:
        result["status"] = "blocked"
        result["reason"] = "запрещённые локальные пути: " + ", ".join(hard[:5])
        return result

    # Личный слой (карточки, планы, знания) в Git не входит: такие пути не
    # добавляем, иначе `git add` падает и закрытие задачи печатает ошибку.
    ignored = ignored_paths(actual_root, targets)
    if ignored:
        result["warnings"].append(
            "вне Git (личный слой): " + ", ".join(sorted(ignored)[:5]))
        targets = [path for path in targets if path not in ignored]
        if not targets:
            result["reason"] = "изменения только в личном слое — Git их не отслеживает"
            return result

    if len(targets) > int(cfg.get("max_files") or 300):
        result["status"] = "blocked"
        result["reason"] = (f"изменено {len(targets)} путей — больше предела "
                            f"{cfg.get('max_files')}; укажите --paths явно")
        return result

    blocked = [(path, blocked_reason(path, cfg)) for path in targets]
    blocked = [(path, why) for path, why in blocked if why]
    if blocked:
        preview = "; ".join(f"{path} ({why})" for path, why in blocked[:5])
        result["status"] = "blocked"
        result["reason"] = f"запрещённые пути в наборе: {preview}"
        return result

    entries = [{"letter": letter_by_path.get(path, "M"), "path": path}
               for path in targets if path not in old_paths]
    message = build_message(meta, body, entries, cfg)
    problems = check_message(message, int(cfg.get("subject_limit") or 96))
    if problems:
        result["status"] = "blocked"
        result["reason"] = "сообщение не прошло проверку: " + "; ".join(problems)
        return result
    result["message"] = message
    result["subject"] = message.splitlines()[0]
    result["paths"] = targets
    result["files"] = len(targets)

    if dry_run:
        result["status"] = "dry-run"
        return result

    add = run_git(actual_root, "--literal-pathspecs", "add", "-A", "--", *targets)
    if add.returncode:
        result["status"] = "error"
        result["reason"] = (add.stderr or add.stdout).strip() or "git add завершился ошибкой"
        return result
    prepared = staged_paths(actual_root, *targets)
    if not prepared:
        result["reason"] = "после подготовки индекса изменений нет"
        return result
    missing = [path for path in prepared if blocked_reason(path, cfg)]
    if missing:
        run_git(actual_root, "reset", "--quiet", "--", *prepared)
        result["status"] = "blocked"
        result["reason"] = "запрещённые пути попали в индекс: " + ", ".join(missing[:5])
        return result
    if cfg.get("secret_scan", True):
        findings = secret_findings("\n".join(_added_lines(staged_diff(actual_root, *targets))))
        if findings:
            run_git(actual_root, "reset", "--quiet", "--", *prepared)
            result["status"] = "blocked"
            result["reason"] = "в изменениях найдены секреты: " + "; ".join(findings[:5])
            return result

    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", suffix=".txt", delete=False)
    try:
        handle.write(message)
        handle.close()
        commit = subprocess.run(
            _commit_command(actual_root, handle.name, targets),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=_commit_environment())
        if commit.returncode and _hook_infrastructure_failure(
                (commit.stderr or "") + (commit.stdout or "")):
            # Наши проверки уже выполнены; хук не смог запуститься по причинам
            # окружения (например, песочница DSH). Коммит важнее хука.
            retry = subprocess.run(
                _commit_command(actual_root, handle.name, targets, no_verify=True),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=_commit_environment())
            if retry.returncode == 0:
                commit = retry
                result["warnings"].append(
                    "хуки Git не запустились (окружение); коммит создан с --no-verify "
                    "после встроенных проверок")
    finally:
        try:
            os.unlink(handle.name)
        except OSError:
            pass

    if commit.returncode:
        output = (commit.stderr or commit.stdout).strip()
        result["status"] = "blocked" if "hook" in output.lower() or "проверк" in output.lower() else "error"
        result["reason"] = output.splitlines()[-1] if output else "git commit завершился ошибкой"
        return result

    short = run_git(actual_root, "rev-parse", "--short", "HEAD").stdout.strip()
    result["status"] = "committed"
    result["commit"] = short
    log_commit(actual_root, {"ts": now(), "task": meta.get("id", task_id),
                             "commit": short, "subject": result["subject"],
                             "files": len(prepared), "branch": branch.stdout.strip()}, cfg)
    return result


def hook_script(python: str, script: Path, command: str, extra: str = "") -> str:
    return (
        "#!/bin/sh\n"
        f"{HOOK_MARKER}\n"
        f'exec "{Path(python).as_posix()}" -X utf8 "{script.as_posix()}" {command}'
        f'{(" " + extra) if extra else ""} "$@"\n'
    )


def install_hooks(root: Path | None = None, force: bool = False) -> tuple[bool, str]:
    base = _root(root)
    directory = hooks_path(base)
    if directory is None:
        return False, "каталог .git не найден"
    directory.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    script = Path(__file__).resolve()
    hooks = {
        "pre-commit": hook_script(python, script, "check-staged", '--root "$(git rev-parse --show-toplevel)"'),
        "commit-msg": hook_script(python, script, "check-message"),
    }
    for name, content in hooks.items():
        target = directory / name
        if target.exists() and HOOK_MARKER not in target.read_text(encoding="utf-8", errors="replace"):
            if not force:
                return False, f"{target} уже существует и создан не этим инструментом — используйте --force"
            target.with_suffix(target.suffix + ".bak").write_text(
                target.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        target.write_text(content, encoding="utf-8", newline="\n")
        try:
            target.chmod(0o755)
        except OSError:
            pass
    return True, f"хуки установлены в {directory}"


def uninstall_hooks(root: Path | None = None) -> tuple[bool, str]:
    base = _root(root)
    directory = hooks_path(base)
    if directory is None:
        return False, "каталог .git не найден"
    removed = []
    for name in ("pre-commit", "commit-msg"):
        target = directory / name
        if target.exists() and HOOK_MARKER in target.read_text(encoding="utf-8", errors="replace"):
            target.unlink()
            removed.append(name)
    return True, ("удалены хуки: " + ", ".join(removed)) if removed else "наших хуков нет"


def hooks_installed(root: Path | None = None) -> bool:
    directory = hooks_path(_root(root))
    if directory is None:
        return False
    for name in ("pre-commit", "commit-msg"):
        target = directory / name
        if not target.exists():
            return False
        if HOOK_MARKER not in target.read_text(encoding="utf-8", errors="replace"):
            return False
    return True


def cmd_status(a) -> int:
    base = _root(a.root)
    cfg = load_config(base)
    actual = repo_root(base)
    print(f"AI Hub commits — {base}")
    if actual is None:
        print("  !! каталог не является git-репозиторием")
        return 1
    branch = run_git(actual, "symbolic-ref", "--quiet", "--short", "HEAD")
    print(f"  репозиторий: {actual}")
    print(f"  ветка: {branch.stdout.strip() if branch.returncode == 0 else 'detached HEAD'}")
    print(f"  автокоммиты: {'включены' if cfg.get('enabled', True) else 'выключены'}, scope={cfg.get('scope')}")
    print(f"  хуки: {'установлены' if hooks_installed(actual) else 'не установлены (install-hooks)'}")
    entries = changed_entries(actual)
    print(f"  изменений: {len(entries)}")
    for entry in entries[:20]:
        why = blocked_reason(entry["path"], cfg)
        print(f"    {entry['letter']} {entry['path']}" + (f"  !! {why}" if why else ""))
    if len(entries) > 20:
        print(f"    … ещё {len(entries) - 20}")
    return 0


def cmd_check(a) -> int:
    base = _root(a.root)
    problems: list[str] = []
    notes: list[str] = []
    actual = repo_root(base)
    if actual is None:
        print("  !! каталог не является git-репозиторием")
        return 1
    if not hooks_installed(actual):
        notes.append("хуки коммитов не установлены (необязательно): "
                     "python tools/commits.py install-hooks")
    count = max(1, a.count)
    boundary = rules_start(actual)
    scope: list[str] = []
    if boundary:
        parent = run_git(actual, "rev-parse", "--verify", "--quiet", f"{boundary}^")
        scope = [f"{boundary}^..HEAD" if parent.returncode == 0 else "HEAD"]
        notes.append(f"проверяются коммиты после внедрения правил (с {boundary[:8]}); "
                     "более ранняя история не проверяется")
    log = run_git(actual, "log", f"-{count}", *scope,
                  "--format=%H%x00%B%x00%x1e")
    if log.returncode == 0:
        for record in [item for item in log.stdout.split("\x1e") if item.strip()]:
            fields = record.split("\0")
            if len(fields) < 2:
                continue
            sha, message = fields[0].strip()[:8], fields[1]
            for issue in check_message(message, 100):
                problems.append(f"{sha}: {issue}")
    for path in split_nul(run_git(actual, "ls-files", "-z").stdout):
        why = blocked_reason(path, load_config(base))
        if why:
            problems.append(f"в индексе запрещённый путь {path} ({why})")
    for note in notes:
        print(f"  --  {note}")
    for issue in problems:
        print(f"  !! {issue}")
    if not problems:
        print("Коммиты и хуки в порядке.")
    return 1 if problems else 0


def cmd_check_message(a) -> int:
    path = Path(a.file)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        print(f"Не удалось прочитать сообщение: {error}", file=sys.stderr)
        return 2
    problems = check_message(text)
    for issue in problems:
        print(f"  !! {issue}", file=sys.stderr)
    if problems:
        print("Коммит отклонён правилами AI-Hub (docs/COMMITS.md). "
              "Осознанный обход: git commit --no-verify.", file=sys.stderr)
        return 1
    return 0


def cmd_check_staged(a) -> int:
    base = _root(a.root)
    actual = repo_root(base)
    if actual is None:
        return 0
    cfg = load_config(actual)
    problems = []
    prepared = staged_paths(actual)
    if not prepared:
        return 0
    for path in prepared:
        why = blocked_reason(path, cfg)
        if why:
            problems.append(f"{path} — {why}")
    if not problems and cfg.get("secret_scan", True):
        findings = secret_findings("\n".join(_added_lines(staged_diff(actual))))
        problems.extend(f"похоже на секрет — {item}" for item in findings)
    for issue in problems:
        print(f"  !! {issue}", file=sys.stderr)
    if problems:
        print("Коммит остановлен проверкой AI-Hub (docs/COMMITS.md).", file=sys.stderr)
        return 1
    return 0


def print_result(result: dict) -> None:
    status = result["status"]
    if status == "committed":
        print(f"Коммит {result['commit']}: {result['subject']} "
              f"({result['files']} файл(ов), сейчас в истории)")
        for warning in result.get("warnings") or []:
            print(f"  --  {warning}")
        return
    if status == "dry-run":
        print(f"Пробный прогон. Сообщение:\n\n{result['message']}")
        for warning in result.get("warnings") or []:
            print(f"  --  {warning}")
        return
    label = {"skipped": "пропущено", "blocked": "заблокировано", "error": "ошибка"}.get(status, status)
    print(f"Автокоммит {label}: {result.get('reason', '')}")


def cmd_auto(a) -> int:
    result = auto_commit(a.task, root=a.root, paths=a.paths, dry_run=a.dry_run)
    print_result(result)
    return 0 if result["status"] in ("committed", "dry-run", "skipped") else 1


def cmd_log(a) -> int:
    base = _root(a.root)
    path = base / "storage" / "commits.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        print("Записей о коммитах нет.")
        return 0
    records = []
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if a.task and record.get("task") != a.task:
            continue
        records.append(record)
    for record in records[-a.count:]:
        print(f"{record.get('ts', '?')}  {record.get('task', '?'):<8} "
              f"{record.get('commit', '?'):<9} {record.get('subject', '')}")
    if not records:
        print("Записей о коммитах нет.")
    return 0


def cmd_install_hooks(a) -> int:
    ok, message = install_hooks(a.root, a.force)
    print(("OK: " if ok else "!! ") + message)
    return 0 if ok else 1


def cmd_uninstall_hooks(a) -> int:
    ok, message = uninstall_hooks(a.root)
    print(("OK: " if ok else "!! ") + message)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    ap = argparse.ArgumentParser(prog="commits", description="Автоматические коммиты AI-Hub")
    sub = ap.add_subparsers(dest="cmd", required=True)

    auto = sub.add_parser("auto", help="собрать сообщение из карточки и выполнить коммит")
    auto.add_argument("task")
    auto.add_argument("--paths", nargs="+", default=None, help="ограничить коммит этими путями")
    auto.add_argument("--dry-run", action="store_true", help="показать сообщение, не коммитить")
    auto.add_argument("--root", default=None, help="корень хаба (по умолчанию AI_HUB_ROOT)")
    auto.set_defaults(func=cmd_auto)

    status = sub.add_parser("status", help="состояние репозитория и хуков")
    status.add_argument("--root", default=None)
    status.set_defaults(func=cmd_status)

    check = sub.add_parser("check", help="проверить последние сообщения, хуки и индекс")
    check.add_argument("--count", type=int, default=20)
    check.add_argument("--root", default=None)
    check.set_defaults(func=cmd_check)

    message = sub.add_parser("check-message", help="проверить файл сообщения (commit-msg hook)")
    message.add_argument("file")
    message.set_defaults(func=cmd_check_message)

    staged = sub.add_parser("check-staged", help="проверить индекс (pre-commit hook)")
    staged.add_argument("--root", default=None)
    staged.set_defaults(func=cmd_check_staged)

    log = sub.add_parser("log", help="журнал автоматических коммитов")
    log.add_argument("--task", default=None)
    log.add_argument("--count", type=int, default=20)
    log.add_argument("--root", default=None)
    log.set_defaults(func=cmd_log)

    install = sub.add_parser("install-hooks", help="установить pre-commit и commit-msg")
    install.add_argument("--force", action="store_true")
    install.add_argument("--root", default=None)
    install.set_defaults(func=cmd_install_hooks)

    uninstall = sub.add_parser("uninstall-hooks", help="удалить наши хуки")
    uninstall.add_argument("--root", default=None)
    uninstall.set_defaults(func=cmd_uninstall_hooks)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
