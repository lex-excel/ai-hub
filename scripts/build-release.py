#!/usr/bin/env python3
"""Личный архив AI-Hub. Не распространять и не отправлять в облако.

Правила (корневой AGENTS.md, ИНСТАНС-блоки архивов; docs/PRODUCT.md;
docs/BACKUP.md; docs/DECISIONS.md D-009, D-014, D-015, D-018, D-034, D-035):
  * продукт AI-Hub — это хаб целиком (внутри него рабочая панель Harness
    и ИИ-офис Habblaud) плюс настройки DeepSeek Harness (профиль desktop);
  * ChatGPT/Codex, Hermes и прочие сторонние клиенты в продукт не входят;
  * БЕЗ секретов и runtime: .env, storage/, backups/, .git, node_modules,
    auth.json, .credentials.yaml, state.db — они остаются в каталоге копий
    и локальном архиве секретов;
  * шаблон        — `python tools/hub.py template export --zip` (D-014);
  * сборка идёт в .tmp внутри хаба; ZIP проверяются лик-сканом,
    копируются в каталог назначения, SHA-256 сверяются, пишется
    SHA256SUMS-<выпуск>.txt; хранятся 10 последних выпусков.

Запускается задачей Планировщика `AI-Hub release` при входе (+2 мин) и ежедневно
в 09:00, а также вручную. Если содержимое не менялось — SKIP (как у бэкапа).

Примеры:
  python scripts/build-release.py                 # собрать, если были изменения
  python scripts/build-release.py --force         # пересобрать всегда
  python scripts/build-release.py --dry-run       # только посчитать состав
  python scripts/build-release.py --quiet         # журнал без вывода (задача)
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

if sys.stdout is not None:          # pythonw.exe (скрытая задача) потоков не даёт
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HUB = Path(__file__).resolve().parent.parent
HOME = Path.home()
DSH_PROFILE = HOME / ".dsh" / "profiles" / "desktop"
BACKUP_CONFIG = HUB / "config" / "backup.json"
KEEP_RELEASES = 10

STATE_FILE = HUB / "storage" / "release-state.json"
LOG_FILE = HUB / "storage" / "release.log"
LOCK_FILE = HUB / "storage" / "release.lock"
LOCK_STALE_SECONDS = 3 * 3600

HUB_EXCLUDE_DIRS = {"tmp", ".git", "storage", "backups", "artifacts", ".obsidian", ".zcode",
                    ".tmp", "__pycache__", "node_modules", ".venv", ".cursor",
                    ".next", ".turbo", "coverage"}
HUB_EXCLUDE_FILES = {".env", ".env.local", "auth.json", ".credentials.yaml",
                     ".token_salt", "state.db", "state.db-wal", "state.db-shm"}
HUB_EXCLUDE_GLOBS = (".env.*", "*.pyc", "*.bundle", "*.log", "*.db", "*.sqlite", "*.sqlite-*",
                     "*.zip", "*.lock", "*.db-wal", "*.db-shm", "*.db-journal")

DSH_EXCLUDE_DIRS = {"node_modules", ".git", "cache", "sessions", "storages",
                    "attachments", "node_repl", ".tmp"}
DSH_EXCLUDE_GLOBS = (".env*", "auth.json", "*.log", "*.lock", "*.db", "*.sqlite", "*.pyc", ".credentials.yaml")

README_RESTORE = """# AI-Hub - личный архив экземпляра, не распространять

AI-Hub - один продукт из четырёх частей (docs/PRODUCT.md):
  1. хаб: правила, задачи, планы, знания, проекты, конфиги, навыки, tools/, tests/;
  2. настройки DeepSeek Harness: профиль desktop;
  3. рабочая панель Harness: plugins/balances-panel, plugins/rightbar-autoshow,
     plugins/context-coach, plugins/continue-chat и задания Планировщика
     scripts/panel-*.vbs;
  4. ИИ-офис Habblaud: integrations/habblaud с собранным app/dist.

Распаковать в любую папку, например <путь>\\AI-Hub-full. Внутри:

  AI-Hub/       - весь хаб; внутри него панель (plugins/) и офис (integrations/habblaud)
  dsh/desktop/  - настройки DeepSeek Harness: cordis.yml, cordis.patch.yml,
                  package.json, lock-файлы (без node_modules, кэшей и логов)
  README-RESTORE.md, MANIFEST.json - этот файл и состав выпуска

ChatGPT/Codex, Hermes и прочие сторонние клиенты в продукт не входят
(D-034, D-035; решение владельца 06.12.2026).

## Чего здесь НЕТ и где взять

Секреты (L4) и runtime (L3) в облако не попадают по правилам хаба:
  .env хаба -> <путь>\\AI-Hub\\.env
  storage/  -> <путь>\\AI-Hub\\storage\\ (соль токенизации, журналы, данные офиса и панели)

Их источник - локальные архивы: <каталог копий>\\AI-Hub\\<снимок>\\worktree\\.env
и <каталог копий>\\AI-Hub-secrets\\secrets-<выпуск>.zip (доверенный канал, не облако).

Пользовательские файлы инструкций клиентов (%USERPROFILE%\\.dsh\\AGENTS.md,
%USERPROFILE%\\.codex\\AGENTS.md, %USERPROFILE%\\.claude\\CLAUDE.md,
%USERPROFILE%\\.zcode\\AGENTS.md, %USERPROFILE%\\.config\\opencode\\AGENTS.md,
%USERPROFILE%\\.cursor\\rules\\ai-hub.mdc) в архив не входят: они живут в профиле
пользователя и пересоздаются шагом 6. Без них агент не подхватит стандарт хаба
автоматически.

## Порядок на новом ПК

1. Положить AI-Hub/ в любой каталог на диске и .env из локального архива.
2. python tools\\hub.py doctor
3. Настройки DSH: содержимое dsh/desktop -> %USERPROFILE%\\.dsh\\profiles\\desktop ,
   затем `pnpm install` в папке профиля. В package.json плагины @local/* подключены
   ссылками на <путь к хабу>\\plugins\\... - при другом пути поправить ссылки
   и повторить `pnpm install` (для панели).
4. Рабочая панель: scripts\\panel-schedule.ps1 (задания AI-Hub tasks и AI-Hub balances)
   или `start-home-assistant.ps1` для ручного запуска.
5. ИИ-офис: integrations\\habblaud\\start.ps1 (dist уже собран; данные офиса - в
   storage\\, их нет в архиве).
6. ИИ-клиенты: python tools\\client_instructions.py --apply - записывает единое
   правило AI-Hub в пользовательские файлы клиентов по реестру config/clients.json
   (DSH, Codex, Claude Code, ZCode, OpenCode, Cursor). Проверка - `--check`,
   состояние печатает python tools\\hub.py doctor.
7. Проверка: python tools\\hub.py doctor, python -m unittest discover -s tests,
   python -m unittest discover -s tests -p "test*panel*.py".
"""


# --------------------------------------------------------------------------
# мелкие утилиты
# --------------------------------------------------------------------------
def now_local():
    return datetime.now().astimezone()


def emit(text="", quiet=False):
    if not quiet:
        print(text)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def human_bytes(value):
    size = float(value)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return ("%d %s" % (size, unit)) if unit == "Б" else ("%.1f %s" % (size, unit))
        size /= 1024
    return "%d Б" % value


def match_any(name, globs):
    return any(Path(name).match(g) for g in globs)


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def log_line(text):
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write("%s  %s\n" % (now_local().strftime("%Y-%m-%d %H:%M:%S"), text))
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------
# состав архива
# --------------------------------------------------------------------------
def walk_entries(root, prefix, exclude_dirs, exclude_globs, exclude_names=()):
    """(путь, имя_в_архиве) по дереву root."""
    if not root.exists() or root.resolve() != root:
        return
    for base, dirs, files in os.walk(root):
        rp = Path(base)
        dirs[:] = sorted(d for d in dirs if d not in exclude_dirs and (rp / d).resolve() == rp / d)
        for name in sorted(files):
            fp = rp / name
            if fp.is_symlink():
                continue
            rel = str(fp.relative_to(root)).replace("\\", "/")
            if name in exclude_names:
                continue
            if match_any(rel, exclude_globs) or match_any(name, exclude_globs):
                continue
            yield fp, "%s/%s" % (prefix, rel)


def hub_entries():
    for base, dirs, files in os.walk(HUB):
        rp = Path(base)
        rel = rp.relative_to(HUB)
        dirs[:] = sorted(d for d in dirs if d not in HUB_EXCLUDE_DIRS and (rp / d).resolve() == rp / d)
        for name in sorted(files):
            fp = rp / name
            if fp.is_symlink():
                continue
            if name in HUB_EXCLUDE_FILES or (name != ".env.example" and
                                             match_any(name, HUB_EXCLUDE_GLOBS)):
                continue
            arc = str(Path("AI-Hub") / rel / name).replace("\\", "/")
            yield fp, arc


def dsh_entries():
    return walk_entries(DSH_PROFILE, "dsh/desktop", DSH_EXCLUDE_DIRS, DSH_EXCLUDE_GLOBS)


def collect():
    """Все записи архива + статистика по блокам.

    Продукт состоит из двух блоков: `hub` (внутри - панель и ИИ-офис) и
    `harness` (настройки DeepSeek Harness). Сторонние клиенты не входят.
    """
    blocks = {
        "hub": list(hub_entries()),
        "harness": list(dsh_entries()),
    }
    entries, stats = [], {}
    for key, items in blocks.items():
        entries.extend(items)
        stats[key] = {"files": len(items), "bytes": sum(p.stat().st_size for p, _ in items)}
    return entries, stats


# --------------------------------------------------------------------------
# секреты и лик-проверка
# --------------------------------------------------------------------------
def secret_values():
    vals = []
    path = HUB / ".env"
    if path.exists():
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            val = val.strip().strip('"').strip("'")
            if len(val) >= 16:
                vals.append((key.strip(), val))
    salt = HUB / "storage" / ".token_salt"
    if salt.exists():
        try:
            vals.append(("HUB_TOKEN_SALT", salt.read_text(errors="replace").strip()))
        except OSError:
            pass
    return vals


LOOPBACK = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?/?")


def ignorable_secret(label, value):
    """Ложные срабатывания: публичный адрес локального сервиса, не секрет."""
    return bool(LOOPBACK.match(value or ""))


BAD_PATH = re.compile(r"(^|/)(\.env$|\.env\.local$|auth\.json$|auth\.json\.lock$|"
                      r"\.credentials\.yaml$|state\.db$|\.token_salt$|storage/|"
                      r"backups/|\.git/|id_rsa|node_modules/)")


def scan_zip(zip_path, values):
    issues_path, issues_content = [], []
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        for name in names:
            if BAD_PATH.search(name) and not name.endswith(".env.example"):
                issues_path.append(name)
        for name in names:
            if name.endswith("/"):
                continue
            try:
                data = z.read(name).decode("utf-8", errors="ignore")
            except Exception:
                continue
            for key, val in values:
                if val and val in data and not ignorable_secret(key, val):
                    issues_content.append("%s <- %s" % (name, key))
    return len(names), issues_path, issues_content


# --------------------------------------------------------------------------
# сборка, отпечаток, хранение
# --------------------------------------------------------------------------
def build_zip(target, entries):
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for src, arc in entries:
            z.write(src, arc)
            count += 1
    return count


def fingerprint(entries):
    """Проверять байты, а не mtime: даты восстанавливаются из снимка."""
    h = hashlib.sha256()
    for src, arc in sorted(entries, key=lambda item: item[1]):
        h.update(json.dumps([arc, sha256(src)], ensure_ascii=False).encode("utf-8") + b"\n")
    return h.hexdigest()


def _secret_sources():
    return [(HUB / ".env", "hub-env-dotenv"),
            (HUB / "storage" / ".token_salt", "hub-storage.token_salt")]


def _secret_entries():
    entries = []
    for src, name in _secret_sources():
        # Даже не открываем источник, если он оказался ссылкой на внешний файл.
        if os.path.lexists(src):
            if not src.is_file() or src.resolve() != src:
                raise RuntimeError("Небезопасный путь к локальному файлу секретов")
            entries.append((src, name))
    return entries


def _secret_matches(path):
    """Только локальная проверка; значения и хеши источников не выводятся."""
    sources = _secret_entries()
    with zipfile.ZipFile(path) as archive:
        expected = {"README-SECRETS.txt", *(name for _, name in sources)}
        names = archive.namelist()
        if len(names) != len(expected) or set(names) != expected:
            return False
        if archive.testzip() is not None:
            return False
        for source, name in sources:
            h = hashlib.sha256()
            with archive.open(name) as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != sha256(source):
                return False
    return True


def _release_paths(dest, secrets_dest, release):
    return {
        "full": dest / f"AI-Hub-full-{release}.zip",
        "template": dest / f"ai-hub-template-{release}.zip",
        "sums": dest / f"SHA256SUMS-{release}.txt",
        "secret": secrets_dest / f"secrets-{release}.zip",
    }


def verified_release(state, dest, secrets_dest, fp, requested=None):
    if not isinstance(state, dict):
        return False
    release = state.get("release")
    if (state.get("verification_schema") != 1 or state.get("fingerprint") != fp
            or not isinstance(release, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-\d+)?", release)
            or (requested and requested != release)):
        return False
    paths = _release_paths(dest, secrets_dest, release)
    wants_template = (HUB / "docs" / "TEMPLATE.md").is_file()
    expected = ["full"] + (["template"] if wants_template else [])
    recorded = state.get("archive_sha256")
    private_sha = state.get("private_archive_sha256")
    if not isinstance(recorded, dict) or set(recorded) != set(expected):
        return False
    if bool(state.get("template")) != wants_template:
        return False
    if not isinstance(private_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", private_sha):
        return False
    try:
        trusted_paths = [paths[key] for key in [*expected, "sums", "secret"]]
        if any(not p.is_file() or p.resolve() != p for p in trusted_paths):
            return False
        if any(sha256(paths[key]) != recorded[key] for key in expected):
            return False
        expected_sums = [f"AI-Hub release {release}. Verify: Get-FileHash <file> -Algorithm SHA256",
                         *(f"{recorded[key]}  {paths[key].name}" for key in expected)]
        if paths["sums"].read_text(encoding="utf-8-sig").splitlines() != expected_sums:
            return False
        return sha256(paths["secret"]) == private_sha and _secret_matches(paths["secret"])
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
        return False


def next_release(dest, base_date, secrets_dest=None):
    secrets_dest = secrets_dest or dest
    release = base_date
    i = 2
    while any(os.path.lexists(p) for p in _release_paths(dest, secrets_dest, release).values()):
        release = f"{base_date}-{i}"
        i += 1
    return release


def release_prune(dest, keep, quiet=False):
    """Оставить `keep` последних выпусков; вернуть удалённые имена."""
    groups = {}
    for path in dest.glob("AI-Hub-full-*.zip"):
        release = path.name[len("AI-Hub-full-"):-len(".zip")]
        groups[release] = path
    ordered = sorted(groups.items(), key=lambda kv: kv[1].stat().st_mtime, reverse=True)
    removed = []
    for release, _ in ordered[keep:]:
        for name in ("AI-Hub-full-%s.zip" % release, "ai-hub-template-%s.zip" % release,
                     "SHA256SUMS-%s.txt" % release):
            victim = dest / name
            if victim.exists():
                try:
                    victim.unlink()
                    removed.append(name)
                except OSError:
                    pass
        log_line("PRUNE %s" % release)
    return removed


class ReleaseLock:
    def __init__(self, path, quiet=False):
        self.path = path
        self.quiet = quiet

    def __enter__(self):
        if self.path.exists():
            try:
                age = time.time() - self.path.stat().st_mtime
            except OSError:
                age = 0
            if age < LOCK_STALE_SECONDS:
                raise RuntimeError("BUSY")
            self.path.unlink(missing_ok=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(str(os.getpid()), encoding="utf-8")
        return self

    def __exit__(self, *exc):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


def make_manifest(release, stats, fingerprint_value, entries_count, total_bytes):
    return {
        "schema": "ai-hub-full-release/1",
        "release": release,
        "created": now_local().isoformat(timespec="seconds"),
        "hub": HUB.name,
        "product": {
            "name": "AI-Hub",
            "parts": ["hub", "harness", "panel", "office"],
            "note": "хаб (с панелью plugins/ и офисом integrations/habblaud) "
                    "+ настройки DeepSeek Harness; ChatGPT/Codex и Hermes "
                    "в продукт не входят (D-035)",
        },
        "blocks": stats,
        "files": entries_count,
        "bytes": total_bytes,
        "fingerprint": fingerprint_value,
        "excluded": {
            "dirs": sorted(HUB_EXCLUDE_DIRS),
            "files": sorted(HUB_EXCLUDE_FILES),
            "globs": list(HUB_EXCLUDE_GLOBS),
            "reason": "L4-секреты и L3-runtime не отправляются в облако (D-009, D-015)",
        },
    }


def staging_dir(explicit=None):
    """Очищать можно только новый каталог, созданный для этого запуска."""
    base = HUB / ".tmp"
    if base.resolve() != base:
        raise RuntimeError("Каталог .tmp должен находиться внутри хаба")
    path = Path(explicit).resolve() if explicit else base / ("hub-release-%d-%d" % (os.getpid(), time.time_ns()))
    if path.parent != base:
        raise RuntimeError("Используйте новый каталог внутри .tmp")
    path.mkdir(parents=True, exist_ok=False)
    return path


def _trusted_backup_root(raw, hub):
    if not isinstance(raw, str) or not raw.strip():
        raise RuntimeError("Сначала укажите локальный диск копий в config/backup.json")
    root = Path(raw).expanduser()
    if not root.is_absolute() or root != root.resolve() or root.anchor.startswith(("//", "\\\\")):
        raise RuntimeError("Нужен абсолютный локальный путь без ссылок и сетевых папок")
    if root == hub or root.is_relative_to(hub) or hub.is_relative_to(root) or root == Path(root.anchor):
        raise RuntimeError("Каталог копий должен быть отдельным каталогом вне проекта")
    sync_markers = ("googledrive", "onedrive", "dropbox", "icloud", "googledisk")
    for part in root.parts:
        normalized = re.sub(r"[^a-z0-9а-я]", "", part.casefold())
        if any(marker in normalized for marker in sync_markers) or "гуглдиск" in normalized:
            raise RuntimeError("Личные копии нельзя писать в каталог облачной синхронизации")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(root.anchor) != 3:  # DRIVE_FIXED
            raise RuntimeError("Для личного выпуска нужен доверенный локальный фиксированный диск")
    return root


def release_destinations(explicit=None):
    config = read_json(BACKUP_CONFIG)
    root = _trusted_backup_root(config.get("destination"), HUB)
    dest = root / "AI-Hub-private-releases"
    secrets = root / "AI-Hub-secrets"
    for path in (dest, secrets):
        if path.resolve() != path:
            raise RuntimeError("Каталог назначения не должен быть ссылкой")
    if explicit and Path(explicit).expanduser().resolve() != dest:
        raise RuntimeError("Личный архив допускается только в каталог из config/backup.json")
    return dest, secrets


def build(args, quiet=False):
    dest, secrets_dest = release_destinations(args.dest)
    if args.release and not re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:-\d+)?', args.release):
        raise RuntimeError("Неверная дата выпуска")
    base_date = now_local().date().isoformat()
    entries, stats = collect()
    fp = fingerprint(entries)
    total_bytes = sum(s["bytes"] for s in stats.values())

    state = read_json(STATE_FILE)
    emit("состав: хаб %d, harness %d файлов; %s"
         % (stats["hub"]["files"], stats["harness"]["files"],
            human_bytes(total_bytes)), quiet)
    emit("отпечаток: %s" % fp[:16], quiet)

    if args.dry_run:
        emit("dry-run: архивы не пишутся", quiet)
        return 0

    if not args.force and verified_release(state, dest, secrets_dest, fp, args.release):
        emit("SKIP: содержимое не изменилось (выпуск %s)" % state.get("release"), quiet)
        log_line("SKIP release=%s" % state.get("release"))
        return 0

    release = args.release or next_release(dest, base_date, secrets_dest)
    if any(os.path.lexists(p) for p in _release_paths(dest, secrets_dest, release).values()):
        raise RuntimeError("Выпуск с таким номером уже существует; выберите новый номер")
    stage = staging_dir(args.stage)
    try:
        return _publish(args, quiet, stage, dest, secrets_dest, release, entries, stats, fp,
                        total_bytes)
    finally:
        if not args.keep_stage:
            shutil.rmtree(stage, ignore_errors=True)
        else:
            emit("временный каталог сохранён: %s" % stage, quiet)


def export_template(stage, release, quiet=False):
    """Шаблонный архив рядом с полным.

    В развёрнутом контуре манифеста шаблона нет (D-014: docs/TEMPLATE.md живёт
    только в исходном), поэтому шаг пропускается, а полный выпуск собирается.
    """
    if not (HUB / "docs" / "TEMPLATE.md").is_file():
        emit("шаблонный архив пропущен: нет docs/TEMPLATE.md (развёрнутый контур, D-014)", quiet)
        return None
    tpl_dir = stage / ("tpl-%s" % release)
    proc = subprocess.run([sys.executable, str(HUB / "tools" / "hub.py"), "template", "export",
                           "--out", str(tpl_dir), "--zip", "--force"],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=str(HUB))
    if proc.returncode != 0:
        raise RuntimeError("template export failed:\n%s\n%s" % (proc.stdout, proc.stderr))
    produced = sorted(stage.glob(tpl_dir.name + "*.zip"))
    if not produced:
        raise RuntimeError("template zip not produced")
    tpl = stage / ("ai-hub-template-%s.zip" % release)
    shutil.move(str(produced[0]), tpl)
    return tpl


def _publish(args, quiet, stage, dest, secrets_dest, release, entries, stats, fp, total_bytes):
    emit("выпуск %s\nstage   %s\ndest    %s" % (release, stage, dest), quiet)
    secret_srcs = _secret_entries()
    initial_secret_fp = fingerprint(secret_srcs)
    values = secret_values()
    emit("значений секретов под лик-скан: %d" % len(values), quiet)

    manifest = make_manifest(release, stats, fp, len(entries), total_bytes)
    manifest_path = stage / "MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    readme_path = stage / "README-RESTORE.md"
    readme_path.write_text(README_RESTORE, encoding="utf-8")

    full = stage / ("AI-Hub-full-%s.zip" % release)
    n_full = build_zip(full, entries + [(readme_path, "README-RESTORE.md"),
                                        (manifest_path, "MANIFEST.json")])

    tpl = export_template(stage, release, quiet)

    # секреты остаются локально: они нужны для полного восстановления
    sec = stage / ("secrets-%s.zip" % release)
    secret_readme = stage / "README-SECRETS.txt"
    secret_readme.write_text(
        "AI-Hub - секреты продукта для переноса.\n"
        "НЕ В ОБЛАКО, только доверенный канал.\n"
        "Куда класть - см. README-RESTORE.md в полном архиве.\n", encoding="utf-8")
    build_zip(sec, secret_srcs + [(secret_readme, "README-SECRETS.txt")])

    emit("\n== проверка ==", quiet)
    artifacts = [("full", full)] + ([("template", tpl)] if tpl else [])
    report = {}
    failed = False
    for key, path in artifacts:
        count, path_leaks, content_leaks = scan_zip(path, values)
        report[key] = {"entries": count, "sha256": sha256(path),
                       "bytes": path.stat().st_size,
                       "path_leaks": path_leaks, "content_leaks": content_leaks}
        emit("%-9s файлов=%4d размер=%8d путь_утечки=%d значение_утечки=%d"
             % (key, count, path.stat().st_size, len(path_leaks), len(content_leaks)), quiet)
        for item in path_leaks[:5]:
            emit("   LEAK PATH: %s" % item, quiet)
        for item in content_leaks[:5]:
            emit("   LEAK VALUE: %s" % item, quiet)
        failed |= bool(path_leaks or content_leaks)
    if failed:
        raise RuntimeError("лик-проверка не пройдена — архивы не скопированы")
    if (fingerprint(entries) != fp or fingerprint(_secret_entries()) != initial_secret_fp
            or not _secret_matches(sec)):
        raise RuntimeError("Входные файлы изменились во время сборки; повторите выпуск")
    secret_sha = sha256(sec)

    dest.mkdir(parents=True, exist_ok=True)
    sums = []
    for key, path in artifacts:
        target = dest / path.name
        shutil.copy2(path, target)
        if sha256(target) != report[key]["sha256"]:
            raise RuntimeError("SHA-256 не совпала после копирования: %s" % target.name)
        sums.append("%s  %s" % (report[key]["sha256"], target.name))
    (dest / ("SHA256SUMS-%s.txt" % release)).write_text(
        "AI-Hub release %s. Verify: Get-FileHash <file> -Algorithm SHA256\n" % release
        + "\n".join(sums) + "\n", encoding="utf-8-sig")

    secrets_dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(sec, secrets_dest / sec.name)
    if sha256(secrets_dest / sec.name) != secret_sha:
        raise RuntimeError("Контрольная сумма локального архива секретов не совпала")

    removed = release_prune(dest, args.keep, quiet)
    write_json(STATE_FILE, {"release": release, "fingerprint": fp,
                            "verification_schema": 1,
                            "archive_sha256": {key: row["sha256"] for key, row in report.items()},
                            "private_archive_sha256": secret_sha,
                            "created": now_local().isoformat(timespec="seconds"),
                            "files": len(entries), "bytes": total_bytes,
                            "zip": full.name, "zip_bytes": full.stat().st_size,
                            "template": tpl.name if tpl else ""})
    log_line("OK release=%s files=%d bytes=%d zip=%d" % (release, n_full, total_bytes,
                                                         full.stat().st_size))
    emit("\nготово: %s (%d записи, %s)"
         % (dest, n_full, human_bytes(full.stat().st_size)), quiet)
    emit("секреты локально: %s" % (secrets_dest / sec.name), quiet)
    if removed:
        emit("удалено по retention: %s" % ", ".join(removed), quiet)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Личный архив AI-Hub, только локальное хранение")
    parser.add_argument("--release", help="номер выпуска, по умолчанию ГГГГ-ММ-ДД[-N]")
    parser.add_argument("--dest", help="локальный AI-Hub-private-releases из config/backup.json")
    parser.add_argument("--stage", help="новый временный каталог внутри .tmp")
    parser.add_argument("--keep", type=int, default=KEEP_RELEASES,
                        help="сколько выпусков хранить в каталоге назначения")
    parser.add_argument("--keep-stage", action="store_true", help="не удалять временные файлы")
    parser.add_argument("--force", action="store_true", help="собирать даже без изменений")
    parser.add_argument("--dry-run", action="store_true", help="только посчитать состав")
    parser.add_argument("--quiet", action="store_true", help="только журнал, без вывода")
    args = parser.parse_args(argv)
    quiet = args.quiet or sys.stdout is None

    try:
        with ReleaseLock(LOCK_FILE, quiet):
            return build(args, quiet)
    except (RuntimeError, OSError) as exc:
        if str(exc) == "BUSY":
            log_line("BUSY: другой выпуск уже идёт")
            return 2
        log_line("FAIL %s" % str(exc).replace("\n", " | "))
        if not quiet:
            print("ОШИБКА: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
