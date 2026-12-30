#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI Hub CLI — задачи, журнал аудита, диагностика. Только стандартная библиотека Python.

Примеры:
  python tools/hub.py doctor
  python tools/hub.py task new "Название задачи" --project general --level L1 --goal "Цель" --criteria "Проверяемый результат" --rationale "Основание выбора"
  python tools/hub.py task list
  python tools/hub.py task show T-9000
  python tools/hub.py task show T-9000 --ref-only
  python tools/hub.py task approve T-9000 --ref <ссылка> --note "Владелец согласовал эту постановку"
  python tools/hub.py task status T-9000 RUNNING --ref <ссылка>
  python tools/hub.py task note T-9000 "промежуточный итог" --ref <ссылка>
  python tools/hub.py task complete T-9000 --ref <ссылка> --criteria-checked --result "что сделано"
  python tools/hub.py plan add "Мысль или крупный результат" --why "зачем" --step "шаг 1"
  python tools/hub.py plan list --status DRAFT
  python tools/hub.py plan status P-9000 ACTIVE --note "согласовано"
  python tools/hub.py plan link P-9000 T-9000
  python tools/hub.py project new myproj
  python tools/hub.py setup --yes
  python tools/hub.py setup --answers answers.json
  python tools/hub.py journal list --tail 10
  python tools/hub.py template list
  python tools/hub.py template export --out ../ai-hub-template --zip

Состояние задач хранится в Markdown (tasks/) — переносимо и читается любым агентом.
storage/journal.jsonl — журнал команд хаба (в Git не попадает): охватывает ТОЛЬКО
действия через hub.py; действия агентов вне hub.py и сетевые вызовы не входят
(DLP-блокировки — storage/gateway-dlp-events.jsonl; п.4 обзора Codex, T-9000).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import hubio
import hubdocs
import codexbin
import task_acceptance
import harness_profile
from secret_scan import find_secrets

HUB = Path(os.environ.get("AI_HUB_ROOT") or Path(__file__).resolve().parent.parent)
TASKS_DIR = HUB / "tasks"
STORAGE_DIR = HUB / "storage"
JOURNAL_FILE = STORAGE_DIR / "journal.jsonl"
TEMPLATE_DOC = HUB / "docs" / "TEMPLATE.md"
MANIFEST_RE = re.compile(r"```json template-manifest\s*\n(.*?)\n```", re.DOTALL)
TEXT_SUFFIXES = {".md", ".txt", ".yaml", ".yml", ".json", ".py", ".ps1", ".sh",
                 ".cmd", ".bat", ".example", ".js", ".jsx", ".ts", ".mjs", ".cjs", ".css", ".html", ".svg", ".vbs"}
TEXT_NAMES = {".gitignore", ".gitattributes", ".env.example"}

REQUIRED_DIRS = ["agents", "config", "docs", "knowledge", "plans",
                 "projects", "security", "skills", "storage", "tasks", "tools", "backups"]
ASSIGNEES = ('codex', 'claude', 'opencode', 'local')
STATUSES = ("QUEUED", "PLANNING", "RUNNING", "REVIEW", "WAITING_APPROVAL", "DEFERRED",
            "COMPLETED", "FAILED", "BLOCKED", "CANCELLED")
# Типы задач из config/routes.yaml. Хранится в карточке явно (поле type),
# чтобы бриф и обучение не угадывали его регулярками (I-0009).
TASK_TYPES = ("code-change", "code-review", "summary", "plan", "data-query", "infra",
              "acceptance")
# Вес задачи для окна подписки Codex (P-9000): light уходит на дешёвый API
# при 70% пятичасового или 90% недельного окна. Хранится в карточке (поле weight);
# по умолчанию берётся из типа в config/routes.yaml.
TASK_WEIGHTS = ("light", "heavy")
# Допустимые переходы (I-0021). COMPLETED/CANCELLED возвращаются только в PLANNING.
TRANSITIONS = {
    "PLANNING": {"QUEUED", "WAITING_APPROVAL", "CANCELLED"},
    "QUEUED": {"PLANNING", "WAITING_APPROVAL", "RUNNING", "FAILED", "CANCELLED"},
    # RUNNING отсюда допустим: работа возобновляется после замечаний владельца
    # или его проверки, и карточка обязана показывать, что работа идёт (T-9000).
    # Изменённую постановку по-прежнему пропускает только task approve.
    "WAITING_APPROVAL": {"PLANNING", "QUEUED", "RUNNING", "CANCELLED"},
    "RUNNING": {"PLANNING", "REVIEW", "BLOCKED", "FAILED", "WAITING_APPROVAL", "COMPLETED",
                "CANCELLED"},
    "REVIEW": {"RUNNING", "BLOCKED", "WAITING_APPROVAL", "COMPLETED"},
    "BLOCKED": {"PLANNING", "RUNNING", "FAILED", "CANCELLED"},
    "FAILED": {"PLANNING", "RUNNING", "CANCELLED"},
    "COMPLETED": {"PLANNING"},
    "CANCELLED": {"PLANNING"},
    "DEFERRED": {"PLANNING", "QUEUED"},
}

PROJECT_ID_RE = re.compile(r"[_a-z0-9][a-z0-9_-]*")
# Ссылка на существующий проект: регистр не важен (папка может быть projects/VPS).
PROJECT_REF_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")

# Общие writer/reader карточек и JSON (I-0036) живут в hubio.py.
front_value = hubio.front_value
parse_front_value = hubio.parse_front_value


def _utf8():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def user():
    return os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"


JOURNAL_MAX_BYTES = 5 * 1024 * 1024


def log_action(action, task="", detail=""):
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if JOURNAL_FILE.exists() and JOURNAL_FILE.stat().st_size > JOURNAL_MAX_BYTES:
            JOURNAL_FILE.replace(JOURNAL_FILE.with_name("journal.1.jsonl"))
    except OSError:
        pass
    rec = {"ts": now(), "user": user(), "action": action, "task": task, "detail": detail}
    # Идентификатор сессии Harness связывает команды с задачей и расходом
    # (tools/spend.py читает это поле). В обычном терминале он пуст.
    session = os.environ.get("DSH_SESSION_ID", "").strip()
    if session:
        rec["session"] = session
    with JOURNAL_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def slugify(text):
    t = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip().lower()
    t = re.sub(r"[\s_]+", "-", t)
    return (t[:40].strip("-")) or "task"


@contextmanager
def task_write_lock():
    """Serialize ID allocation and read-modify-write across CLI processes."""
    STORAGE_DIR.mkdir(exist_ok=True)
    with (STORAGE_DIR / "tasks.lock").open("a+b") as lockfile:
        if os.name == "nt":
            import msvcrt

            def acquire():
                lockfile.seek(0)
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)

        deadline = time.monotonic() + 5
        while True:
            try:
                acquire()
                break
            except OSError as error:
                if time.monotonic() >= deadline:
                    sys.exit(f"Не удалось получить блокировку записи задач: {error}")
                time.sleep(0.05)
        # The OS releases the lock when this file handle closes.
        yield


def next_task_id():
    # A restored checkout can carry older task files and a reset runtime counter.
    plan_ids = []
    for path in PLANS_DIR.glob("P-*.md"):
        meta, _ = read_task(path)
        for key in ("tasks", "historical_tasks"):
            plan_ids.extend(int(value) for value in re.findall(
                r"(?<![\w-])T-(\d+)(?![\w-])", meta.get(key, "")))
    return reserve_id(TASKS_DIR, "T", floor=max(plan_ids, default=0))


def read_counters():
    try:
        data = json.loads((STORAGE_DIR / "counters.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def reserve_id(directory, prefix, *, floor=0):
    """Номер не переиспользуется: счётчик в storage/counters.json (I-0021)."""
    nums = []
    if directory.is_dir():
        for p in directory.glob(f"{prefix}-*.md"):
            m = re.match(rf"{prefix}-(\d+)", p.name)
            if m:
                nums.append(int(m.group(1)))
    counters = read_counters()
    number = max([*nums, int(counters.get(prefix, 0)), floor]) + 1
    counters[prefix] = number
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    write_json_atomic(STORAGE_DIR / "counters.json", counters)
    return number


def write_json_atomic(path, data):
    hubio.write_json_atomic(path, data)


def read_task(path):
    """Возвращает (meta: dict, body: str). Frontmatter — простые строки key: value."""
    return hubio.read_card(path)


def parse_task(text):
    return hubio.parse_frontmatter(text)


def write_task(path, meta, body):
    hubio.write_card(path, meta, body)


def get_task_path(task_id):
    if not re.fullmatch(r"T-[0-9]{4,}", task_id):
        sys.exit(f"Некорректный номер задачи: {task_id}")
    matches = list(TASKS_DIR.glob(f"{task_id}-*.md")) + list(TASKS_DIR.glob(f"{task_id}.md"))
    if not matches:
        sys.exit(f"Задача не найдена: {task_id}")
    if len(matches) > 1:
        sys.exit(f"Номер {task_id} соответствует нескольким файлам. Уточните карточку.")
    return matches[0]


def append_to_section(body, heading, text):
    """Добавить строки text в конец раздела '## heading' (создать раздел при отсутствии)."""
    block = f"## {heading}"
    lines = body.rstrip("\n").split("\n")
    start = None
    for i, ln in enumerate(lines):
        if ln.strip() == block:
            start = i
            break
    add = text.rstrip("\n").split("\n")
    if start is None:
        return "\n".join(lines + ["", block, ""] + add) + "\n"
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    insert = add + [""] if end < len(lines) else add
    return "\n".join(lines[:end] + insert + lines[end:]) + "\n"


def bullets(items):
    return "\n".join(f"- {x}" for x in items) if items else "- (не задано)"


# ---------------- шаблон (docs/TEMPLATE.md, D-014) ----------------

def load_template_manifest():
    """Манифест — json-блок ```json template-manifest``` внутри docs/TEMPLATE.md."""
    if not TEMPLATE_DOC.exists():
        sys.exit(f"Нет {TEMPLATE_DOC.relative_to(HUB)} — манифест шаблона отсутствует (см. D-014)")
    m = MANIFEST_RE.search(TEMPLATE_DOC.read_text(encoding="utf-8"))
    if not m:
        sys.exit("В docs/TEMPLATE.md нет блока ```json template-manifest")
    try:
        man = json.loads(m.group(1))
    except json.JSONDecodeError as e:
        sys.exit(f"Манифест в docs/TEMPLATE.md не парсится: {e}")
    for key in ("include", "transform", "markers", "leak_patterns"):
        if key not in man:
            sys.exit(f"В манифесте docs/TEMPLATE.md нет ключа '{key}'")
    return man


def _is_text_file(p):
    return p.suffix.lower() in TEXT_SUFFIXES or p.name in TEXT_NAMES


def _iter_manifest_files(man, entries):
    """Пути из манифеста → список реальных файлов (каталоги раскрываются рекурсивно).

    Мусорные артефакты (__pycache__, *.pyc, служебные файлы ОС) не попадают
    в экспорт в любом случае — находка drill T-9000.
    """
    junk = {"__pycache__", ".DS_Store", "Thumbs.db", "desktop.ini", ".git", "node_modules", "storage", "backups", "artifacts", "sessions", "cache", ".venv"}
    def forbidden(p):
        name = p.name.lower()
        return (bool(junk & set(p.relative_to(HUB).parts)) or
                (name.startswith(".env") and name != ".env.example") or
                name in {"auth.json", ".credentials.yaml", ".token_salt", "state.db"} or
                p.suffix.lower() in {".pyc", ".db", ".sqlite", ".log", ".zip"})
    for entry in entries:
        rel = Path(entry)
        if rel.is_absolute() or rel.drive or ".." in rel.parts:
            raise ValueError("Invalid template source path")
        p = HUB / rel
        if p.resolve() != p.absolute() or p.is_symlink():
            raise ValueError("Linked template source refused")
        if p.is_dir():
            yield from sorted(
                x for x in p.rglob("*")
                if x.is_file() and not forbidden(x) and x.resolve() == x.absolute() and not x.is_symlink()
            )
        elif p.exists():
            if forbidden(p):
                raise ValueError("Prohibited template source file")
            yield p
        else:
            sys.exit(f"Из манифеста исчез файл: {entry} — обновите docs/TEMPLATE.md")


def strip_instance_marks(text, man):
    """Вырезать секции между ИНСТАНС-маркерами. Возвращает (текст, сколько вырезано)."""
    start, end = man["markers"]["start"], man["markers"]["end"]
    out, dropping, dropped = [], False, 0
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("<!--") and start in s:
            if dropping:
                sys.exit(f"Вложенный {start} без закрытия предыдущего")
            dropping, dropped = True, dropped + 1
            continue
        if dropping and s.startswith("<!--") and end in s:
            dropping = False
            continue
        if not dropping:
            out.append(ln)
    if dropping:
        sys.exit(f"Незакрытый ИНСТАНС-маркер: {start} без пары {end}")
    body = "\n".join(out)
    if text.endswith("\n"):
        body += "\n"
    return body, dropped


def apply_transform(text, spec):
    """Чистка трансформ-файла: cut_at — обрезать с этого места, append — дописать."""
    cut = spec.get("cut_at")
    if cut:
        idx = text.find(cut)
        if idx >= 0:
            text = text[:idx].rstrip("\n") + "\n"
    app = spec.get("append", "")
    if app and not text.endswith("\n"):
        text += "\n"
    for old, new in spec.get("replace", {}).items():
        text = text.replace(old, new)
    return text + app


def leak_scan(root, man):
    """Поиск запрещённых строк во всех текстовых файлах дерева. Список (файл, причина)."""
    bad = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if find_secrets(p.relative_to(root).as_posix()):
            bad.append((root / "[redacted-file]", "Potential secret in file name"))
            continue
        if not _is_text_file(p):
            continue
        try:
            t = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            bad.append((p, "файл не читается как UTF-8 — не должен попадать в шаблон"))
            continue
        if find_secrets(t):
            bad.append((p, "Potential secret (value withheld)"))
            continue
        for pat in man["leak_patterns"]:
            hit = next((i for i, ln in enumerate(t.splitlines(), 1) if pat in ln), None)
            if hit is not None:
                bad.append((p, f"паттерн '{pat}' в строке {hit}"))
                break
    return bad


def _export_readme(man):
    lines = [
        "# EXPORT-README — это чистый шаблон AI-Hub",
        "",
        f"Пакет собран {now()} командой `python tools/hub.py template export`",
        "(источник — репозиторий домашнего контура, docs/TEMPLATE.md + D-014).",
        "Здесь нет: секретов (.env), runtime-состояния (storage/), задач, проектов,",
        "знаний и истории решений исходного контура — всё это принадлежит экземплярам.",
        "",
        "## Заполнить на месте",
        "",
    ]
    lines += [f"{i}. {x}" for i, x in enumerate(man.get("fill", []), 1)]
    lines += ["", "Первый запуск: scripts/setup.ps1 (Windows) или scripts/setup.sh (bash)."]
    return "\n".join(lines) + "\n"


def cmd_template_list(a):
    man = load_template_manifest()
    print("=== ШАБЛОН (копируется как есть) ===")
    for e in man["include"]:
        print("  ", e)
    print("=== ШАБЛОН с чисткой (transform) ===")
    for e, spec in man["transform"].items():
        print(f"   {e}  (cut_at: {spec.get('cut_at', '-')})")
    print("=== НАЧАЛЬНЫЕ НАСТРОЙКИ (генерируются при экспорте) ===")
    for e in man.get("defaults", {}):
        print("  ", e)
    print("=== ЛОКАЛЬНОЕ (в экспорт не входит) ===")
    for e in man.get("local", []):
        print("  ", e)
    print("=== Лик-паттерны ===")
    print("  ", ", ".join(man["leak_patterns"]))
    # верхний уровень, не упомянутый ни в одной категории
    mentioned = tuple(man["include"]) + tuple(man["transform"]) + tuple(man.get("local", []))
    loose = []
    for p in sorted(HUB.iterdir()):
        if p.name.startswith((".", "$")) or p.name in ("backups", "storage"):
            continue
        rel = p.name + ("/" if p.is_dir() else "")
        if not any(rel == m or (p.is_dir() and (m.startswith(rel) or rel.startswith(m))) for m in mentioned):
            loose.append(rel)
    if loose:
        print("!! Не отнесено ни к одной категории (обновите docs/TEMPLATE.md):")
        for rel in loose:
            print("  ", rel)


def template_smoke(root):
    env = {k: v for k, v in os.environ.items() if not any(
        token in k.upper() for token in ("API_KEY", "ACCESS_TOKEN", "AUTH_TOKEN", "PASSWORD", "PYTHONPATH", "PROXY"))}
    env.update(AI_HUB_ROOT=str(root), PYTHONIOENCODING="utf-8")
    commands = [(path.name, "--help") for path in sorted((root / "tools").glob("*.py"))]
    commands += [
        ("route.py", "--type", "code-change", "--level", "L1"),
        ("learn.py", "stats"),
        ("watch.py", "due"),
    ]
    for script, *args in commands:
        path = root / "tools" / script
        try:
            result = subprocess.run([sys.executable, "-B", "-s", str(path), *args],
                                    cwd=root, env=env, capture_output=True,
                                    encoding="utf-8", errors="replace", timeout=15)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [(path, f"не удалось запустить проверку CLI: {type(exc).__name__}")]
        if result.returncode:
            lines = (result.stderr or result.stdout).strip().splitlines()
            detail = lines[-1] if lines else f"код {result.returncode}"
            return [(path, f"проверка CLI {' '.join(args)}: {detail}")]
    return []


def _template_target(requested, force, make_zip=False):
    """No recursive deletion or overwrite of existing user data, even with --force."""
    raw = Path(requested).expanduser()
    if not raw.is_absolute():
        raw = Path.cwd() / raw
    target = Path(os.path.abspath(raw))
    root = HUB.resolve()
    if target.resolve() != target or target.is_symlink():
        raise ValueError("Template destination must not be a symlink or junction")
    if target == Path(target.anchor) or target == Path.home().resolve() or target == root or target in root.parents:
        raise ValueError("Template destination must not be a root, home, source or ancestor")
    if target.is_relative_to(root) and target.parent != root / "backups":
        raise ValueError("Use a new destination outside the source, or a named export in backups")
    if os.path.lexists(target):
        if not force or not target.is_dir() or any(target.iterdir()):
            raise ValueError("Destination exists; --force only permits an empty ordinary directory")
    archive = target.with_name(target.name + ".zip")
    if make_zip and os.path.lexists(archive):
        raise ValueError("Archive already exists; refusing overwrite")
    return target


def cmd_template_export(a):
    man = load_template_manifest()
    if man.get("export_enabled") is False:
        sys.exit("Template export is only available from the source repository")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    requested = a.out or HUB / "backups" / f"ai-hub-template-{stamp}"
    try:
        target = _template_target(requested, a.force, a.zip)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".aihub-template-", dir=target.parent) as temporary:
            stage = Path(temporary) / "payload"
            stage.mkdir()
            _build_template(man, stage)
            archive = None
            if a.zip:
                archive = Path(shutil.make_archive(str(Path(temporary) / "payload-archive"), "zip", root_dir=stage))
            target = _template_target(target, a.force, a.zip)
            if target.exists():
                target.rmdir()  # empty only; race with newly added data fails safely
            stage.rename(target)
            if archive is not None:
                destination = target.with_name(target.name + ".zip")
                with destination.open("xb") as output, archive.open("rb") as source:
                    shutil.copyfileobj(source, output)
                print(f"  zip: {destination}")
        print(f"Template exported: {target}")
        log_action("template.export", detail=str(target))
    except (OSError, ValueError) as exc:
        sys.exit(f"Template export refused: {exc}")


def _build_template(man, out):
    for name in [*man["include"], *man["transform"], *man.get("skeleton_dirs", []), *man.get("defaults", {})]:
        rel = Path(name)
        if rel.is_absolute() or rel.drive or ".." in rel.parts:
            raise ValueError("Invalid template manifest path")
    copied = 0
    for src in _iter_manifest_files(man, man["include"]):
        rel = src.relative_to(HUB)
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1

    cleaned = 0
    for name, spec in man["transform"].items():
        src = HUB / name
        if src.resolve() != src.absolute() or src.is_symlink():
            raise ValueError("Linked transform source refused")
        if not src.exists():
            sys.exit(f"Для transform не найден файл: {name}")
        dst = out / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        text, _ = strip_instance_marks(src.read_text(encoding="utf-8"), man)
        dst.write_text(apply_transform(text, spec), encoding="utf-8")
        cleaned += 1

    for d in man.get("skeleton_dirs", []):
        (out / d).mkdir(parents=True, exist_ok=True)

    for name, lines in man.get("defaults", {}).items():
        dst = out / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # маркеры могут стоять и в обычных include-файлах — чистим весь результат
    for p in sorted(out.rglob("*")):
        if p.is_file() and _is_text_file(p):
            t = p.read_text(encoding="utf-8")
            t2, ndrop = strip_instance_marks(t, man)
            if ndrop:
                p.write_text(t2, encoding="utf-8")
                cleaned += 1

    (out / "EXPORT-README.md").write_text(_export_readme(man), encoding="utf-8")

    bad = leak_scan(out, man)
    for f in man.get("must_exist", []):
        if not (out / f).exists():
            bad.append((out / f, "ожидаемый файл шаблона отсутствует"))
    for f in [".env", "storage", "backups", ".obsidian", ".zcode", "docs/TEMPLATE.md"]:
        if (out / f).exists():
            bad.append((out / f, "локальный объект попал в экспорт"))
    if not bad:
        bad.extend(template_smoke(out))

    if bad:
        print("ПРОВЕРКА ШАБЛОНА ПРОВАЛЕНА:")
        for p, why in bad:
            print(f"  !! {p.relative_to(out)} — {why}")
        sys.exit("Template validation failed; private stage discarded, destination unchanged")

    nfiles = sum(1 for x in out.rglob("*") if x.is_file())
    print(f"Шаблон собран: {out}")
    print(f"  файлов: {nfiles} (скопировано {copied}, почищено {cleaned}), лик-проверка пройдена")
    return nfiles


# ---------------- команды ----------------

def cmd_task_new(a):
    project = check_project(a.project)
    TASKS_DIR.mkdir(exist_ok=True)
    tid = f"T-{next_task_id():04d}"
    path = TASKS_DIR / f"{tid}-{slugify(a.title)}.md"
    level = a.level or "UNKNOWN"
    level_note = "" if a.level else (
        " (НЕ классифицировано — назначить уровень по security/DATA_CLASSIFICATION.md "
        "до любого внешнего вызова; п.2 обзора Codex, T-0011)"
    )
    meta = {
        "id": tid,
        "title": a.title.strip(),
        "project": project,
        "status": "PLANNING",
        "scope_version": "2",
        "approved_scope": "",
        "priority": a.priority,
        "level": level,
    }
    if a.task_type:
        meta["type"] = a.task_type
    if getattr(a, "weight", None):
        meta["weight"] = a.weight
    if getattr(a, "acceptance", None) is not None:
        meta["acceptance"] = a.acceptance
    if project.casefold() == "ai-hub":
        meta["baseline_policy"] = task_acceptance.BASELINE_POLICY
    try:
        task_acceptance.mode(meta)
    except ValueError as error:
        sys.exit(str(error))
    meta.update({"created": now(), "assignee": ""})
    body = (
        f"## Исходный запрос\n{a.title}\n\n"
        f"## Обоснование\n{a.rationale}\n\n"
        f"## Цель\n{a.goal or '(уточните цель)'}\n\n"
        f"## Требования\n{bullets(a.require)}\n\n"
        f"## Критерии готовности\n{bullets(a.criteria)}\n\n"
        f"## Разрешено\n"
        f"- уровень конфиденциальности: {level}{level_note}\n"
        f"- инструменты: {a.tools or '(по умолчанию, см. AGENTS.md)'}\n"
        f"- модели: {a.models or '(по routing.yaml)'}\n\n"
        "## Чек-лист\n"
        "- [ ] Выполнить согласованные изменения.\n"
        "- [ ] Проверить критерии готовности.\n\n"
        f"## Результат\n\n"
        f"## История\n- {now()} — создана ({user()})\n"
    )
    write_task(path, meta, body)
    log_action("task.new", tid, a.title)
    print(f"Создана задача {tid}: {path.relative_to(HUB)}")
    _refresh_panel_tasks()


def _invalidate_route_approval(meta):
    """При смене маршрута сбросить и действующее, и отложенное согласование."""
    if meta.get("status") not in ("QUEUED", "RUNNING", "REVIEW", "WAITING_APPROVAL",
                                  "BLOCKED", "FAILED"):
        return False
    paused = meta.pop("paused_scope", "")
    changed = bool(paused or meta.get("approved_scope"))
    meta["approved_scope"] = ""
    return changed


def cmd_task_set_type(a):
    path = get_task_path(a.task_id)
    meta, body = read_task(path)
    check_task_ref(a.task_id, a.reference, meta, body)
    previous = meta.get("type") or "не задан"
    meta["type"] = a.task_type
    note = f"- {now()} — тип задачи: {previous} → {a.task_type} ({user()})"
    # Тип определяет маршрут и модель, поэтому после смены у согласованной
    # карточки согласование сбрасывается: нужен новый `task approve` (I-0040).
    if _invalidate_route_approval(meta):
        note += "; согласование сброшено — нужен новый task approve"
    body = append_to_section(body, "История", note)
    write_task(path, meta, body)
    log_action("task.set-type", meta.get("id", a.task_id), a.task_type)
    print(f"{a.task_id}: тип задачи → {a.task_type}.")


def cmd_task_set_weight(a):
    path = get_task_path(a.task_id)
    meta, body = read_task(path)
    check_task_ref(a.task_id, a.reference, meta, body)
    previous = meta.get("weight") or "по типу"
    meta["weight"] = a.weight
    note = f"- {now()} — вес задачи: {previous} → {a.weight} ({user()})"
    # Вес меняет порог окна Codex и маршрут, поэтому согласование сбрасывается.
    if _invalidate_route_approval(meta):
        note += "; согласование сброшено — нужен новый task approve"
    body = append_to_section(body, "История", note)
    write_task(path, meta, body)
    log_action("task.set-weight", meta.get("id", a.task_id), a.weight)
    print(f"{a.task_id}: вес задачи → {a.weight}.")


def cmd_task_launch(a):
    # Reserve the card under the same lock as assignment and status changes.
    with task_write_lock():
        path = get_task_path(a.task_id)
        meta, body = read_task(path)
        check_task_ref(a.task_id, a.reference, meta, body)
        if meta.get("status") != "QUEUED" or meta.get("approved_scope") != scope_digest(meta, body):
            sys.exit("Запуск доступен для согласованной карточки в очереди.")
        if meta.get("assignee") != "codex" or meta.get("level") not in {"L0", "L1"}:
            sys.exit("Для этого запуска назначьте Codex и проверьте допустимость данных L0–L1.")
        check_project(meta.get("project", ""))
        import catalog
        import dispatch

        launch = dispatch.build_brief(a.task_id, effort=a.effort, effort_reason=a.effort_reason)["launch"]
        if not launch["allow"] or launch["route"] != "standard":
            sys.exit("Запуск Codex остановлен. " + ". ".join(launch["blockers"] or [launch["why"]]))
        codex = codexbin.find_codex()
        if not codex:
            sys.exit("Codex CLI не найден.")
        # Send the identifier and local entry point. The task body is read in the executor.
        prompt = (
            f"Рабочая карточка {a.task_id} в AI-Hub по адресу {HUB}. "
            f"В локальной оболочке открой task context {a.task_id} через {HUB / 'tools' / 'hub.py'}. "
            "Начни с указанных инструкций и паспорта проекта. Полная карточка доступна по запросу. "
            f"Работай в согласованных границах. Для команд записи CLI используй --ref {a.reference}."
        )
        attempt = secrets.token_hex(16)
        _mutate(a.task_id, "статус → RUNNING", reference=a.reference,
                note="запуск отдельной сессии codex", new_status="RUNNING", codex_launch_attempt=attempt)
    try:
        with tempfile.TemporaryDirectory(prefix="ai-hub-codex-") as session_dir:
            command = [codex, "--cd", session_dir,
                       *catalog.codex_args(launch["model"], launch["effort"])]
            if a.no_daemon:
                command.append("--no-daemon")
            result = subprocess.run([*command, prompt], cwd=session_dir, check=False)
    except OSError as exc:
        finish_launched_session(a.task_id, a.reference, "не удалось запустить codex", attempt=attempt)
        sys.exit(f"Не удалось запустить Codex: {exc}")
    except KeyboardInterrupt:
        finish_launched_session(a.task_id, a.reference, "сессия codex прервана", attempt=attempt)
        raise SystemExit(130)
    finish_launched_session(a.task_id, a.reference, "сессия codex завершилась до закрытия задачи", attempt=attempt)
    if result.returncode:
        sys.exit(result.returncode)


def finish_launched_session(task_id, reference, note, *, attempt):
    with task_write_lock():
        meta, body = read_task(get_task_path(task_id))
        if (meta.get("status") == "RUNNING" and meta.get("assignee") == "codex"
                and meta.get("codex_launch_attempt") == attempt and not meta.get("wait_reason")
                and task_ref(meta, body) == reference):
            _mutate(task_id, "статус → BLOCKED", reference=reference,
                    note=note, new_status="BLOCKED")


def cmd_task_list(a):
    tasks = sorted(TASKS_DIR.glob("T-*.md"))
    if not tasks:
        print("Задач нет. Создайте: python tools/hub.py task new \"Название\"")
        return
    rows = []
    for p in tasks:
        meta, _ = read_task(p)
        if a.status and meta.get("status") != a.status:
            continue
        if a.project and project_key(meta.get("project")) != project_key(a.project):
            continue
        rows.append(meta)
    if getattr(a, "limit", None):
        rows = list(reversed(rows))[:a.limit]
    if getattr(a, "json", False):
        keys = ("id", "status", "priority", "project", "level", "type", "title")
        print(json.dumps([{key: meta.get(key, "") for key in keys} for meta in rows],
                         ensure_ascii=False, indent=2))
        return
    print(f"{'ID':<9}{'STATUS':<18}{'PRI':<8}{'PROJECT':<14}TITLE")
    for meta in rows:
        print(f"{meta.get('id', '?'):<9}{meta.get('status', '?'):<18}"
              f"{meta.get('priority', '?'):<8}{meta.get('project', '?'):<14}{meta.get('title', '')}")


def cmd_task_show(a):
    path = get_task_path(a.task_id)
    text = path.read_text(encoding="utf-8")
    if not (a.with_ref or a.ref_only):
        print(text)
        return
    meta, body = parse_task(text)
    if meta.get("id") != a.task_id:
        sys.exit(f"Номер в карточке не совпадает с её именем: {path.name}")
    if a.with_ref:
        print(f"Ссылка для --ref: {task_ref(meta, body)}\n\n{text}")
    else:
        print(task_ref(meta, body))


def cmd_task_context(a):
    path = get_task_path(a.task_id)
    meta, body = read_task(path)
    if meta.get("id") != a.task_id:
        sys.exit(f"Номер в карточке не совпадает с её именем: {path.name}")

    project = meta.get("project", "")
    print(f"# {a.task_id} — {meta.get('title', '')}")
    print(f"Проект: {project} · статус: {meta.get('status', '')} · "
          f"исполнитель: {meta.get('assignee') or 'не назначен'} · данные: {meta.get('level') or 'UNKNOWN'} · "
          f"тип: {meta.get('type') or 'не задан'} · вес: {meta.get('weight') or 'по типу'}")
    print(f"Ссылка для --ref: {task_ref(meta, body)}")
    print(f"Полная карточка: {path}")
    try:
        print(f"Приёмка: {task_acceptance.mode(meta)}")
    except ValueError as error:
        print(f"Приёмка: {error}")
    print("\n## Вход в работу")
    print(f"- Общие инструкции: {HUB / 'AGENTS.md'}; протокол задач: {HUB / 'docs' / 'AGENT_PROTOCOL.md'}.")
    print(f"- Память и знания: {HUB / 'docs' / 'MEMORY_STANDARD.md'}, {HUB / 'knowledge' / 'INDEX.md'}.")
    print(f"- Реестр до постановки задачи: {HUB / 'plans' / 'README.md'} (DRAFT — мысль, ACTIVE — согласовано).")
    print(f"- Классификация данных: {HUB / 'security' / 'DATA_CLASSIFICATION.md'}.")
    canonical = resolve_project(project)
    if canonical and canonical != "general":
        passport = HUB / "projects" / canonical / "PROJECT.md"
        if passport.is_file():
            print(f"- Паспорт: {passport}. Сверь рабочую среду и прочитай инструкции проекта и компонента.")
            route = passport.read_text(encoding="utf-8")
            working = re.search(r"(?im)^- .*рабоч(?:ая папка|ий каталог).*$", route)
            if working:
                print(working.group())
            elif project == "ai-hub":
                print(f"- Рабочий каталог: {HUB}.")
            instructions = re.search(r"(?im)^- \[Инструкции проекта\]\(([^)]+)\)", route)
            if instructions:
                print(f"- Инструкции проекта: {(passport.parent / instructions[1]).resolve()}")
        else:
            print(f"- Паспорт проекта отсутствует. Уточни рабочую среду по {HUB / 'projects'}.")

    parts = re.split(r"^## ([^\n]+)\n", body, flags=re.M)
    sections = dict(zip(parts[1::2], parts[2::2]))
    for heading in ("Исходный запрос", "Цель", "Обоснование", "Требования", "Критерии готовности",
                    "Разрешено", "Подзадачи", "Чек-лист", "Результат"):
        section = sections.get(heading, "").strip()
        if section:
            print(f"\n## {heading}\n\n{section}")

    history = sections.get("История", "").splitlines()
    checkpoint_tag = f"[checkpoint:{scope_digest(meta, body)}]"
    next_steps = [line for line in history
                  if ("[checkpoint:" not in line or checkpoint_tag in line) and re.match(
        r"^- .*? — заметка — Следующий шаг: \S", line)]
    if next_steps and meta.get("status") not in ("COMPLETED", "CANCELLED"):
        print(f"\n## Следующий шаг\n\n{next_steps[-1].replace(checkpoint_tag, '').strip()}")
    handoffs = [line for line in history if re.match(
        r"^- .*? — назначен исполнитель — [a-z]+ → [a-z]+ — ", line)]
    if handoffs:
        print(f"\n## Последняя передача\n\n{handoffs[-1]}")
    marker = f"[steps:{scope_digest(meta, body)}:"
    milestones = [line for line in history if marker in line or re.match(
        r"^- .*? — (?:взята в работу|статус → (?:RUNNING|REVIEW|BLOCKED|WAITING_APPROVAL)|"
        r"завершена с ошибкой)(?: — | \()", line)]
    if milestones:
        print("\n## Последние этапы\n\n" + "\n".join(milestones[-3:]))


def scope_digest(meta, body):
    # История, чек-лист и результаты могут меняться после согласования.
    parts = re.split(r"^## (.+?)\s*$", body, flags=re.M)
    scope = [(key, meta.get(key, "")) for key in ("title", "project", "level")]
    # Уже согласованные v1 остаются действительны до пересогласования.
    if str(meta.get("scope_version", "")) == "2":
        scope.extend((key, meta.get(key, "")) for key in ("type", "weight"))
    if "acceptance" in meta:
        scope.append(("acceptance", meta["acceptance"]))
    if "baseline_policy" in meta:
        scope.append(("baseline_policy", meta["baseline_policy"]))
    scope.extend((heading, value.strip()) for heading, value in zip(parts[1::2], parts[2::2])
                 if heading not in ("История", "Чек-лист", "Результат"))
    return hashlib.sha256(json.dumps(scope, ensure_ascii=False).encode()).hexdigest()


def task_ref(meta, body):
    return f"{meta.get('id', '')}:{scope_digest(meta, body)}"


def legacy_scope(meta):
    """Постановка старого формата: тип, вес и режим приёмки вне отпечатка.

    В v1 такие поля не входят в approved_scope, поэтому замена веса не меняет
    ref и обходит приёмку (T-9000, ревью D1). Закрывать такую карточку можно
    только после пересогласования: task approve переводит постановку на v2.
    """
    return str(meta.get("scope_version", "")) != "2"


def legacy_message(action="закрыть"):
    return (f"Постановку старого формата нельзя {action}: тип, вес и режим приёмки "
            "не входят в согласованный отпечаток. Верните карточку в PLANNING "
            "(из REVIEW сначала BLOCKED), выполните task approve и task start, "
            "затем повторите действие с новым ref.")


def check_task_ref(task_id, reference, meta, body):
    if meta.get("id") != task_id or reference != task_ref(meta, body):
        sys.exit(f"Ссылка не соответствует карточке {task_id} «{meta.get('title', '')}». "
                 "Сверьте номер и постановку, затем откройте её через task show --with-ref.")


def _unchecked_checklist(body):
    m = re.search(r"^## Чек-лист[ \t]*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    if not m:
        return []
    return [line.strip()[6:].strip() for line in m.group(1).splitlines()
            if line.strip().startswith("- [ ]")]


def stages_required(body, digest, folder):
    return (f"[steps:{digest}:" in body or bool(re.search(r"^## Подзадачи[ \t]*$", body, re.M))
            or any(folder.glob(f"step-{digest}-*.json"))
            or any(folder.glob(f"started-{digest}-*")))


def _refresh_panel_tasks():
    """Пересобрать storage/tasks.json сразу после изменения карточки.

    Панель читает список задач из storage/tasks.json. Раньше его обновляло
    только задание Планировщика «AI-Hub tasks» раз в минуту, поэтому новый
    статус доезжал до панели с задержкой до минуты (T-9000). Ошибка пересборки
    не должна отменять изменение карточки: сообщаем и продолжаем.
    """
    if not STORAGE_DIR.is_dir():
        return
    try:
        import balances
        balances.write_tasks_cache(STORAGE_DIR / "tasks.json", root=HUB)
    except Exception as exc:  # панель не должна ломать работу с задачами
        print(f"Панель: storage/tasks.json не пересобран — {exc}", file=sys.stderr)


def _mutate(task_id, action, *, reference, note=None, new_status=None, result=None,
            criteria_checked=False, approve=False, assignee=None, handoff=None, force=False,
            commit=None, commit_paths=None, start=False, expected_status=None, worker_attempt=None,
            event_wait=None, resume_event=False, codex_launch_attempt=None):
    path = get_task_path(task_id)
    meta, body = read_task(path)
    check_task_ref(task_id, reference, meta, body)
    if expected_status and meta.get("status") != expected_status:
        sys.exit(f"Карточка изменила статус: ожидается {expected_status}, сейчас {meta.get('status')}.")
    if event_wait is not None or resume_event:
        if meta.get("status") != "RUNNING" or meta.get("worker_attempt"):
            sys.exit("Ожидание доступно только для RUNNING вне автоматической попытки.")
        if legacy_scope(meta) or meta.get("approved_scope") != scope_digest(meta, body):
            sys.exit("Нет согласования текущей постановки.")
        if resume_event:
            if not meta.get("wait_reason"):
                sys.exit("Ожидание уже снято.")
            for key in ("wait_reason", "wait_since", "wait_due"):
                meta.pop(key, None)
            meta.pop("codex_launch_attempt", None)
        else:
            if meta.get("wait_reason"):
                sys.exit("Ожидание уже задано. Сначала возобновите задачу.")
            meta.update(event_wait)
    if worker_attempt is not None:
        if not re.fullmatch(r"[0-9a-f]{32}", worker_attempt):
            sys.exit("Некорректная метка попытки worker.")
        if new_status == "RUNNING":
            if meta.get("status") != "QUEUED" or expected_status != "QUEUED":
                sys.exit("Worker может взять только ожидающую карточку.")
        elif (new_status not in ("REVIEW", "BLOCKED") or meta.get("status") != "RUNNING"
              or meta.get("worker_attempt") != worker_attempt):
            sys.exit("Карточка уже не принадлежит этой попытке worker.")
    if new_status:
        if new_status not in STATUSES:
            sys.exit(f"Недопустимый статус: {new_status}. Допустимо: {', '.join(STATUSES)}")
        old_status = meta.get("status", "")
        if (old_status in TRANSITIONS and old_status != new_status
                and new_status not in TRANSITIONS[old_status] and not force):
            allowed = ", ".join(sorted(TRANSITIONS[old_status])) or "нет"
            sys.exit(f"Переход {old_status} → {new_status} не разрешён (допустимо: {allowed}). "
                     "Для осознанного обхода добавьте --force — он попадёт в историю.")
        digest = scope_digest(meta, body)
        if start:
            # WAITING_APPROVAL бывает и до первого согласования. Восстанавливаем
            # только сохранённую при паузе версию, не текущий текст карточки.
            approved = meta.get("paused_scope" if old_status == "WAITING_APPROVAL" else "approved_scope")
            if legacy_scope(meta):
                sys.exit(legacy_message("взять в работу"))
            if approved != digest:
                sys.exit("Нет согласования текущей постановки. Сначала task approve.")
            meta["approved_scope"] = digest
        elif approve:
            if meta.get("status") not in ("PLANNING", "WAITING_APPROVAL", "QUEUED"):
                sys.exit("Для пересогласования верните постановку в PLANNING.")
            if not (note or "").strip():
                sys.exit("Укажите ответ владельца в --note.")
            placeholders = {
                "Цель": {"(уточните цель)", "(уточнить)", "Зачем задача нужна и какой результат считается успехом."},
                "Критерии готовности": {"(не задано)", "Проверяемое условие 1", "Проверяемое условие 2"},
            }
            if "approved_scope" in meta or "## Обоснование" in body:
                placeholders["Обоснование"] = {"Наблюдение и источник, гипотеза, альтернативы, выбор и границы."}
            for heading, examples in placeholders.items():
                matches = re.findall(rf"^## {heading}[ \t]*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
                if len(matches) > 1:
                    sys.exit(f"Оставьте один раздел «{heading}», чтобы все исполнители видели одну постановку.")
                lines = (matches[0] if matches else "").splitlines()
                values = [re.sub(r"^[-*](?:\s+\[[ xX]\])?(?:\s+|$)", "", line.strip()) for line in lines]
                if not any(value and value not in examples for value in values):
                    sys.exit(f"Заполните раздел «{heading}».")
            meta["scope_version"] = "2"
            digest = scope_digest(meta, body)
            meta["approved_scope"] = digest
        elif new_status in ("QUEUED", "RUNNING", "REVIEW", "COMPLETED"):
            if legacy_scope(meta):
                sys.exit(legacy_message())
            # Карточка без approved_scope могла попасть в работу до введения
            # согласования: смену статуса ей не ломаем, но закрытие требует
            # согласованной постановки (ревью T-9000, D5).
            legacy_active = (not meta.get("approved_scope")
                             and meta.get("status") in ("RUNNING", "REVIEW")
                             and new_status != "COMPLETED")
            if not legacy_active and meta.get("approved_scope") != digest:
                sys.exit("Постановка требует согласования владельца: task approve.")
        if new_status == "WAITING_APPROVAL" and old_status != new_status:
            if old_status in ("RUNNING", "REVIEW") and meta.get("approved_scope") == digest:
                meta["paused_scope"] = digest
            else:
                meta.pop("paused_scope", None)
        elif new_status != "WAITING_APPROVAL":
            meta.pop("paused_scope", None)
        if new_status in ("PLANNING", "WAITING_APPROVAL"):
            meta["approved_scope"] = ""
        if new_status == "COMPLETED":
            if not result and _section_is_empty(body, "Результат"):
                sys.exit("Заполните раздел «Результат» или передайте --result.")
            if not criteria_checked:
                sys.exit("После сверки критериев выполните task complete с --criteria-checked.")
            folder = HUB / "artifacts" / task_id
            if stages_required(body, digest, folder):
                import steps
                try:
                    steps.check_completion(meta, body, folder)
                except (ValueError, OSError, TypeError, KeyError, AttributeError,
                        steps.delegate.DelegateError) as error:
                    sys.exit(f"Приёмка этапов остановлена. {error}")
            unchecked = _unchecked_checklist(body)
            if unchecked and not force:
                preview = "; ".join(unchecked[:3]) + (" …" if len(unchecked) > 3 else "")
                sys.exit(f"В чек-листе остались неотмеченные пункты: {preview}. "
                         "Отметьте их или выполните с --force.")
            note = "критерии готовности сверены"
            if unchecked:
                note += f"; чек-лист не отмечен ({len(unchecked)} п.), --force"
            try:
                evidence = task_acceptance.verify(task_acceptance.folder(HUB, task_id), meta, digest)
            except (ValueError, OSError, RuntimeError) as error:
                sys.exit(f"Приёмка остановлена: {error}")
            if evidence:
                note += f"; {evidence}"
        if new_status != old_status:
            for key in ("wait_reason", "wait_since", "wait_due"):
                meta.pop(key, None)
            meta.pop("codex_launch_attempt", None)
        if codex_launch_attempt is not None:
            meta["codex_launch_attempt"] = codex_launch_attempt
        meta["status"] = new_status
        if new_status == "RUNNING" and worker_attempt:
            meta["worker_attempt"] = worker_attempt
        else:
            meta.pop("worker_attempt", None)
    if assignee is not None:
        previous = meta.get("assignee")
        transferring = previous and previous != "unassigned" and previous != assignee
        if transferring and not handoff:
            sys.exit("При смене исполнителя укажите --handoff: что готово, что проверено, следующий шаг.")
        if previous != assignee:
            meta.pop("codex_launch_attempt", None)
        if handoff:
            label = f"{previous} → {assignee}" if transferring else assignee
            note = f"{label} — {' '.join(handoff.split())}"
        meta["assignee"] = assignee
    if result:
        body = append_to_section(body, "Результат", result)
    hist = f"- {now()} — {action}{(' — ' + note) if note else ''} ({user()})"
    body = append_to_section(body, "История", hist)
    write_task(path, meta, body)
    log_action(f"task.{action}", meta.get("id", task_id), note or new_status or "")
    print(f"{meta.get('id', task_id)}: {action} выполнено. Статус: {meta.get('status')}")
    if new_status or assignee is not None or event_wait is not None or resume_event:
        _refresh_panel_tasks()
    if new_status in ("COMPLETED", "FAILED") and commit is not False:
        _auto_commit(meta, body, path, commit_paths,
                     event="fail" if new_status == "FAILED" else "complete")


def _auto_commit(meta, body, path, paths=None, event="complete"):
    """Коммит после закрытия задачи. Ошибка коммита не отменяет закрытие."""
    try:
        from commits import auto_commit
    except Exception as exc:  # модуль рядом с hub.py; окружение без него не ломаем
        print(f"Автокоммит: пропущен — модуль commits недоступен ({exc})")
        return None
    outcome = auto_commit(meta.get("id", ""), meta=meta, body=body, task_file=path,
                          paths=paths, event=event)
    status = outcome.get("status")
    task_id = meta.get("id", "")
    if status == "committed":
        print(f"Автокоммит: {outcome['commit']} — {outcome['subject']} "
              f"({outcome['files']} файл(ов))")
        for warning in outcome.get("warnings") or []:
            print(f"  --  {warning}")
        log_action("commit.auto", task_id, f"{outcome['commit']} {outcome['files']}")
    elif status == "skipped":
        if outcome.get("reason"):
            print(f"Автокоммит: пропущен — {outcome['reason']}")
    else:
        print(f"Автокоммит НЕ создан: {outcome.get('reason', '')}", file=sys.stderr)
        log_action("commit.blocked", task_id, outcome.get("reason", ""))
    return outcome


def cmd_task_assign(a):
    _mutate(a.task_id, "назначен исполнитель", reference=a.reference,
            note=a.assignee, assignee=a.assignee, handoff=(a.handoff or "").strip())


def cmd_task_approve(a):
    _mutate(a.task_id, "постановка согласована", reference=a.reference,
            note=a.note, new_status="QUEUED", approve=True)


def cmd_task_status(a):
    if a.status == "COMPLETED":
        sys.exit("Для закрытия используйте task complete с результатом и отметкой сверки критериев.")
    _mutate(a.task_id, f"статус → {a.status}", reference=a.reference, note=a.note,
            new_status=a.status, force=getattr(a, "force", False),
            expected_status=getattr(a, "expect_status", None), worker_attempt=getattr(a, "worker_attempt", None))


# Статусы, из которых работа возобновляется после паузы: здесь нужна заметка,
# что именно продолжается, иначе «в работе» ничем не отличается от «ждёт» (T-9000).
START_PAUSED = ("WAITING_APPROVAL", "REVIEW", "BLOCKED", "FAILED")


def cmd_task_wait(a):
    reason = " ".join(a.reason.split())
    if not reason or len(reason) > 180:
        sys.exit("Укажите причину ожидания до 180 символов.")
    due = a.due or ""
    if due:
        try:
            if dt.datetime.strptime(due, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M") != due:
                raise ValueError
        except ValueError:
            sys.exit("Срок в местном времени: ГГГГ-ММ-ДД ЧЧ:ММ.")
    _mutate(a.task_id, "в ожидании", reference=a.reference,
            note=reason + (" · до " + due if due else ""),
            event_wait={"wait_reason": reason, "wait_since": now(), "wait_due": due})


def cmd_task_start(a):
    """Явное взятие в работу: одна команда вместо угадывания статуса."""
    path = get_task_path(a.task_id)
    meta, body = read_task(path)
    check_task_ref(a.task_id, a.reference, meta, body)
    status = meta.get("status", "")
    if status == "RUNNING" and meta.get("wait_reason"):
        explanation = " ".join((a.note or "").split())
        if not explanation:
            sys.exit("Укажите --note: какое событие произошло или почему возобновляем работу.")
        return _mutate(a.task_id, "ожидание снято", reference=a.reference,
                       note=explanation, resume_event=True)
    if status == "RUNNING":
        sys.exit(f"{a.task_id} уже в работе. Для хода работы используйте task note.")
    if status not in ("QUEUED",) + START_PAUSED:
        sys.exit(f"Из {status} в работу не берут: нужен task approve (PLANNING) или новая задача. "
                 "task start работает для QUEUED, WAITING_APPROVAL, REVIEW, BLOCKED и FAILED.")
    note = (a.note or "").strip()
    if status in START_PAUSED and not note:
        sys.exit("Укажите --note: почему возвращаемся к работе (что сказал владелец / что делаем). "
                 "Заметка попадёт в историю.")
    _mutate(a.task_id, "взята в работу", reference=a.reference, note=note or None,
            new_status="RUNNING", start=True)


def cmd_task_note(a):
    _mutate(a.task_id, "заметка", reference=a.reference, note=a.text)


# A portable handoff is an explicitly curated checkpoint, not a transcript.
CHECKPOINT_PART = re.compile(r"[a-zA-Z0-9_-]{1,48}\Z")
CHECKPOINT_EVIDENCE = re.compile(r"[a-zA-Z0-9_./-]{1,220}\Z")
CHECKPOINT_UNSAFE = re.compile(r"(?i)(?:\[checkpoint|\[handoff|[\x00-\x1f\x7f]|[\u202a-\u202e\u2066-\u2069]|\x60|https?://|\\\\|[a-z]:[\\/]|\.env\b|storage/|backups/|(?:api[_ -]?key|password|token|secret|authorization|bearer|пароль|секрет)\s*[:=]|\bsk-[a-z0-9_-]{8,})")


def checkpoint_fields(task_id, part_id, fields, evidence, root=None):
    """Validate only explicit, bounded coordinator-curated data. Never read evidence content."""
    if not re.fullmatch(r"T-\d{4,}", task_id) or (part_id and not CHECKPOINT_PART.fullmatch(part_id)):
        raise ValueError("invalid checkpoint task/part")
    if len(fields) != 3 or any(type(v) is not str or not v.strip() or len(v) > 600
                              or CHECKPOINT_UNSAFE.search(v) or " · " in v for v in fields):
        raise ValueError("checkpoint fields are unsafe or exceed 600 characters")
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 5 or any(type(x) is not str for x in evidence) or len(set(evidence)) != len(evidence):
        raise ValueError("checkpoint requires 1–5 distinct evidence pointers")
    root = Path(root or HUB)
    prefix = ("artifacts", task_id) + ((part_id,) if part_id else ())
    for pointer in evidence:
        if not isinstance(pointer, str) or not CHECKPOINT_EVIDENCE.fullmatch(pointer):
            raise ValueError("unsafe evidence pointer")
        bits = pointer.split("/")
        if tuple(bits[:len(prefix)]) != prefix or any(x in ("", ".", "..") for x in bits):
            raise ValueError("evidence outside checkpoint task/part")
        if (not bits[-1].lower().endswith((".md", ".json", ".txt", ".patch", ".diff"))
                or any(x.startswith(".") or re.search(r"(?i)(?:prompt|stdout|stderr|transcript|secret|credential|auth|token|raw|dump|journal|storage|backups)", x) for x in bits[2:])
                or bits[-1].lower() in ("meta.json", "run.json")):
            raise ValueError("evidence must be a curated artifact, not raw session payload")
        path = root
        for bit in bits:
            path = path / bit
            info = path.lstat()
            if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("reparse evidence path")
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("evidence must be an existing regular single-link file")
    return {"done": fields[0], "checked": fields[1], "next": fields[2], "evidence": evidence}


def checkpoint_handoff(task_id, meta, body, *, part_id="", part="", required=False, root=None):
    """Latest matching explicitly curated note; no arbitrary history or artifact text."""
    scope = scope_digest(meta, body)
    if part_id and (not CHECKPOINT_PART.fullmatch(part_id) or not part.strip()):
        if required:
            raise ValueError("continuation needs exact part ID and description")
        return None
    part_hash = hashlib.sha256(part.strip().encode("utf-8")).hexdigest() if part_id else ""
    history = re.findall(r"^## История[ \t]*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    if len(history) > 1:
        raise ValueError("ambiguous checkpoint history")
    records = (history[0] if history else "").splitlines()
    prefix = " — заметка — Следующий шаг: "
    for line in reversed(records):
        if prefix not in line:
            continue
        if "[handoff:" not in line:
            if not part_id and "[checkpoint:" in line:
                if required:
                    raise ValueError("latest checkpoint is legacy; commit curated continuation")
                return None
            continue
        match = re.fullmatch(r"- [^\n]{1,260} — заметка — Следующий шаг: (.*?) · Готово: (.*?) · Проверка: (.*?) \[handoff:(\{.*\})\] \[checkpoint:([0-9a-f]{64})\]", line)
        if not match:
            raise ValueError("malformed curated checkpoint; coordinator must reconcile")
        following, done, checked, raw, tag = match.groups()
        try:
            marker = json.loads(raw)
        except (ValueError, TypeError) as exc:
            raise ValueError("invalid checkpoint metadata") from exc
        if not isinstance(marker, dict) or set(marker) != {"v", "part", "part_hash", "evidence"} or marker["v"] != 1 or not isinstance(marker["part"], str) or not isinstance(marker["part_hash"], str):
            raise ValueError("invalid checkpoint metadata")
        if marker["part"] != part_id:
            continue
        if tag != scope or marker["part_hash"] != part_hash or meta.get("approved_scope") != scope or meta.get("status") not in ("RUNNING", "QUEUED"):
            raise ValueError("stale or unapproved checkpoint; coordinator must reconcile")
        if meta.get("wait_reason"):
            raise ValueError("checkpoint is waiting for an external prerequisite; resume task first")
        result = checkpoint_fields(task_id, part_id, [done, checked, following], marker["evidence"], root)
        result["id"] = hashlib.sha256(line.encode("utf-8")).hexdigest()
        return result
    if required:
        raise ValueError("no validated continuation checkpoint; coordinator must commit one")
    return None


def cmd_task_checkpoint(a):
    """Одна запись для следующего исполнителя, совместимая с обычными заметками."""
    meta, body = read_task(get_task_path(a.task_id))
    check_task_ref(a.task_id, a.reference, meta, body)
    if meta.get("status") != "RUNNING" or meta.get("approved_scope") != scope_digest(meta, body):
        sys.exit("Для фиксации этапа нужна согласованная задача в RUNNING.")
    done, checked, following = [" ".join(value.split()) for value in (a.done, a.checked, a.following)]
    if not all((done, checked, following)):
        sys.exit("Укажите результат этапа, проверку и следующий шаг.")
    marker = ""
    evidence = list(getattr(a, "evidence", []) or [])
    part_id = getattr(a, "part_id", "") or ""
    part = getattr(a, "part", "") or ""
    if evidence or part_id or part:
        try:
            if bool(part_id) != bool(part.strip()):
                raise ValueError("checkpoint part ID and description must be provided together")
            checkpoint_fields(a.task_id, part_id, [done, checked, following], evidence)
        except (ValueError, OSError) as error:
            sys.exit(str(error))
        part_hash = hashlib.sha256(part.strip().encode("utf-8")).hexdigest() if part_id else ""
        marker = " [handoff:" + json.dumps({"v": 1, "part": part_id, "part_hash": part_hash,
                                            "evidence": evidence}, separators=(",", ":")) + "]"
    _mutate(a.task_id, "заметка", reference=a.reference,
            note=f"Следующий шаг: {following} · Готово: {done} · Проверка: {checked}{marker} [checkpoint:{scope_digest(meta, body)}]")
    _refresh_panel_tasks()


def _section_is_empty(body: str, heading: str) -> bool:
    """True, если раздел '## heading' отсутствует или не содержит текста."""
    m = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m is None or not m.group(1).strip()


def cmd_task_verify(a):
    meta, body = read_task(get_task_path(a.task_id))
    check_task_ref(a.task_id, a.reference, meta, body)
    digest = scope_digest(meta, body)
    if legacy_scope(meta):
        sys.exit(legacy_message("принять по протоколу"))
    if meta.get("status") not in ("RUNNING", "REVIEW") or meta.get("approved_scope") != digest:
        sys.exit("Протокол записывается только для согласованной задачи в RUNNING или REVIEW.")
    try:
        root = task_acceptance.folder(HUB, a.task_id)
        result_options = {"result_files": a.result_file} if getattr(a, "result_file", None) else {}
        task_acceptance.record(root, meta, digest, checked=a.checked, artifacts=a.artifact,
                               executor=a.executor, reviewer=a.reviewer, review=a.review_artifact,
                               baseline_artifact=getattr(a, "baseline_artifact", None), **result_options)
    except (ValueError, OSError, RuntimeError) as error:
        sys.exit(f"Протокол не записан: {error}")
    print(f"{a.task_id}: записан протокол {root / 'acceptance.json'}.")


def cmd_task_baseline_context(a):
    meta, body = read_task(get_task_path(a.task_id))
    check_task_ref(a.task_id, a.reference, meta, body)
    digest = scope_digest(meta, body)
    if legacy_scope(meta) or meta.get("status") not in ("RUNNING", "REVIEW") or meta.get("approved_scope") != digest:
        sys.exit("Baseline context requires approved RUNNING or REVIEW task")
    try:
        root = task_acceptance.folder(HUB, a.task_id)
        print(json.dumps(task_acceptance.baseline_context(root, meta, digest, a.result_file), ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError) as error:
        sys.exit(f"Baseline context refused: {error}")


def cmd_task_complete(a):
    _mutate(a.task_id, "завершена", reference=a.reference, new_status="COMPLETED",
            result=(a.result or "").strip(), criteria_checked=a.criteria_checked,
            force=getattr(a, "force", False), commit=not getattr(a, "no_commit", False),
            commit_paths=getattr(a, "commit_paths", None))


def cmd_task_fail(a):
    _mutate(a.task_id, "завершена с ошибкой", reference=a.reference,
            note=a.reason, new_status="FAILED", result=a.reason,
            commit=not getattr(a, "no_commit", False))


def cmd_task_cancel(a):
    _mutate(a.task_id, "отменена", reference=a.reference, note=a.reason, new_status="CANCELLED")


# ---------------- планы (D-033, заменяет D-020) ----------------
#
# План — единственный реестр до постановки задачи. DRAFT — мысль, которую ещё
# проверяют (бывшая идея); ACTIVE — согласованная работа; PAUSED/REJECTED —
# отложена/отклонена с причиной; DONE/CANCELLED — закрыта. Реестр живёт отдельно
# от tasks/, чтобы «сырое» не выглядело как согласованная работа.

PLANS_DIR = HUB / "plans"
PLAN_STATUSES = ("DRAFT", "ACTIVE", "PAUSED", "REJECTED", "DONE", "CANCELLED")
PLAN_TRANSITIONS = {
    "DRAFT": {"ACTIVE", "PAUSED", "REJECTED", "CANCELLED"},
    "ACTIVE": {"PAUSED", "DONE", "CANCELLED"},
    "PAUSED": {"ACTIVE", "REJECTED", "CANCELLED"},
    "REJECTED": set(),
    "DONE": set(),
    "CANCELLED": set(),
}
PLAN_NOTE_REQUIRED = {"PAUSED", "REJECTED", "CANCELLED"}


def next_item_id(directory, prefix):
    return reserve_id(directory, prefix)


def get_item_path(directory, prefix, item_id):
    if not re.fullmatch(rf"{prefix}-[0-9]{{4,}}", item_id):
        sys.exit(f"Некорректный номер: {item_id} (ожидается {prefix}-0001)")
    matches = list(directory.glob(f"{item_id}-*.md")) + list(directory.glob(f"{item_id}.md"))
    if not matches:
        sys.exit(f"Запись не найдена: {item_id}")
    if len(matches) > 1:
        sys.exit(f"Номер {item_id} соответствует нескольким файлам. Уточните карточку.")
    return matches[0]


def resolve_project(name):
    """Каноническое имя существующего проекта без учёта регистра или None."""
    name = (name or "").strip()
    if name == "general":
        return "general"
    if not PROJECT_REF_RE.fullmatch(name):
        return None
    base = HUB / "projects"
    if not base.is_dir():
        return None
    matches = sorted(
        d.name for d in base.iterdir()
        if d.is_dir() and d.name.lower() == name.lower() and (d / "PROJECT.md").is_file()
    )
    return matches[0] if len(matches) == 1 else None


def project_key(name):
    """Ключ сравнения проектов: каноническое имя в нижнем регистре."""
    return (resolve_project(name) or (name or "")).lower()


def check_project(project):
    canonical = resolve_project(project)
    if canonical is None:
        sys.exit(f"Неизвестный идентификатор проекта: {project}. См. projects/.")
    return canonical


def _cell(text):
    return " ".join(str(text or "").split()).replace("|", "\\|")


def _sort_items(items):
    return sorted(items, key=lambda m: int(re.sub(r"\D", "", m.get("id", "0")) or 0))


def _write_index(directory, prefix, title, statuses):
    directory.mkdir(exist_ok=True)
    items = []
    for p in directory.glob(f"{prefix}-*.md"):
        try:
            meta, _ = read_task(p)
        except OSError:
            continue
        if meta.get("id"):
            items.append(meta)
    items = _sort_items(items)
    counts = {s: 0 for s in statuses}
    for m in items:
        counts[m.get("status", "")] = counts.get(m.get("status", ""), 0) + 1
    summary = " · ".join(f"{s}: {counts[s]}" for s in statuses if counts.get(s))
    lines = [
        f"# {title}",
        "",
        f"Обновлено: {now()} · всего: {len(items)}" + (f" · {summary}" if summary else ""),
        "",
        "Файл генерируется `python tools/hub.py` — правьте карточки, а не индекс.",
        "",
    ]
    lines += ["| № | Статус | Проект | Создан | План | Задачи |", "|---|---|---|---|---|---|"]
    for m in items:
        tasks = m.get("tasks") or m.get("historical_tasks") or "—"
        lines.append(f"| {m.get('id', '')} | {m.get('status', '')} | {m.get('project', '')} | "
                     f"{m.get('created', '')} | {_cell(m.get('title'))} | "
                     f"{_cell(tasks)} |")
    (directory / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _mutate_item(directory, prefix, item_id, *, action, note="", new_status=None,
                 statuses=None, fields=None, section=None, clear_fields=()):
    path = get_item_path(directory, prefix, item_id)
    meta, body = read_task(path)
    if meta.get("id") != item_id:
        sys.exit(f"Номер в карточке не совпадает с её именем: {path.name}")
    if new_status is not None:
        if statuses and new_status not in statuses:
            sys.exit(f"Недопустимый статус: {new_status}. Допустимо: {', '.join(statuses)}")
        meta["status"] = new_status
    for key in clear_fields:
        meta.pop(key, None)
    for key, value in (fields or {}).items():
        meta[key] = value
    meta["updated"] = now()
    hist = f"- {now()} — {action}{(' — ' + note) if note else ''} ({user()})"
    body = append_to_section(body, "История", hist)
    if note and section:
        body = append_to_section(body, section, f"- {now()} — {note}")
    write_task(path, meta, body)
    log_action(f"{prefix.lower()}.{action}", meta.get("id", item_id), note or new_status or "")
    if new_status is not None or fields or clear_fields:
        _refresh_panel_tasks()
    return meta


def _search_tokens(text):
    return {word for word in re.findall(r"[\w-]{4,}", (text or "").lower(), re.UNICODE)}


def find_similar(text, limit=3):
    """До трёх похожих планов и задач по пересечению слов (I-0022)."""
    tokens = _search_tokens(text)
    if len(tokens) < 2:
        return []
    rows = []
    for base in (PLANS_DIR, TASKS_DIR):
        if not base.is_dir():
            continue
        for path in base.glob("*.md"):
            try:
                meta, body = read_task(path)
            except OSError:
                continue
            score = len(tokens & _search_tokens(f"{meta.get('title', '')} {body[:1500]}"))
            if score >= 2 and meta.get("id"):
                rows.append((score, meta["id"], meta.get("title", ""), meta.get("status", "")))
    rows.sort(key=lambda item: (-item[0], item[1]))
    return rows[:limit]


def cmd_search(a):
    needle = a.text.strip()
    if not needle:
        sys.exit("Укажите текст для поиска.")
    pattern = re.compile(re.escape(needle), re.IGNORECASE)
    found = 0
    for folder in ("tasks", "plans", "knowledge", "docs"):
        base = HUB / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.md")):
            try:
                lines = path.read_text(encoding="utf-8-sig").splitlines()
            except OSError:
                continue
            heading = ""
            for number, line in enumerate(lines, 1):
                if line.startswith("#"):
                    heading = line.lstrip("# ").strip()
                if pattern.search(line):
                    if found >= a.limit:
                        continue
                    snippet = line.strip()
                    if len(snippet) > 140:
                        snippet = snippet[:137] + "…"
                    place = heading or "(без заголовка)"
                    print(f"{path.relative_to(HUB).as_posix()}:{number}: [{place}] {snippet}")
                    found += 1
    if not found:
        print(f"Совпадений нет: {needle}")
        sys.exit(1)
    if found >= a.limit:
        print(f"Показаны первые {a.limit}; сузьте запрос.")
    return found


def cmd_plan_add(a):
    project = check_project(a.project)
    PLANS_DIR.mkdir(exist_ok=True)
    pid = f"P-{next_item_id(PLANS_DIR, 'P'):04d}"
    title = (a.title or a.goal or "План")[:80]
    similar = find_similar(f"{title} {a.goal or ''} {a.why or ''}")
    if similar:
        print("Похожие записи — проверьте дубли:")
        for score, other_id, other_title, status in similar:
            print(f"  {other_id} ({status}): {other_title}")
    path = PLANS_DIR / f"{pid}-{slugify(title)}.md"
    meta = {
        "id": pid,
        "title": title,
        "status": "DRAFT",
        "project": project,
        "level": a.level or "UNKNOWN",
        "created": now(),
        "updated": now(),
        "tasks": "",
    }
    steps = "\n".join(f"- [ ] {s}" for s in (a.step or [])) or "- [ ] (уточнить шаги)"
    body = (
        f"## Цель и результат\n{(a.goal or '').strip() or '(уточнить)'}\n\n"
        f"## Зачем\n{(a.why or '').strip() or '(уточнить при разборе)'}\n\n"
        f"## Шаги\n{steps}\n\n"
        f"## Ограничения\n{(a.constraints or '').strip() or '- (уточнить)'}\n\n"
        "## Нужно от владельца\n\n"
        "## Связь с задачами\n\n"
        "## Результат\n\n"
        f"## История\n- {now()} — создан ({user()})\n"
    )
    write_task(path, meta, body)
    _write_index(PLANS_DIR, "P", "Реестр планов", PLAN_STATUSES)
    log_action("plan.new", pid, title)
    print(f"Создан план {pid}: {path.relative_to(HUB)}")


def cmd_plan_list(a):
    if not PLANS_DIR.exists():
        print("Планов нет. Добавьте: python tools/hub.py plan add \"...\"")
        return
    rows = []
    for p in PLANS_DIR.glob("P-*.md"):
        meta, body = read_task(p)
        if a.status and meta.get("status") != a.status:
            continue
        event_wait = meta.get("status") == "ACTIVE" and bool(meta.get("wait_reason")) and _section_is_empty(body, "Нужно от владельца")
        if getattr(a, "waiting", False) and not event_wait:
            continue
        if a.project and project_key(meta.get("project")) != project_key(a.project):
            continue
        rows.append({**meta, "_event_wait": event_wait})
    rows = _sort_items(rows)
    if not rows:
        if a.status or a.project or getattr(a, "waiting", False):
            print("Нет планов по заданному фильтру.")
        else:
            print("Планов нет. Добавьте: python tools/hub.py plan add \"...\"")
        return
    print(f"{'ID':<8}{'STATUS':<10}{'PROJECT':<12}{'CREATED':<17}TITLE")
    for meta in rows:
        shown = "WAITING" if meta.get("_event_wait") else meta.get("status", "?")
        print(f"{meta.get('id', '?'):<8}{shown:<10}"
              f"{meta.get('project', '?'):<12}{meta.get('created', '?'):<17}{meta.get('title', '')}")


def cmd_plan_show(a):
    print(get_item_path(PLANS_DIR, "P", a.plan_id).read_text(encoding="utf-8"))


def cmd_plan_status(a):
    note = a.note.strip()
    if a.status in PLAN_NOTE_REQUIRED and not note:
        sys.exit(f"Для {a.status} укажите --note: причину и условие возврата.")
    path = get_item_path(PLANS_DIR, "P", a.plan_id)
    meta, _ = read_task(path)
    old = meta.get("status", "")
    if old != a.status and old in PLAN_TRANSITIONS and a.status not in PLAN_TRANSITIONS[old]:
        allowed = ", ".join(sorted(PLAN_TRANSITIONS[old])) or "нет"
        sys.exit(f"Переход {old} → {a.status} не разрешён (допустимо: {allowed}).")
    _mutate_item(PLANS_DIR, "P", a.plan_id, action=f"статус → {a.status}",
                 note=note, new_status=a.status, statuses=PLAN_STATUSES,
                 clear_fields=("wait_reason", "wait_since", "wait_due") if a.status != "ACTIVE" else ())
    _write_index(PLANS_DIR, "P", "Реестр планов", PLAN_STATUSES)
    print(f"{a.plan_id}: статус {a.status}.")


def cmd_plan_wait(a):
    meta, body = read_task(get_item_path(PLANS_DIR, "P", a.plan_id))
    if meta.get("status") != "ACTIVE":
        sys.exit("Ожидание события доступно только для ACTIVE.")
    if not _section_is_empty(body, "Нужно от владельца"):
        sys.exit("Сначала снимите ожидание решения владельца: это другой вид ожидания.")
    if meta.get("wait_reason"):
        sys.exit("Ожидание уже задано. Сначала выполните plan resume.")
    reason = " ".join(a.reason.split())
    if not reason or len(reason) > 180:
        sys.exit("Укажите причину ожидания до 180 символов.")
    due = a.due or ""
    if due:
        try:
            value = dt.datetime.strptime(due, "%Y-%m-%d %H:%M")
            if value.strftime("%Y-%m-%d %H:%M") != due or value <= dt.datetime.now():
                raise ValueError
        except ValueError:
            sys.exit("Будущий срок в местном времени: ГГГГ-ММ-ДД ЧЧ:ММ.")
    _mutate_item(PLANS_DIR, "P", a.plan_id, action="в ожидании",
                 note=reason + (" · до " + due if due else ""),
                 fields={"wait_reason": reason, "wait_since": now(), "wait_due": due})
    _write_index(PLANS_DIR, "P", "Реестр планов", PLAN_STATUSES)
    print(f"{a.plan_id}: в ожидании.")


def cmd_plan_resume(a):
    meta, _ = read_task(get_item_path(PLANS_DIR, "P", a.plan_id))
    if meta.get("status") != "ACTIVE" or not meta.get("wait_reason"):
        sys.exit("Нет активного ожидания события.")
    note = " ".join((a.note or "").split())
    if not note:
        sys.exit("Укажите --note: какое событие произошло или почему продолжаете.")
    _mutate_item(PLANS_DIR, "P", a.plan_id, action="ожидание снято", note=note,
                 clear_fields=("wait_reason", "wait_since", "wait_due"))
    _write_index(PLANS_DIR, "P", "Реестр планов", PLAN_STATUSES)
    print(f"{a.plan_id}: ожидание снято.")


def cmd_plan_link(a):
    task_path = get_task_path(a.task)
    meta_task, _ = read_task(task_path)
    path = get_item_path(PLANS_DIR, "P", a.plan_id)
    meta, body = read_task(path)
    tasks = [x for x in re.split(r"[,\s]+", meta.get("tasks", "")) if x]
    if a.task not in tasks:
        tasks.append(a.task)
        body = append_to_section(body, "Связь с задачами",
                                 f"- {a.task} — «{meta_task.get('title', '')}» (добавлена {now()})")
    meta["tasks"] = ", ".join(tasks)
    meta["updated"] = now()
    body = append_to_section(body, "История", f"- {now()} — связан с задачей {a.task} ({user()})")
    write_task(path, meta, body)
    _write_index(PLANS_DIR, "P", "Реестр планов", PLAN_STATUSES)
    log_action("plan.link", a.plan_id, a.task)
    print(f"{a.plan_id}: связан с {a.task}.")


def cmd_plan_unlink(a):
    path = get_item_path(PLANS_DIR, "P", a.plan_id)
    meta, body = read_task(path)
    tasks = [x for x in re.split(r"[,\s]+", meta.get("tasks", "")) if x]
    if a.task not in tasks:
        sys.exit(f"{a.plan_id}: задачи {a.task} в плане нет.")
    meta["tasks"] = ", ".join(x for x in tasks if x != a.task)
    meta["updated"] = now()
    section = re.compile(r"(^## Связь с задачами[ \t]*\n)(.*?)(?=^## |\Z)", re.M | re.S)
    entry = re.compile(rf"^- {re.escape(a.task)} — .*\n?", re.M)
    body = section.sub(lambda match: match[1] + entry.sub("", match[2]), body, count=1)
    body = append_to_section(body, "История", f"- {now()} — связь с задачей {a.task} снята ({user()})")
    write_task(path, meta, body)
    _write_index(PLANS_DIR, "P", "Реестр планов", PLAN_STATUSES)
    log_action("plan.unlink", a.plan_id, a.task)
    print(f"{a.plan_id}: связь с {a.task} снята.")


def cmd_plan_index(a):
    _write_index(PLANS_DIR, "P", "Реестр планов", PLAN_STATUSES)
    print(f"Индекс обновлён: {(PLANS_DIR / 'INDEX.md').relative_to(HUB)}")


def cmd_project_new(a):
    if not PROJECT_ID_RE.fullmatch(a.name) or a.name == "general":
        sys.exit("Укажите идентификатор проекта строчными латинскими буквами, цифрами, дефисами или подчёркиваниями.")
    src = HUB / "projects" / "_TEMPLATE"
    dst = HUB / "projects" / a.name
    clash = [d.name for d in (HUB / "projects").iterdir()
             if d.is_dir() and d.name.lower() == a.name.lower()]
    if clash:
        sys.exit(f"Проект с таким именем уже существует (без учёта регистра): {clash[0]}. Используйте его.")
    if dst.exists():
        sys.exit(f"Каталог проекта уже существует: {dst}")
    shutil.copytree(src, dst)
    for p in dst.rglob("*.md"):
        p.write_text(p.read_text(encoding="utf-8").replace("<PROJECT_NAME>", a.name), encoding="utf-8")
    log_action("project.new", detail=a.name)
    print(f"Проект создан: {dst}\nЗаполните PROJECT.md и AGENTS.md, затем создайте задачи.")


def cmd_setup(a):
    """Мастер первой настройки (T-9000): знакомство, проекты, отчёт о доступном."""
    import onboard
    argv = []
    for flag in ("answers", "name", "role", "brand", "language", "detail",
                 "backup_root", "level"):
        value = getattr(a, flag, "")
        if value:
            argv += ["--" + flag.replace("_", "-"), value]
    for flag in ("yes", "check", "json", "no_projects", "quiet"):
        if getattr(a, flag, False):
            argv.append("--" + flag.replace("_", "-"))
    for root in a.scan or []:
        argv += ["--scan", root]
    code = onboard.run(argv, hub=HUB)
    if code:
        sys.exit(code)


def _tail_lines(path, count):
    """Последние count строк без чтения всего файла."""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        end = handle.tell()
        block = 64 * 1024
        data = b""
        position = end
        while position > 0 and data.count(b"\n") <= count:
            step = min(block, position)
            position -= step
            handle.seek(position)
            data = handle.read(step) + data
    return data.decode("utf-8", errors="replace").splitlines()[-count:]


def cmd_journal(a):
    if not JOURNAL_FILE.exists():
        print("Журнал пуст.")
        return
    if a.task:
        lines = JOURNAL_FILE.read_text(encoding="utf-8").splitlines()
        lines = [line for line in lines
                 if _journal_task(line) == a.task]
    else:
        lines = _tail_lines(JOURNAL_FILE, a.tail)
    for line in lines[-a.tail:]:
        record = _journal_record(line)
        if record is None:
            continue
        detail = (record.get("detail") or "")[:60]
        print(f"{record.get('ts', '?')}  {record.get('user', '?'):<10} "
              f"{record.get('action', '?'):<22} {record.get('task') or '':<8} {detail}")


def _journal_record(line):
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None


def _journal_task(line):
    record = _journal_record(line)
    return (record or {}).get("task")


def route_registry_problems():
    """Сверка единого реестра маршрутов: routes.yaml ↔ типы задач (I-0011)."""
    try:
        import route
    except Exception as error:  # noqa: BLE001 — doctor не должен падать
        return [f"tools/route.py не импортируется: {error}"]
    try:
        cfg = route.load_config()
    except Exception as error:  # noqa: BLE001
        return [f"config/routes.yaml не читается: {error}"]
    issues = []
    routes = cfg.get("routes") or {}
    if not routes:
        issues.append("config/routes.yaml: нет блока routes (именованные маршруты)")
    for name, spec in routes.items():
        for field in ("worker", "provider", "billing", "max_level"):
            if not str(spec.get(field) or "").strip():
                issues.append(f"маршрут {name}: не задано поле {field}")
        if not (spec.get("match") or []):
            issues.append(f"маршрут {name}: пустой match — модель не попадёт в журнал обучения")
    providers = {str(spec.get("provider") or "") for spec in routes.values()}
    for task_type, rule in (cfg.get("types") or {}).items():
        executor = str(rule.get("executor") or "")
        provider = str(rule.get("provider") or "")
        if executor in ("codex", "model") and provider and provider not in providers:
            issues.append(f"тип {task_type}: провайдер {provider} не связан ни с одним маршрутом")
    return issues


def client_instruction_problems():
    """Пользовательские файлы клиентов: единый блок правил AI-Hub (D-036)."""
    try:
        import client_instructions
    except Exception as error:  # noqa: BLE001 — doctor не должен падать
        return [f"tools/client_instructions.py не импортируется: {error}"]
    return client_instructions.problems()


# Каталоги, где Windows разрешает исполнять скрипты автоматизаций: вне их
# PowerShell работает в ConstrainedLanguage и .NET-вызовы (Add-Type) падают.
# Проверено 09.12.2026 после блокировки ИБ (план P-9000, docs/BACKGROUND_TASKS.md).
SCRIPT_ROOTS = (
    r"%LOCALAPPDATA%\AI-Hub",
    r"%LOCALAPPDATA%\Programs\PowerShell",
    r"%LOCALAPPDATA%\Programs\Python",
    r"%LOCALAPPDATA%\Programs\DeepSeek Harness",
)
# Дополнительные разрешённые каталоги задаются окружением (os.pathsep),
# чтобы не хардкодить сетевые пути конкретного контура в шаблоне.
_EXTRA_SCRIPT_ROOTS = tuple(
    root.strip() for root in os.environ.get("AI_HUB_SCRIPT_ROOTS", "").split(os.pathsep)
    if root.strip()
)


def _template_contour():
    """Контур, развёрнутый из шаблона или выпуска: манифеста docs/TEMPLATE.md в нём
    нет намеренно (D-014), признак — EXPORT-README.md или bootstrap/START-HERE.md."""
    return (HUB / "EXPORT-README.md").exists() or (HUB / "bootstrap" / "START-HERE.md").exists()


def _script_path_allowed(path):
    text = os.path.normcase(os.path.normpath(str(path)))
    candidates = [str(HUB)] + [os.path.expandvars(root) for root in SCRIPT_ROOTS + _EXTRA_SCRIPT_ROOTS]
    for root in candidates:
        root_text = os.path.normcase(os.path.normpath(str(root))).rstrip("\\/")
        if text == root_text or text.startswith(root_text + "\\"):
            return True
    return False


def automation_path_problems():
    """Скрипты автозадач должны лежать в разрешённых ИБ каталогах (P-9000)."""
    path = HUB / "config" / "autotasks.yaml"
    if not path.exists():
        # В развёрнутом из шаблона/выпуска контуре реестра автозадач ещё нет:
        # он появляется вместе с первой автоматизацией панели (D-014).
        if _template_contour():
            return []
        return [f"config/autotasks.yaml отсутствует: {path}"]
    from agents import load_autotasks

    try:
        jobs = load_autotasks(HUB)
    except (OSError, ValueError, KeyError) as exc:
        return [f"Ошибка чтения реестра автоматизаций: {exc}"]
    scripts = [job.get("source_script", "") for job in jobs]
    scripts.extend(job["runner"] for job in jobs if job.get("runner"))
    if not jobs:
        # Старый формат реестра позволял перечислять пути без id.
        scripts = [value.strip().strip('"').strip("'") for value in re.findall(
            r"^\s*source_script:\s*(.+?)\s*$", path.read_text(encoding="utf-8"), re.M)]
    issues = []
    for value in scripts:
        if not re.search(r"\.(ps1|vbs|py)\b", value, re.I):
            continue
        script = value.split()[0]
        absolute = bool(re.match(r"^[A-Za-z]:[\\/]", script)) or script.startswith("\\\\")
        if absolute:
            if not _script_path_allowed(script):
                issues.append(f"{script}: вне разрешённых каталогов (PowerShell ограничен)")
        elif not _script_path_allowed((HUB / script).resolve()):
            issues.append(f"{script}: вне разрешённых каталогов")
        elif not (HUB / script).is_file():
            issues.append(f"{script}: файл автозадачи не найден в хабе")
    return issues


def card_format_problems():
    """BOM, CRLF и смешанные переводы строк в карточках и индексах (I-0013)."""
    groups: dict[str, list[str]] = {"BOM": [], "только CRLF": [], "смешанные переводы": [],
                                    "не читаются как UTF-8": [], "нет frontmatter": []}
    for base in (TASKS_DIR, PLANS_DIR):
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.md")):
            if path.name == "README.md" or path.name.startswith("_"):
                continue
            rel = path.relative_to(HUB).as_posix()
            data = path.read_bytes()
            if data.startswith(b"\xef\xbb\xbf"):
                groups["BOM"].append(rel)
            crlf = data.count(b"\r\n")
            lf = data.count(b"\n") - crlf
            if crlf and lf:
                groups["смешанные переводы"].append(rel)
            elif crlf:
                groups["только CRLF"].append(rel)
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                groups["не читаются как UTF-8"].append(rel)
                continue
            meta, _ = parse_task(text)
            if not meta.get("id") and path.name != "INDEX.md":
                groups["нет frontmatter"].append(rel)
    issues = []
    for label, files in groups.items():
        if files:
            sample = ", ".join(files[:3]) + (" …" if len(files) > 3 else "")
            issues.append(f"{label}: {len(files)} файл(ов) — {sample}")
    return issues


LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def deep_checks():
    """Детерминированная самопроверка хаба для doctor --deep (I-0017)."""
    issues = []
    # 1. Повторяющиеся номера карточек.
    for base, prefix in ((TASKS_DIR, "T"), (PLANS_DIR, "P")):
        seen = {}
        for path in base.glob(f"{prefix}-*.md"):
            meta, _ = read_task(path)
            item_id = meta.get("id")
            if not item_id:
                issues.append(f"{path.relative_to(HUB)}: нет id во frontmatter")
            elif item_id in seen:
                issues.append(f"{item_id}: номер повторяется ({seen[item_id]}, {path.name})")
            else:
                seen[item_id] = path.name
    task_ids = {read_task(path)[0].get("id") for path in TASKS_DIR.glob("T-*.md")}
    for path in PLANS_DIR.glob("P-*.md"):
        meta, _ = read_task(path)
        for task_id in re.split(r"[,\s]+", meta.get("tasks", "")):
            if task_id and task_id not in task_ids:
                issues.append(f"{meta.get('id', path.name)}: отсутствует карточка {task_id}")
    # 2. Рабочие папки проектов из паспортов.
    projects = HUB / "projects"
    if projects.is_dir():
        for passport in projects.glob("*/PROJECT.md"):
            if passport.parent.name.startswith("_"):
                continue
            text = passport.read_text(encoding="utf-8-sig")
            match = re.search(r"(?im)^- Рабоч(?:ая папка|ий каталог):[ \t]*`([^`\n]+)`", text)
            if not match:
                issues.append(f"{passport.relative_to(HUB)}: не указана рабочая папка")
                continue
            target = Path(match.group(1))
            if not target.is_dir():
                issues.append(f"{passport.relative_to(HUB)}: рабочая папка не найдена — {target}")
            elif target.resolve() == HUB.resolve() and passport.parent.name != "ai-hub":
                issues.append(f"{passport.relative_to(HUB)}: рабочая папка совпадает с корнем хаба")
    # 3. Относительные Markdown-ссылки.
    for base in (HUB / "docs", HUB / "knowledge", HUB / "agents"):
        if not base.is_dir():
            continue
        for path in base.rglob("*.md"):
            issues.extend(_broken_links(path))
    for path in (HUB / "README.md", HUB / "AGENTS.md"):
        if path.is_file():
            issues.extend(_broken_links(path))
    # 4. Синтаксис модулей tools/.
    for path in sorted((HUB / "tools").rglob("*.py")):
        try:
            compile(path.read_text(encoding="utf-8-sig"), str(path), "exec")
        except SyntaxError as error:
            issues.append(f"{path.relative_to(HUB)}: синтаксис — {error}")
    # 5. Журнал: размер.
    if JOURNAL_FILE.exists() and JOURNAL_FILE.stat().st_size > 50 * 1024 * 1024:
        issues.append(f"storage/journal.jsonl: {JOURNAL_FILE.stat().st_size // 1024 // 1024} МБ — нужна ротация")
    # 6. Здоровье сборщиков панели.
    health_file = HUB / "storage" / "panel-health.json"
    if health_file.is_file():
        try:
            health = json.loads(health_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            issues.append("storage/panel-health.json: не читается")
        else:
            for error in health.get("errors") or []:
                issues.append(f"сборщик {error.get('source')}: {error.get('error')}")
    # 7. Документация: примеры команд CLI и версии из фактов (I-0041).
    issues.extend(hubdocs.documentation_problems(HUB))
    return issues


def _broken_links(path):
    issues = []
    text = path.read_text(encoding="utf-8-sig")
    for match in LINK_RE.finditer(text):
        target = match.group(1).strip()
        if (not target or target.startswith(("http://", "https://", "mailto:", "#", "/"))
                or target.startswith("<")):
            continue
        target = target.split("#", 1)[0]
        if not target or target.startswith(("tel:", "file:")):
            continue
        target = target.replace("%20", " ")
        resolved = (path.parent / target).resolve()
        if not resolved.exists():
            issues.append(f"{path.relative_to(HUB)}: битая ссылка {match.group(1)}")
    return issues


def proxy_diagnostic(port: int = 10809) -> tuple[bool, str]:
    """Глобальные прокси-переменные против живого порта Happ (T-9000).

    Happ нужен только Codex: его шим сам выдаёт прокси процессу codex.exe.
    Если HTTP(S)_PROXY заданы глобально, их наследуют DSH, шлюз и скрипты хаба
    и при выключенном Happ уходят в мёртвый порт — так DSH падал с
    «DeepSeek Messages transport failed». Проверка только читает окружение.
    """
    proxies = {}
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "ALL_PROXY", "all_proxy"):
        value = (os.environ.get(name) or "").strip()
        if value:
            proxies[name] = value
    if not proxies:
        return True, "прокси: глобальных HTTP(S)_PROXY нет — Happ нужен только Codex"
    listening = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            listening = True
    except OSError:
        listening = False
    names = ", ".join(sorted(proxies))
    if listening:
        return True, f"прокси: глобально заданы {names} (Happ слушает {port}) — DSH и скрипты идут через VPN"
    return False, (f"прокси: глобально заданы {names}, но Happ 127.0.0.1:{port} не слушает — "
                   "DSH и скрипты уйдут в мёртвый прокси; уберите глобальные переменные (Happ нужен только Codex)")


def dsh_profile_checks():
    """Сверка живого профиля DSH с эталоном harness/desktop (T-9000).

    Возвращает (проверено, замечания, информационные строки). Недостающие
    зависимости и бандлы эталона — замечания; расхождения файлов подключённых
    локальных плагинов — только информация (известный локальный diff не должен
    ломать doctor). Проверка молчит, если эталона или живого package.json нет.
    """
    reference = HUB / "harness" / "desktop" / "package.json"
    dsh_home = Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
    live = dsh_home / "profiles" / "desktop" / "package.json"
    if not reference.is_file() or not live.is_file():
        return False, [], []
    try:
        result = harness_profile.compare_profile(
            live, reference, HUB / "plugins", dsh_home)
    except harness_profile.ProfileError as error:
        return True, [f"профиль DSH: {error}"], []
    problems = []
    for name, value in result["missing_dependencies"].items():
        problems.append(f"профиль DSH: нет зависимости {name} ({value})")
    for name in result["missing_bundles"]:
        problems.append(f"профиль DSH: нет бандла {name}")
    infos = []
    for plugin in result["plugins"]:
        if plugin["state"] in ("diff", "missing"):
            sample = ", ".join(plugin["differences"][:3])
            more = " …" if len(plugin["differences"]) > 3 else ""
            scope = "" if plugin["in_reference"] else " (вне эталона)"
            infos.append(
                f"профиль DSH: плагин {plugin['name']}{scope} — {plugin['state']}"
                + (f": {sample}{more}" if sample else ""))
    return True, problems, infos


def cmd_doctor(a):
    print(f"AI Hub doctor — {HUB}\n")
    problems = 0
    for d in REQUIRED_DIRS:
        p = HUB / d
        if not p.exists():
            p.mkdir(parents=True)
            print(f"[fix] создан каталог {d}/")
    ok = lambda cond, msg: print(("  OK  " if cond else "  !!  ") + msg) or (0 if cond else 1)
    info = lambda msg: print("  --  " + msg)

    v = sys.version_info
    problems += ok((v.major, v.minor) >= (3, 10), f"Python {v.major}.{v.minor}.{v.micro} (нужен 3.10+)")
    problems += ok(
        (HUB / ".git").exists(),
        "Git-репозиторий инициализирован" if (HUB / ".git").exists()
        else "Git-репозиторий не инициализирован — выполните git init (история Git в архивы не входит, D-009)",
    )
    problems += ok(
        (HUB / ".env").exists(),
        ".env существует" if (HUB / ".env").exists()
        else ".env отсутствует — скопируйте .env.example",
    )
    problems += ok((HUB / "AGENTS.md").exists(), "AGENTS.md (стандарт инструкций агентов)")
    problems += ok((HUB / "CLAUDE.md").exists(), "CLAUDE.md (адаптер для Claude-подобных агентов)")
    for f in ["config/models.yaml", "config/routing.yaml", "security/DATA_CLASSIFICATION.md"]:
        problems += ok((HUB / f).exists(), f"config-файл {f}")
    # docs/TEMPLATE.md — манифест шаблона исходного контура; в развёрнутом из шаблона
    # контуре его нет намеренно (D-014, для этого в корне лежит EXPORT-README.md).
    if (HUB / "docs" / "TEMPLATE.md").exists():
        problems += ok(True, "config-файл docs/TEMPLATE.md")
    elif _template_contour():
        info("docs/TEMPLATE.md отсутствует — это развёрнутый контур (D-014), манифест есть в исходном")
    else:
        problems += ok(False, "config-файл docs/TEMPLATE.md")
    route_issues = route_registry_problems()
    for issue in route_issues:
        problems += ok(False, f"маршруты: {issue}")
    if not route_issues:
        problems += ok(True, "маршруты: routes.yaml согласован с типами задач")
    core_only = getattr(a, "core", False)
    if core_only:
        problems += ok(shutil.which("git") is not None, "Git CLI (PATH)")
        for f in ("integrations/web-panel/server.py", "integrations/web-panel/public/app.js"):
            problems += ok((HUB / f).is_file(), f"Core: {f}")
    client_issues = client_instruction_problems()
    for issue in client_issues:
        if core_only and not issue.startswith("tools/client_instructions.py не импортируется:"):
            info(f"необязательная привязка клиента: {issue}; проверяйте выбранный клиент отдельно")
        else:
            problems += ok(False, f"инструкции клиентов: {issue}")
    if not client_issues:
        problems += ok(True, "инструкции клиентов: блок AI-Hub совпадает у всех установленных клиентов")
    format_issues = card_format_problems()
    for issue in format_issues:
        problems += ok(False, f"формат карточек: {issue}")
    if not format_issues:
        problems += ok(True, "формат карточек: UTF-8 без BOM, переводы строк LF")
    auto_issues = automation_path_problems()
    for issue in auto_issues:
        problems += ok(False, f"автоматизации: {issue}")
    if not auto_issues:
        problems += ok(True, "автоматизации: скрипты в разрешённых каталогах")
    proxy_ok, proxy_msg = proxy_diagnostic()
    problems += ok(proxy_ok, proxy_msg)
    if core_only:
        info("Core: профиль Harness не нужен, его готовность не проверяется")
    else:
        profile_checked, profile_problems, profile_infos = dsh_profile_checks()
        for issue in profile_problems:
            problems += ok(False, issue)
        if profile_checked and not profile_problems:
            problems += ok(True, "профиль DSH: зависимости и бандлы совпадают с эталоном harness/desktop")
        for line in profile_infos:
            info(line)
    if getattr(a, "deep", False):
        deep_issues = deep_checks()
        for issue in deep_issues:
            problems += ok(False, f"deep: {issue}")
        if not deep_issues:
            problems += ok(True, "deep: карточки, проекты, ссылки, модули, документы и журнал согласованы")
    print()
    for cli in ["git", "python", "node", "claude", "codex", "opencode"]:
        if cli == "codex":
            # Подписка: CLI приходит с приложением ChatGPT и находится не только через PATH.
            found = codexbin.find_codex() is not None
        else:
            found = shutil.which(cli) is not None
        mark = "есть" if found else "нет"
        note = "" if cli in ("git", "python") or (cli == "node" and not core_only) else " (опционально)"
        print(f"  CLI {cli:<10}: {mark}{note}")
    print()
    if problems:
        print(f"Итог: {problems} замечание(й) — см. пометки '!!' выше.")
        if getattr(a, "deep", False) or core_only:
            log_action("doctor")
            sys.exit(1)
    else:
        print("Итог: всё в порядке.")
    log_action("doctor")


def cmd_now(a):
    """Очередь внимания: что требует человека (см. tools/attention.py)."""
    import attention
    items = attention.collect(stale_hours=a.stale_hours, include_all=a.all, dashboard=getattr(a, "dashboard", False))
    if a.limit > 0:
        if getattr(a, "dashboard", False):
            alerts = [row for row in items if row["kind"] == "money"]
            counts = {}
            selected = []
            for row in items:
                project = row.get("project", "")
                if row["kind"] != "money" and counts.get(project, 0) < a.limit:
                    selected.append(row)
                    counts[project] = counts.get(project, 0) + 1
            items = selected + alerts
        else:
            items = items[:a.limit]
    if a.json:
        payload = {"count": len(items), "items": items}
        if getattr(a, "dashboard", False):
            payload["receipts"] = attention.panel_receipts()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(attention.render(items))


def cmd_available(a):
    """Доступность провайдеров и маршрутов (tools/available.py, T-9000)."""
    import available
    result = available.snapshot(level=a.level)
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(available.render(result))


def main():
    _utf8()
    ap = argparse.ArgumentParser(prog="hub", description="AI Hub CLI (stdlib-only)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("task", help="управление задачами")
    ts = t.add_subparsers(dest="task_cmd", required=True)

    n = ts.add_parser("new", help="создать задачу")
    n.add_argument("title")
    n.add_argument("--project", default="general")
    n.add_argument("--goal", default="")
    n.add_argument("--rationale", default="", help="проверенные факты и основание выбора решения")
    n.add_argument("--require", action="append", help="требование (можно повторять)")
    n.add_argument("--criteria", action="append", help="критерий готовности (можно повторять)")
    n.add_argument("--priority", choices=["low", "normal", "high", "critical"], default="normal")
    n.add_argument("--level", choices=["L0", "L1", "L2", "L3", "L4"], default=None)
    n.add_argument("--tools", default="")
    n.add_argument("--models", default="")
    n.add_argument("--type", dest="task_type", choices=TASK_TYPES, default=None,
                   help="тип задачи из config/routes.yaml (хранится в карточке явно)")
    n.add_argument("--weight", choices=TASK_WEIGHTS, default=None,
                   help="вес для окна Codex: light — уходит с подписки раньше (P-0026)")
    n.add_argument("--acceptance", choices=task_acceptance.MODES,
                   help="режим приёмки; может усилить минимум для типа и веса")
    n.set_defaults(func=cmd_task_new)

    sw = ts.add_parser("set-weight", help="сменить вес задачи (порог окна Codex)")
    sw.add_argument("task_id")
    sw.add_argument("weight", choices=TASK_WEIGHTS)
    sw.set_defaults(func=cmd_task_set_weight)

    stype = ts.add_parser("set-type", help="сменить тип задачи в карточке")
    stype.add_argument("task_id")
    stype.add_argument("task_type", choices=TASK_TYPES)
    stype.set_defaults(func=cmd_task_set_type)

    launch = ts.add_parser("launch", help="запустить отдельную сессию Codex для задачи L0–L1")
    launch.add_argument("task_id")
    launch.add_argument("--effort", choices=("low", "medium", "high"))
    launch.add_argument("--effort-reason", default="")
    launch.add_argument("--no-daemon", action="store_true", help="работать без фонового сервера Codex")
    launch.set_defaults(func=cmd_task_launch)

    assign = ts.add_parser("assign", help="назначить исполнителя для передачи и отображения в habblaud")
    assign.add_argument("task_id")
    assign.add_argument("assignee", choices=(*ASSIGNEES, "unassigned"))
    assign.add_argument("--handoff", help="что готово, что проверено, следующий шаг")
    assign.set_defaults(func=cmd_task_assign)

    approval = ts.add_parser("approve", help="зафиксировать согласие владельца на текущее ТЗ")
    approval.add_argument("task_id")
    approval.add_argument("--note", required=True, help="основание согласования")
    approval.set_defaults(func=cmd_task_approve)

    l = ts.add_parser("list", help="список задач")
    l.add_argument("--status", choices=STATUSES, default=None)
    l.add_argument("--project", default=None)
    l.add_argument("--limit", type=int, default=0)
    l.add_argument("--json", action="store_true")
    l.set_defaults(func=cmd_task_list)

    s = ts.add_parser("show", help="показать задачу")
    s.add_argument("task_id")
    view = s.add_mutually_exclusive_group()
    view.add_argument("--with-ref", action="store_true", help="показать карточку и ссылку из одной версии")
    view.add_argument("--ref-only", action="store_true", help="показать только ссылку для команд записи")
    s.set_defaults(func=cmd_task_show)

    context = ts.add_parser("context", help="показать постановку, маршрут и последний шаг без полной истории")
    context.add_argument("task_id")
    context.set_defaults(func=cmd_task_context)

    st = ts.add_parser("status", help="сменить статус")
    st.add_argument("task_id")
    st.add_argument("status", choices=STATUSES)
    st.add_argument("--note", default="")
    st.add_argument("--force", action="store_true", help="обойти таблицу переходов (с записью в историю)")
    st.add_argument("--expect-status", choices=STATUSES,
                    help="записать переход только при сохранении ожидаемого предыдущего статуса")
    st.add_argument("--worker-attempt", help=argparse.SUPPRESS)
    st.set_defaults(func=cmd_task_status)

    start = ts.add_parser("start", help="взять задачу в работу (в том числе после паузы)")
    start.add_argument("task_id")
    start.add_argument("--note", default="",
                       help="что продолжаем и по чьему решению (обязательно после паузы)")
    start.set_defaults(func=cmd_task_start)

    wait_event = ts.add_parser("wait", help="ожидание события в текущей задаче RUNNING")
    wait_event.add_argument("task_id")
    wait_event.add_argument("--reason", required=True)
    wait_event.add_argument("--due", help="местное время ГГГГ-ММ-ДД ЧЧ:ММ")
    wait_event.set_defaults(func=cmd_task_wait)

    nt = ts.add_parser("note", help="добавить заметку в историю")
    nt.add_argument("task_id")
    nt.add_argument("text")
    nt.set_defaults(func=cmd_task_note)

    cp = ts.add_parser("checkpoint", help="сохранить итог этапа для продолжения через task context")
    cp.add_argument("task_id")
    cp.add_argument("--done", required=True, help="что уже сделано и где результат")
    cp.add_argument("--checked", required=True, help="что проверено и какие есть ограничения")
    cp.add_argument("--next", dest="following", required=True, help="с чего продолжать")
    cp.add_argument("--evidence", action="append", default=[], help="curated relative artifact path; repeat up to five")
    cp.add_argument("--part-id", default="")
    cp.add_argument("--part", default="")
    cp.set_defaults(func=cmd_task_checkpoint)

    v = ts.add_parser("verify", help="записать протокол приёмки текущей постановки")
    v.add_argument("task_id")
    v.add_argument("--checked", required=True, help="как проверены критерии и что получилось")
    v.add_argument("--artifact", required=True, action="append", help="файл проверки в каталоге артефактов задачи")
    v.add_argument("--result-file", action="append",
                   help="файл результата относительно проекта; повторите для изменённых файлов")
    v.add_argument("--executor", help="кто выполнил работу")
    v.add_argument("--reviewer", help="кто провёл независимую проверку")
    v.add_argument("--review-artifact", help="отдельный отчёт ревью в каталоге артефактов задачи")
    v.add_argument("--baseline-artifact", help="structured full offline baseline JSON in task artifacts")
    v.set_defaults(func=cmd_task_verify)
    bc = ts.add_parser("baseline-context", help="read-only approved source/test fingerprint for full baseline")
    bc.add_argument("task_id")
    bc.add_argument("--result-file", required=True, action="append")
    bc.set_defaults(func=cmd_task_baseline_context)

    c = ts.add_parser("complete", help="завершить задачу")
    c.add_argument("task_id")
    c.add_argument("--result", default="")
    c.add_argument("--criteria-checked", action="store_true",
                   help="критерии готовности сверены — явная отметка в Историю")
    c.add_argument("--force", action="store_true",
                   help="закрыть с неотмеченным чек-листом, в обход переходов, но не в обход приёмки")
    c.add_argument("--no-commit", action="store_true",
                   help="не создавать автоматический коммит после закрытия")
    c.add_argument("--commit-paths", nargs="+", default=None, metavar="PATH",
                   help="ограничить автоматический коммит указанными путями")
    c.set_defaults(func=cmd_task_complete)

    f = ts.add_parser("fail", help="пометить как FAILED")
    f.add_argument("task_id")
    f.add_argument("--reason", default="")
    f.add_argument("--no-commit", action="store_true",
                   help="не создавать автоматический коммит")
    f.set_defaults(func=cmd_task_fail)

    x = ts.add_parser("cancel", help="отменить задачу")
    x.add_argument("task_id")
    x.add_argument("--reason", default="")
    x.set_defaults(func=cmd_task_cancel)

    for command in (launch, assign, approval, stype, sw, st, start, wait_event, nt, cp, v, bc, c, f, x):
        command.add_argument("--ref", dest="reference", required=True,
                             help="ссылка на карточку и её постановку из task show --ref-only")

    pl = sub.add_parser("plan", help="планы: мысль или крупный результат (P-XXXX)")
    psub = pl.add_subparsers(dest="plan_cmd", required=True)
    pa = psub.add_parser("add", help="создать план (DRAFT — мысль на проверку)")
    pa.add_argument("title", nargs="?", default="")
    pa.add_argument("--goal", default="")
    pa.add_argument("--why", default="", help="зачем это нужно")
    pa.add_argument("--project", default="general")
    pa.add_argument("--level", choices=["L0", "L1", "L2", "L3", "L4"], default=None)
    pa.add_argument("--step", action="append", help="шаг плана (можно повторять)")
    pa.add_argument("--constraints", default="")
    pa.set_defaults(func=cmd_plan_add)
    plst = psub.add_parser("list", help="список планов")
    plst.add_argument("--status", choices=PLAN_STATUSES, default=None)
    plst.add_argument("--project", default=None)
    plst.add_argument("--waiting", action="store_true", help="только ACTIVE с явным ожиданием")
    plst.set_defaults(func=cmd_plan_list)
    psh = psub.add_parser("show", help="показать карточку плана")
    psh.add_argument("plan_id")
    psh.set_defaults(func=cmd_plan_show)
    pst = psub.add_parser("status", help="сменить статус плана")
    pst.add_argument("plan_id")
    pst.add_argument("status", choices=PLAN_STATUSES)
    pst.add_argument("--note", default="")
    pst.set_defaults(func=cmd_plan_status)
    pw = psub.add_parser("wait", help="ACTIVE: ожидание конкретного события")
    pw.add_argument("plan_id")
    pw.add_argument("--reason", required=True)
    pw.add_argument("--due", default="", help="местное время ГГГГ-ММ-ДД ЧЧ:ММ")
    pw.set_defaults(func=cmd_plan_wait)
    pr = psub.add_parser("resume", help="снять ожидание события ACTIVE")
    pr.add_argument("plan_id")
    pr.add_argument("--note", required=True)
    pr.set_defaults(func=cmd_plan_resume)
    plk = psub.add_parser("link", help="добавить задачу в план")
    plk.add_argument("plan_id")
    plk.add_argument("task")
    plk.set_defaults(func=cmd_plan_link)
    pul = psub.add_parser("unlink", help="снять задачу с плана")
    pul.add_argument("plan_id")
    pul.add_argument("task")
    pul.set_defaults(func=cmd_plan_unlink)
    pix = psub.add_parser("index", help="пересобрать plans/INDEX.md")
    pix.set_defaults(func=cmd_plan_index)

    p = sub.add_parser("project", help="проекты")
    ps = p.add_subparsers(dest="project_cmd", required=True)
    pn = ps.add_parser("new", help="создать проект из шаблона")
    pn.add_argument("name")
    pn.set_defaults(func=cmd_project_new)

    su = sub.add_parser("setup", help="мастер первой настройки: знакомство и проекты")
    su.add_argument("--answers", default=None, help="файл JSON с ответами")
    su.add_argument("--yes", action="store_true", help="принять значения по умолчанию")
    su.add_argument("--check", action="store_true", help="только проверить настройку")
    su.add_argument("--json", action="store_true", help="машинный вывод")
    su.add_argument("--scan", action="append", default=[], help="каталог с проектами")
    su.add_argument("--name", default="", help="имя пользователя")
    su.add_argument("--role", default="", help="чем занимается пользователь")
    su.add_argument("--brand", default="", help="название рабочего пространства")
    su.add_argument("--language", default="", choices=["", "ru", "en"])
    su.add_argument("--detail", default="", choices=["", "short", "full"])
    su.add_argument("--backup-root", default="", help="каталог резервных копий")
    su.add_argument("--level", default="L1", choices=["L0", "L1", "L2", "L3", "L4"])
    su.add_argument("--no-projects", action="store_true", help="не искать проекты")
    su.add_argument("--quiet", action="store_true", help="только итог")
    su.set_defaults(func=cmd_setup)

    j = sub.add_parser("journal", help="журнал аудита")
    js = j.add_subparsers(dest="journal_cmd", required=True)
    jl = js.add_parser("list", help="последние записи")
    jl.add_argument("--tail", type=int, default=20)
    jl.add_argument("--task", default=None)
    jl.set_defaults(func=cmd_journal)

    sr = sub.add_parser("search", help="поиск по задачам, планам, знаниям и docs")
    sr.add_argument("text")
    sr.add_argument("--limit", type=int, default=20)
    sr.set_defaults(func=cmd_search)

    nw = sub.add_parser("now", help="что требует человека прямо сейчас")
    nw.add_argument("--json", action="store_true", help="машинный вывод для панели")
    nw.add_argument("--limit", type=int, default=20)
    nw.add_argument("--stale-hours", type=float, default=24.0)
    nw.add_argument("--dashboard", action="store_true", help="активные задачи и детали L0/L1 для локальной панели")
    nw.add_argument("--all", action="store_true", help="включая очередь QUEUED")
    nw.set_defaults(func=cmd_now)

    av = sub.add_parser("available", help="что из провайдеров и маршрутов доступно сейчас")
    av.add_argument("--json", action="store_true", help="машинный вывод")
    av.add_argument("--level", default="L1", help="уровень данных для проверки маршрутов")
    av.set_defaults(func=cmd_available)

    d = sub.add_parser("doctor", help="проверка окружения")
    doctor_modes = d.add_mutually_exclusive_group()
    doctor_modes.add_argument("--deep", action="store_true",
                              help="самопроверка хаба: карточки, проекты, ссылки, модули, журнал")
    doctor_modes.add_argument("--core", action="store_true",
                              help="строгая проверка локального Core без обязательного клиентского профиля")
    d.set_defaults(func=cmd_doctor)

    tp = sub.add_parser("template", help="шаблон репозитория (D-014)")
    tps = tp.add_subparsers(dest="template_cmd", required=True)
    tlist = tps.add_parser("list", help="категории манифеста docs/TEMPLATE.md")
    tlist.set_defaults(func=cmd_template_list)
    tex = tps.add_parser("export", help="собрать чистый шаблон с лик-проверкой")
    tex.add_argument("--out", default=None,
                     help="каталог результата (по умолчанию backups/ai-hub-template-<штамп>)")
    tex.add_argument("--zip", action="store_true", help="дополнительно создать zip рядом")
    tex.add_argument("--force", action="store_true", help="перезаписать существующий каталог")
    tex.set_defaults(func=cmd_template_export)

    args = ap.parse_args()
    write_cmds = {
        "task": {"new", "approve", "assign", "status", "note", "complete", "fail",
                 "cancel", "set-type", "set-weight", "start", "wait", "checkpoint", "launch", "verify"},
        "plan": {"add", "status", "link", "index", "unlink", "wait", "resume"},
    }
    command = {"task": "task_cmd", "plan": "plan_cmd"}.get(args.cmd)
    mutating = bool(command and getattr(args, command, None) in write_cmds.get(args.cmd, set()))
    if mutating and os.environ.get("AI_HUB_DELEGATED") == "1":
        sys.exit("Дочерний запуск не управляет карточками: статус, согласование и закрытие "
                 "делает координатор после приёмки.")
    if mutating and args.func != cmd_task_launch:  # launch сам блокирует только запись, не сессию
        with task_write_lock():
            args.func(args)
    else:
        args.func(args)


if __name__ == "__main__":
    main()
