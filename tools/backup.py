#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Резервное копирование проектов в локальное хранилище.

Движок копирует только изменившиеся проекты, хранит последние N версий на
каждый проект и пишет состояние/журнал. Содержимое файлов не читается и никуда
не отправляется: это локальная копия для восстановления.

Использование:
    py -3 -B tools/backup.py run
    py -3 -B tools/backup.py run --project AI-Hub --force
    py -3 -B tools/backup.py status
    py -3 -B tools/backup.py check
    py -3 -B tools/backup.py restore --project AI-Hub --dest <новый каталог>

Коды возврата: 0 — успех/изменений нет, 1 — ошибка, 2 — уже идёт другой прогон.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import hubio

HUB = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = HUB / "config" / "backup.json"
SCHEMA = 1
TOOL = "tools/backup.py"
LOCK_TTL_SECONDS = 6 * 60 * 60
PARTIAL_TTL_SECONDS = 24 * 60 * 60


class BackupError(RuntimeError):
    """Ошибка конфигурации, источника или копирования."""


class AlreadyRunning(BackupError):
    """Другой прогон уже держит замок."""


# ---------------------------------------------------------------------------
# Время и файлы
# ---------------------------------------------------------------------------

def now_local() -> datetime:
    return datetime.now().astimezone()


def now_iso() -> str:
    return now_local().isoformat(timespec="seconds")


def snapshot_id() -> str:
    return now_local().strftime("%Y-%m-%d_%H%M%S_%f")


def _replace_with_retry(src: Path, dst: Path, attempts: int = 6, delay: float = 0.05) -> None:
    """os.replace с повторами: Windows отдаёт WinError 5/32, если каталог или
    файл временно держит антивирус, индексатор или другой процесс."""
    hubio.replace_with_retry(src, dst, attempts=attempts, delay=delay)


def write_json(path: Path, payload: dict) -> None:
    hubio.write_json_atomic(path, payload)


def read_json(path: Path) -> dict:
    try:
        return hubio.read_json(path, {})
    except (OSError, ValueError) as exc:
        raise BackupError(f"не читается JSON {path}: {exc}") from exc


def log_line(path: Path, text: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{now_iso()} {text}\n")
        return True
    except OSError:
        # Журнал не должен ломать сам бэкап.
        return False


def human_bytes(value: int) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


# ---------------------------------------------------------------------------
# Конфигурация
# ---------------------------------------------------------------------------

def _normalise_project(raw: dict, global_dirs: list[str], global_files: list[str]) -> dict:
    name = str(raw.get("name") or "").strip()
    source = str(raw.get("source") or "").strip()
    if not name:
        raise BackupError("у проекта не задано имя")
    if not source:
        raise BackupError(f"у проекта {name} не задан source")
    mode = str(raw.get("mode") or "tree").strip().lower()
    if mode not in ("tree", "git"):
        raise BackupError(f"проект {name}: mode должен быть tree или git")
    dirs = list(global_dirs) + [str(item) for item in raw.get("exclude_dirs", [])]
    files = list(global_files) + [str(item) for item in raw.get("exclude_files", [])]
    trigger_dirs = [str(item) for item in raw.get("fingerprint_exclude_dirs", [])]
    trigger_files = [str(item) for item in raw.get("fingerprint_exclude_files", [])]
    if mode == "git" and ".git" not in dirs:
        dirs.append(".git")
    retention = raw.get("retention")
    if retention is not None:
        retention = int(retention)
        if not 1 <= retention <= 1000:
            raise BackupError(f"проект {name}: retention должен быть 1..1000")
    return {
        "name": name,
        "source": Path(source),
        "mode": mode,
        "exclude_dirs": _dedupe(dirs),
        "exclude_files": _dedupe(files),
        "fingerprint_exclude_dirs": _dedupe(trigger_dirs),
        "fingerprint_exclude_files": _dedupe(trigger_files),
        "retention": retention,
    }


def _dedupe(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        key = item.replace("\\", "/").strip().lower()
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def load_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    path = Path(path)
    payload = read_json(path)
    if not payload:
        raise BackupError(f"нет конфигурации: {path}")
    destination = str(payload.get("destination") or "").strip()
    if not destination:
        raise BackupError("в конфигурации не задан destination")
    global_dirs = [str(item) for item in payload.get("exclude_dirs", [])]
    global_files = [str(item) for item in payload.get("exclude_files", [])]
    projects = []
    names = set()
    for raw in payload.get("projects", []):
        project = _normalise_project(raw, global_dirs, global_files)
        if project["name"] in names:
            raise BackupError(f"проект {project['name']} указан дважды")
        names.add(project["name"])
        projects.append(project)
    if not projects:
        raise BackupError("в конфигурации нет проектов")
    retention = int(payload.get("retention", 10))
    if not 1 <= retention <= 1000:
        raise BackupError("retention должен быть 1..1000")
    return {
        "path": path,
        "destination": Path(destination),
        "retention": retention,
        "min_free_gb": float(payload.get("min_free_gb", 0)),
        "status_file": payload.get("status_file"),
        "log_file": payload.get("log_file", "_logs/backup.log"),
        "state_file": payload.get("state_file", "_state/state.json"),
        "projects": projects,
        "raw": payload,
    }


def project_by_name(config: dict, name: str) -> dict:
    for project in config["projects"]:
        if project["name"] == name:
            return project
    raise BackupError(f"проект не найден в конфигурации: {name}")


# ---------------------------------------------------------------------------
# Исключения и отпечаток
# ---------------------------------------------------------------------------

def _rule_matches(rel: str, name: str, rules: list[str], is_dir: bool) -> bool:
    rel_l = rel.replace("\\", "/").strip("/")
    name_l = name.lower()
    for rule in rules:
        clean = str(rule).replace("\\", "/").strip().strip("/")
        if not clean:
            continue
        if "/" in clean:
            clean_l = clean.lower()
            if rel_l.lower() == clean_l or rel_l.lower().startswith(clean_l + "/"):
                return True
        elif any(ch in clean for ch in "*?[]"):
            if fnmatch.fnmatch(name_l, clean.lower()):
                return True
        else:
            clean_l = clean.lower()
            if name_l == clean_l:
                return True
            # Правило без слэша исключает имя на любом уровне пути.
            if any(part == clean_l for part in rel_l.lower().split("/")):
                return True
    return False


def _excluded(rel: str, name: str, is_dir: bool, project: dict) -> bool:
    rules = project["exclude_dirs"] if is_dir else project["exclude_files"]
    return _rule_matches(rel, name, rules, is_dir)


def _walk_files(root: Path, project: dict):
    """Обходит дерево, не заходя в исключённые каталоги и не следуя ссылкам."""
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as exc:
            raise BackupError(f"не читается каталог {current}: {exc}") from exc
        for entry in entries:
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_link = entry.is_symlink()
            except OSError:
                continue
            rel = str(Path(entry.path).relative_to(root)).replace("\\", "/")
            if is_dir and not is_link:
                if _excluded(rel, entry.name, True, project):
                    continue
                stack.append(Path(entry.path))
                continue
            if _excluded(rel, entry.name, False, project):
                continue
            yield Path(entry.path), rel, is_link


def _trigger_project(project: dict) -> dict:
    """Правила отпечатка: копирование и срабатывание могут различаться.

    Например, runtime-каталог storage копируется в снимок, но сам по себе не
    считается изменением проекта.
    """
    if not project.get("fingerprint_exclude_dirs") and not project.get("fingerprint_exclude_files"):
        return project
    return {
        **project,
        "exclude_dirs": _dedupe(project["exclude_dirs"] + project.get("fingerprint_exclude_dirs", [])),
        "exclude_files": _dedupe(project["exclude_files"] + project.get("fingerprint_exclude_files", [])),
    }


def fingerprint_tree(root: Path, project: dict) -> tuple[str, int, int]:
    digest = hashlib.sha256()
    count = 0
    total = 0
    project = _trigger_project(project)
    for path, rel, is_link in sorted(_walk_files(root, project), key=lambda item: item[1]):
        try:
            if is_link:
                line = f"L\t{rel}\t{os.readlink(path)}"
                size = 0
            else:
                stat = path.stat()
                line = f"F\t{rel}\t{stat.st_size}\t{stat.st_mtime_ns}"
                size = stat.st_size
        except OSError as exc:
            raise BackupError(f"не читается файл {path}: {exc}") from exc
        digest.update(line.encode("utf-8", "surrogateescape"))
        digest.update(b"\n")
        count += 1
        total += size
    return f"sha256:{digest.hexdigest()}", count, total


def git_capture(source: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(source), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        raise BackupError(f"git {' '.join(args)} завершился с кодом {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def git_extra(source: Path, project: dict) -> str:
    head = git_capture(source, "rev-parse", "HEAD").strip()
    refs = git_capture(source, "for-each-ref", "--format=%(refname) %(objectname)").strip()
    raw = git_capture(source, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    trigger = _trigger_project(project)
    kept = []
    for entry in raw.split("\0"):
        if not entry:
            continue
        path = entry[3:] if len(entry) > 3 else entry
        path = path.replace("\\", "/").strip("/")
        if _rule_matches(path, Path(path).name, trigger["exclude_dirs"], True):
            continue
        if _rule_matches(path, Path(path).name, trigger["exclude_files"], False):
            continue
        kept.append(entry)
    status = "\0".join(kept)
    return f"HEAD {head}\nREFS\n{refs}\nSTATUS\n{status}\n"


# ---------------------------------------------------------------------------
# Копирование
# ---------------------------------------------------------------------------

def _robocopy_paths(root: Path, project: dict) -> tuple[list[str], list[str], list[str], list[str]]:
    dir_names: list[str] = []
    dir_paths: list[str] = []
    file_names: list[str] = []
    file_paths: list[str] = []
    for rule in project["exclude_dirs"]:
        clean = str(rule).replace("/", "\\").strip("\\")
        if not clean:
            continue
        if "\\" in clean:
            dir_paths.append(str(root / clean))
        else:
            dir_names.append(clean)
    for rule in project["exclude_files"]:
        clean = str(rule).replace("/", "\\").strip("\\")
        if not clean:
            continue
        if "\\" in clean:
            file_paths.append(str(root / clean))
        else:
            file_names.append(clean)
    return dir_names, dir_paths, file_names, file_paths


def _robocopy(source: Path, target: Path, project: dict) -> None:
    target.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        def ignore(directory, names):
            base = Path(directory)
            ignored = []
            for name in names:
                rel = str((base / name).relative_to(source)).replace("\\", "/")
                full = base / name
                is_dir = full.is_dir() and not full.is_symlink()
                if _excluded(rel, name, is_dir, project):
                    ignored.append(name)
            return set(ignored)

        shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore, symlinks=True)
        return

    dir_names, dir_paths, file_names, file_paths = _robocopy_paths(source, project)
    command = [
        "robocopy",
        str(source),
        str(target),
        "/E",
        "/COPY:DAT",
        "/DCOPY:T",
        "/R:1",
        "/W:1",
        "/XJ",
        "/NFL",
        "/NDL",
        "/NJH",
        "/NJS",
        "/NP",
        "/MT:8",
    ]
    if dir_names:
        command += ["/XD", *dir_names]
    if dir_paths:
        command += ["/XD", *dir_paths]
    if file_names:
        command += ["/XF", *file_names]
    if file_paths:
        command += ["/XF", *file_paths]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="mbcs" if os.name == "nt" else "utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode >= 8:
        tail = (result.stdout or "").strip().splitlines()[-8:]
        raise BackupError(f"robocopy {source} -> {target} код {result.returncode}: " + " | ".join(tail))


def tree_stats(root: Path) -> tuple[int, int]:
    count = 0
    total = 0
    for dirpath, _, files in os.walk(root):
        for name in files:
            try:
                total += (Path(dirpath) / name).stat().st_size
                count += 1
            except OSError:
                continue
    return count, total


def make_bundle(source: Path, bundle: Path) -> None:
    bundle.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["git", "-C", str(source), "bundle", "create", str(bundle), "--all"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    if result.returncode != 0:
        raise BackupError(f"git bundle create код {result.returncode}: {result.stderr.strip()}")
    verify = subprocess.run(
        ["git", "-C", str(source), "bundle", "verify", str(bundle.resolve())],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    if verify.returncode != 0:
        raise BackupError(f"git bundle verify код {verify.returncode}: {verify.stderr.strip()}")


def project_fingerprint(project: dict) -> tuple[str, int, int]:
    source = project["source"]
    if not source.is_dir():
        raise BackupError(f"источник не найден: {source}")
    if project["mode"] == "git" and not (source / ".git").is_dir():
        raise BackupError(f"проект {project['name']}: mode=git, но нет .git в {source}")
    extra = git_extra(source, project) if project["mode"] == "git" else ""
    fingerprint, source_files, source_bytes = fingerprint_tree(source, project)
    if extra:
        fingerprint = "sha256:" + hashlib.sha256(
            (fingerprint + "\n" + extra).encode("utf-8")
        ).hexdigest()
    return fingerprint, source_files, source_bytes


def create_snapshot(config: dict, project: dict, force: bool = False,
                    known: tuple[str, int, int] | None = None) -> dict | None:
    source = project["source"]
    fingerprint, source_files, source_bytes = known or project_fingerprint(project)
    destination = config["destination"]
    project_dir = destination / project["name"]
    project_dir.mkdir(parents=True, exist_ok=True)
    state = load_state(config)
    previous = state.get("projects", {}).get(project["name"], {})
    if not force and previous.get("fingerprint") == fingerprint:
        latest = latest_snapshot(project_dir)
        if latest and (latest / "_meta.json").is_file():
            return None

    identifier = snapshot_id()
    final = project_dir / identifier
    if final.exists():
        final = project_dir / f"{identifier}_{int(time.time_ns() % 1000):03d}"
    partial = project_dir / f".{final.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    started = now_iso()
    try:
        if project["mode"] == "git":
            _robocopy(source, partial / "worktree", project)
            make_bundle(source, partial / f"{_safe_name(project['name'])}.bundle")
            (partial / "git-head.txt").write_text(
                git_capture(source, "rev-parse", "HEAD"), encoding="utf-8", newline="\n"
            )
            (partial / "git-status.txt").write_text(
                git_capture(source, "status", "--porcelain=v1", "--untracked-files=all"),
                encoding="utf-8",
                newline="\n",
            )
            (partial / "git-diff-stat.txt").write_text(
                git_capture(source, "diff", "--stat") + git_capture(source, "diff", "--cached", "--stat"),
                encoding="utf-8",
                newline="\n",
            )
        else:
            _robocopy(source, partial / "tree", project)
        files, size = tree_stats(partial)
        meta = {
            "schema": SCHEMA,
            "tool": TOOL,
            "project": project["name"],
            "source": str(source),
            "mode": project["mode"],
            "id": final.name,
            "started": started,
            "finished": now_iso(),
            "status": "done",
            "fingerprint": fingerprint,
            "source_files": source_files,
            "source_bytes": source_bytes,
            "files": files,
            "bytes": size,
            "host": socket.gethostname(),
            "excluded_dirs": project["exclude_dirs"],
            "excluded_files": project["exclude_files"],
        }
        write_json(partial / "_meta.json", meta)
        _replace_with_retry(partial, final)
        return meta
    except Exception:
        if partial.exists():
            shutil.rmtree(partial, ignore_errors=True)
        raise


def _safe_name(name: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in name)
    return safe.strip(".-") or "project"


# ---------------------------------------------------------------------------
# Состояние, замок, retention
# ---------------------------------------------------------------------------

def state_path(config: dict) -> Path:
    return config["destination"] / config["state_file"]


def load_state(config: dict) -> dict:
    state = read_json(state_path(config))
    if not state:
        state = {"schema": SCHEMA, "projects": {}}
    state.setdefault("projects", {})
    return state


def save_state(config: dict, state: dict) -> None:
    state["schema"] = SCHEMA
    state["updated"] = now_iso()
    write_json(state_path(config), state)


class BackupLock:
    def __init__(self, path: Path):
        self.path = path
        self.fd: int | None = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, f"{os.getpid()} {socket.gethostname()} {now_iso()}\n".encode("utf-8"))
                return self
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    age = LOCK_TTL_SECONDS + 1
                if age <= LOCK_TTL_SECONDS:
                    raise AlreadyRunning(f"уже идёт другой прогон: {self.path}")
                try:
                    self.path.unlink()
                except OSError:
                    raise AlreadyRunning(f"не удаляется старый замок: {self.path}")
        raise AlreadyRunning(f"не удалось взять замок: {self.path}")

    def __exit__(self, exc_type, exc, tb):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        try:
            self.path.unlink()
        except OSError:
            pass
        return False


def snapshot_dirs(project_dir: Path) -> list[Path]:
    if not project_dir.is_dir():
        return []
    items = []
    for item in project_dir.iterdir():
        if item.is_dir() and not item.name.startswith(".") and (item / "_meta.json").is_file():
            items.append(item)
    return sorted(items, key=lambda item: item.name, reverse=True)


def latest_snapshot(project_dir: Path) -> Path | None:
    items = snapshot_dirs(project_dir)
    return items[0] if items else None


def prune_project(project_dir: Path, keep: int, log: Path) -> list[str]:
    removed = []
    for item in snapshot_dirs(project_dir)[keep:]:
        try:
            shutil.rmtree(item)
            removed.append(item.name)
            log_line(log, f"PRUNE {project_dir.name} {item.name}")
        except OSError as exc:
            log_line(log, f"PRUNE-FAIL {project_dir.name} {item.name} {exc}")
    now = time.time()
    entries = project_dir.iterdir() if project_dir.is_dir() else []
    for item in entries:
        if item.is_dir() and item.name.startswith(".") and item.name.endswith(".partial"):
            try:
                if now - item.stat().st_mtime > PARTIAL_TTL_SECONDS:
                    shutil.rmtree(item, ignore_errors=True)
                    log_line(log, f"PRUNE-PARTIAL {project_dir.name} {item.name}")
            except OSError:
                pass
    return removed


# ---------------------------------------------------------------------------
# Команды
# ---------------------------------------------------------------------------

def run_backup(config: dict, selected: list[str] | None = None, force: bool = False,
               dry_run: bool = False, quiet: bool = False, no_retention: bool = False,
               log_path: Path | None = None) -> int:
    destination = config["destination"]
    destination.mkdir(parents=True, exist_ok=True)
    log = log_path or (destination / config["log_file"])
    projects = config["projects"]
    if selected:
        projects = [project_by_name(config, name) for name in selected]

    free = shutil.disk_usage(destination).free
    if config["min_free_gb"] and free < config["min_free_gb"] * 1024 ** 3:
        raise BackupError(
            f"на {destination} свободно {human_bytes(free)}, нужно минимум {config['min_free_gb']:.1f} GB"
        )

    with BackupLock(destination / "_state" / "backup.lock"):
        state = load_state(config)
        state["destination"] = str(destination)
        state["last_run"] = now_iso()
        state["last_result"] = "ok"
        results = []
        failures = 0
        for project in projects:
            if dry_run:
                try:
                    fingerprint, files, size = project_fingerprint(project)
                except Exception as exc:
                    failures += 1
                    log_line(log, f"DRY-FAIL {project['name']}: {exc}")
                    results.append({"project": project["name"], "status": "failed", "error": str(exc)})
                    if not quiet:
                        print(f"FAIL  {project['name']}: {exc}")
                    continue
                previous = state["projects"].get(project["name"], {})
                changed = force or previous.get("fingerprint") != fingerprint
                results.append({"project": project["name"],
                                "status": "would-copy" if changed else "no-changes"})
                if not quiet:
                    print(("COPY  " if changed else "SKIP  ") + project["name"] +
                          ("" if changed else ": изменений нет") +
                          f" ({files} файлов, {human_bytes(size)})")
                continue
            try:
                meta = create_snapshot(config, project, force=force)
            except Exception as exc:
                failures += 1
                log_line(log, f"FAIL {project['name']}: {exc}")
                results.append({"project": project["name"], "status": "failed", "error": str(exc)})
                if not quiet:
                    print(f"FAIL  {project['name']}: {exc}")
                continue
            project_dir = destination / project["name"]
            if meta is None:
                previous = state["projects"].get(project["name"], {})
                previous["checked"] = now_iso()
                previous["status"] = "no-changes"
                state["projects"][project["name"]] = previous
                results.append({"project": project["name"], "status": "no-changes",
                                "snapshot": previous.get("snapshot")})
                log_line(log, f"SKIP {project['name']} no changes")
                if not quiet:
                    print(f"SKIP  {project['name']}: изменений нет")
                continue
            removed = []
            if not no_retention:
                keep = project.get("retention") or config["retention"]
                removed = prune_project(project_dir, keep, log)
            state["projects"][project["name"]] = {
                "fingerprint": meta["fingerprint"],
                "snapshot": meta["id"],
                "path": str(project_dir / meta["id"]),
                "finished": meta["finished"],
                "status": "done",
                "files": meta["files"],
                "bytes": meta["bytes"],
            }
            state["last_ok"] = meta["finished"]
            results.append({"project": project["name"], "status": "done", "snapshot": meta["id"],
                            "files": meta["files"], "bytes": meta["bytes"], "pruned": removed})
            log_line(log, f"OK {project['name']} {meta['id']} files={meta['files']} bytes={meta['bytes']} pruned={len(removed)}")
            if not quiet:
                print(f"OK    {project['name']}: {meta['id']} ({meta['files']} файлов, {human_bytes(meta['bytes'])})")
                if removed:
                    print(f"      удалено старых версий: {len(removed)}")
        if dry_run:
            if not quiet:
                print(f"ИТОГ  проверка: {len(results)} проектов, ошибок {failures} (ничего не скопировано)")
            return 1 if failures else 0
        if failures:
            state["last_result"] = "partial" if failures < len(projects) else "failed"
        elif any(item["status"] == "done" for item in results):
            state["last_result"] = "ok"
        else:
            state["last_result"] = "no-changes"
        save_state(config, state)
        write_status(config, state, results)
        if not quiet:
            print(f"ИТОГ  {state['last_result']}: {len(results)} проектов, ошибок {failures}")
        return 1 if failures else 0


def write_status(config: dict, state: dict, results: list[dict]) -> None:
    status = {
        "schema": SCHEMA,
        "updated": now_iso(),
        "destination": str(config["destination"]),
        "last_run": state.get("last_run"),
        "last_ok": state.get("last_ok"),
        "last_result": state.get("last_result"),
        "projects": [],
    }
    for project in config["projects"]:
        item = state["projects"].get(project["name"], {})
        project_dir = config["destination"] / project["name"]
        status["projects"].append({
            "name": project["name"],
            "source": str(project["source"]),
            "snapshot": item.get("snapshot"),
            "finished": item.get("finished"),
            "status": item.get("status", "never"),
            "versions": len(snapshot_dirs(project_dir)),
            "files": item.get("files"),
            "bytes": item.get("bytes"),
        })
    status["results"] = results
    destination = config["destination"] / "_state" / "last.json"
    write_json(destination, status)
    status_file = config.get("status_file")
    if status_file:
        path = Path(status_file)
        if not path.is_absolute():
            path = HUB / path
        try:
            write_json(path, status)
        except OSError:
            pass


def command_status(config: dict, as_json: bool = False) -> int:
    state = load_state(config)
    rows = []
    for project in config["projects"]:
        item = state["projects"].get(project["name"], {})
        project_dir = config["destination"] / project["name"]
        latest = latest_snapshot(project_dir)
        meta = read_json(latest / "_meta.json") if latest else {}
        rows.append({
            "project": project["name"],
            "status": item.get("status", "never"),
            "snapshot": latest.name if latest else "",
            "finished": meta.get("finished") or item.get("finished", ""),
            "versions": len(snapshot_dirs(project_dir)),
            "files": meta.get("files"),
            "bytes": meta.get("bytes"),
            "source": str(project["source"]),
        })
    if as_json:
        print(json.dumps({"destination": str(config["destination"]), "projects": rows},
                         ensure_ascii=False, indent=2))
        return 0
    print(f"Бэкапы: {config['destination']}")
    print(f"{'Проект':<20} {'Статус':<11} {'Версий':>6}  {'Последняя':<20} {'Файлов':>7} {'Размер':>10}")
    for row in rows:
        print(f"{row['project']:<20} {row['status']:<11} {row['versions']:>6}  "
              f"{row['finished'][:19]:<20} {str(row['files'] or ''):>7} {human_bytes(row['bytes'] or 0):>10}")
    print(f"Итог прогона: {state.get('last_result', 'нет данных')} ({state.get('last_run', '')})")
    return 0


def command_check(config: dict, max_age_hours: float = 36, deep: bool = False, as_json: bool = False) -> int:
    state = load_state(config)
    problems = []
    rows = []
    last_run = state.get("last_run")
    age = None
    if last_run:
        try:
            age = (now_local() - datetime.fromisoformat(last_run)).total_seconds() / 3600
        except ValueError:
            age = None
    if age is None:
        problems.append("нет отметки о последнем прогоне")
    elif age > max_age_hours:
        problems.append(f"последний прогон был {age:.1f} ч назад (лимит {max_age_hours})")
    if state.get("last_result") in ("failed", "partial"):
        problems.append(f"последний прогон: {state.get('last_result')}")

    for project in config["projects"]:
        project_dir = config["destination"] / project["name"]
        latest = latest_snapshot(project_dir)
        row = {"project": project["name"], "snapshot": latest.name if latest else "", "ok": True, "error": ""}
        if not latest:
            row["ok"] = False
            row["error"] = "нет ни одной версии"
            problems.append(f"{project['name']}: нет ни одной версии")
            rows.append(row)
            continue
        meta = read_json(latest / "_meta.json")
        if not meta or meta.get("status") != "done":
            row["ok"] = False
            row["error"] = "нет _meta.json или статус не done"
            problems.append(f"{project['name']}: {row['error']}")
        if project["mode"] == "git":
            bundle = latest / f"{_safe_name(project['name'])}.bundle"
            if not bundle.is_file():
                row["ok"] = False
                row["error"] = "нет git bundle"
                problems.append(f"{project['name']}: нет {bundle.name}")
            elif deep:
                result = subprocess.run(["git", "-C", str(project["source"]), "bundle", "verify", str(bundle.resolve())],
                                        capture_output=True, text=True, encoding="utf-8",
                                        errors="replace", check=False)
                if result.returncode != 0:
                    row["ok"] = False
                    row["error"] = "git bundle verify failed"
                    problems.append(f"{project['name']}: bundle не проверяется")
        else:
            tree = latest / "tree"
            if not tree.is_dir():
                row["ok"] = False
                row["error"] = "нет каталога tree"
                problems.append(f"{project['name']}: нет tree")
            elif deep:
                files, size = tree_stats(tree)
                if meta and (files != meta.get("files") or size != meta.get("bytes")):
                    row["ok"] = False
                    row["error"] = "размер/число файлов не совпало с meta"
                    problems.append(f"{project['name']}: {row['error']}")
        rows.append(row)

    if as_json:
        print(json.dumps({"ok": not problems, "problems": problems, "projects": rows},
                         ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(("OK   " if row["ok"] else "FAIL ") + row["project"] +
                  (f"  {row['snapshot']}" if row["snapshot"] else "") +
                  (f"  {row['error']}" if row["error"] else ""))
        for problem in problems:
            print("FAIL  " + problem)
        print("RESULT " + ("OK" if not problems else "FAIL"))
    return 0 if not problems else 1


def command_list(config: dict, project_name: str | None = None) -> int:
    projects = [project_by_name(config, project_name)] if project_name else config["projects"]
    for project in projects:
        project_dir = config["destination"] / project["name"]
        items = snapshot_dirs(project_dir)
        print(f"{project['name']}: {len(items)} версий")
        for item in items:
            meta = read_json(item / "_meta.json")
            print(f"  {item.name}  {meta.get('finished', '')}  "
                  f"{meta.get('files', '?')} файлов  {human_bytes(int(meta.get('bytes') or 0))}")
    return 0


def command_restore(config: dict, project_name: str, destination: Path,
                    snapshot: str | None = None, force: bool = False) -> int:
    if force:
        raise BackupError("restore --force больше не поддерживается; укажите новый каталог")
    project = project_by_name(config, project_name)
    project_dir = config["destination"] / project["name"]
    if snapshot:
        if Path(snapshot).name != snapshot or snapshot in (".", ".."):
            raise BackupError("укажите идентификатор версии, без пути")
        source_snapshot = project_dir / snapshot
        if not source_snapshot.is_dir():
            raise BackupError(f"версия не найдена: {source_snapshot}")
    else:
        source_snapshot = latest_snapshot(project_dir)
        if not source_snapshot:
            raise BackupError(f"у проекта {project_name} нет версий")
    meta = read_json(source_snapshot / "_meta.json")
    if not meta or meta.get("status") != "done":
        raise BackupError(f"версия не готова: {source_snapshot}")
    if os.path.lexists(destination):
        raise BackupError(f"каталог назначения уже существует: {destination}")
    destination = destination.resolve()
    protected = [HUB, config["destination"], *(p["source"] for p in config["projects"])]
    protected.extend(Path(os.environ[key]) for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
                     if os.environ.get(key))
    if (destination == Path(destination.anchor) or str(destination).startswith("\\\\")
            or any(part.casefold() in {"googledrive", "google drive", "onedrive", "dropbox"}
                   or part.casefold().startswith("onedrive - ") for part in destination.parts)):
        raise BackupError("назначение должно быть новым локальным каталогом вне папок синхронизации")
    for path in protected:
        root = path.resolve()
        if destination.is_relative_to(root) or root.is_relative_to(destination):
            raise BackupError(f"назначение пересекается с защищённым каталогом: {root}")
    if os.path.lexists(destination):
        raise BackupError(f"каталог назначения уже существует: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = destination.with_name(f".ai-hub-restore-{uuid.uuid4().hex}")
    # Без mode=0700: на Windows песочница/антивирус снимают унаследованный ACL,
    # и запись в такой каталог падает с WinError 5 (I-0035).
    stage.mkdir()
    try:
        restore_contents(project, source_snapshot, stage, destination, meta)
        if os.path.lexists(destination):
            raise BackupError(f"каталог назначения уже существует: {destination}")
        _replace_with_retry(stage, destination)
    finally:
        if stage.is_dir() and not stage.is_symlink():
            # Уборка не должна подменять исходную ошибку восстановления.
            shutil.rmtree(stage, ignore_errors=True)
    print(f"OK    {project['name']} {source_snapshot.name} -> {destination}")
    return 0


def restore_contents(project: dict, source_snapshot: Path, target: Path,
                     destination: Path, meta: dict) -> None:
    if project["mode"] == "git":
        bundle = source_snapshot / f"{_safe_name(project['name'])}.bundle"
        if bundle.is_file():
            result = subprocess.run(["git", "clone", "--quiet", str(bundle), str(target)],
                                    capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", check=False)
            if result.returncode != 0:
                raise BackupError(f"git clone из bundle: {result.stderr.strip()}")
        worktree = source_snapshot / "worktree"
        if worktree.is_dir():
            _restore_copy(worktree, target)
    else:
        tree = source_snapshot / "tree"
        if not tree.is_dir():
            raise BackupError(f"в версии нет tree: {source_snapshot}")
        _restore_copy(tree, target)
    report = [
        f"Проект: {project['name']}",
        f"Версия: {source_snapshot.name}",
        f"Источник: {project['source']}",
        f"Восстановлено в: {destination}",
        f"Файлов: {meta.get('files')}  Байт: {meta.get('bytes')}",
        "",
        "Дальше:",
        "1. Проверьте файлы и при необходимости перенесите их на место вручную.",
        "2. Для AI-Hub: запустите py -3 -B tools/hub.py doctor в восстановленной папке.",
        "3. Секреты из копии не публикуйте в Git, чат и облако.",
    ]
    (target / "RESTORE-REPORT.txt").write_text("\n".join(report) + "\n", encoding="utf-8")


def _restore_copy(source: Path, target: Path) -> None:
    if os.name == "nt":
        result = subprocess.run(
            ["robocopy", str(source), str(target), "/E", "/COPY:DAT", "/DCOPY:T", "/R:1", "/W:1",
             "/NFL", "/NDL", "/NJH", "/NJS", "/NP"],
            capture_output=True, text=True, encoding="mbcs", errors="replace", check=False,
        )
        if result.returncode >= 8:
            raise BackupError(f"robocopy restore код {result.returncode}")
    else:
        shutil.copytree(source, target, dirs_exist_ok=True, symlinks=True)


def command_setup(destination: Path, retention: int = 10, include_office: bool = True,
                  include_harness: bool = True, force: bool = False) -> int:
    """Создать config/backup.json под этот компьютер и выбранный каталог."""
    destination = destination.expanduser().resolve()
    if destination.exists() and any(destination.iterdir()) and not force:
        raise BackupError(f"каталог назначения не пуст: {destination} (--force, если это ваша папка бэкапов)")
    destination.mkdir(parents=True, exist_ok=True)
    config_path = DEFAULT_CONFIG
    if config_path.exists() and not force:
        raise BackupError(f"config/backup.json уже существует: {config_path} (--force для перезаписи)")
    projects = [{
        "name": "AI-Hub",
        "source": str(HUB),
        "mode": "tree",
        "exclude_dirs": [".git", "node_modules", "storage", "backups", "artifacts"],
        "exclude_files": [".env", "auth.json", ".credentials.yaml", "*.log", "*.db"],
    }]
    if include_office:
        projects.append({
            "name": "AI-Hub-office",
            "source": str(HUB / "integrations" / "habblaud"),
            "mode": "tree",
            "exclude_dirs": ["node_modules", "app/node_modules"],
            "exclude_files": ["*.log", "*.db"],
        })
    if include_harness:
        profile = Path.home() / ".dsh" / "profiles" / "desktop"
        if profile.is_dir():
            projects.append({
                "name": "AI-Hub-harness",
                "source": str(profile),
                "mode": "tree",
                "exclude_dirs": ["node_modules", "cache", "sessions", "storages", "attachments"],
                "exclude_files": [".credentials.yaml", "*.log", "*.db"],
            })
    payload = {
        "destination": str(destination),
        "retention": max(1, min(1000, int(retention))),
        "min_free_gb": 1,
        "status_file": "storage/backup-status.json",
        "log_file": "_logs/backup.log",
        "state_file": "_state/state.json",
        "exclude_dirs": ["node_modules", ".git", "storage", "backups", "artifacts",
                         "__pycache__", ".venv", "cache", "sessions", "storages", "attachments"],
        "exclude_files": [".env", "auth.json", ".credentials.yaml", "*.log", "*.db"],
        "projects": projects,
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"OK    config/backup.json: {destination}")
    print(f"      проектов: {len(projects)} ({', '.join(p['name'] for p in projects)})")
    print("      секреты (.env, storage) в копию не входят")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Локальные бэкапы проектов AI-Hub")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="путь к config/backup.json")
    sub = parser.add_subparsers(dest="command", required=True)

    setup = sub.add_parser("setup", help="создать конфигурацию бэкапа (спросит каталог)")
    setup.add_argument("--dest", required=True, help="каталог хранения копий (локальный диск)")
    setup.add_argument("--retention", type=int, default=10, help="сколько версий хранить (1..1000)")
    setup.add_argument("--skip-office", action="store_true", help="не включать офис")
    setup.add_argument("--skip-harness", action="store_true", help="не включать профиль DSH")
    setup.add_argument("--force", action="store_true", help="перезаписать существующую конфигурацию")

    run = sub.add_parser("run", help="сделать копии изменившихся проектов")
    run.add_argument("--project", action="append", default=[], help="только этот проект (можно повторять)")
    run.add_argument("--force", action="store_true", help="копировать даже без изменений")
    run.add_argument("--dry-run", action="store_true", help="показать, что изменилось, но не копировать")
    run.add_argument("--quiet", action="store_true", help="только журнал, без вывода")
    run.add_argument("--no-retention", action="store_true", help="не удалять старые версии")
    run.add_argument("--dest", help="переопределить каталог бэкапов (для проверки)")
    run.add_argument("--log", help="переопределить файл журнала")

    status = sub.add_parser("status", help="состояние и число версий")
    status.add_argument("--json", action="store_true")

    check = sub.add_parser("check", help="проверить свежесть и целостность")
    check.add_argument("--max-age-hours", type=float, default=36)
    check.add_argument("--deep", action="store_true")
    check.add_argument("--json", action="store_true")

    listing = sub.add_parser("list", help="список версий проекта")
    listing.add_argument("--project")

    restore = sub.add_parser("restore", help="восстановить версию в новый каталог")
    restore.add_argument("--project", required=True)
    restore.add_argument("--snapshot", help="id версии; по умолчанию последняя")
    restore.add_argument("--dest", required=True)
    restore.add_argument("--force", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "setup":
        try:
            return command_setup(Path(args.dest), args.retention,
                                 include_office=not args.skip_office,
                                 include_harness=not args.skip_harness,
                                 force=args.force)
        except (BackupError, OSError, ValueError) as exc:
            print(f"ERROR {exc}", file=sys.stderr)
            return 1
    log = Path(args.log) if args.command == "run" and args.log else None
    try:
        config = load_config(args.config)
        if args.command == "run":
            if args.dest:
                config["destination"] = Path(args.dest)
            log = log or (config["destination"] / config["log_file"])
            return run_backup(config, selected=args.project or None, force=args.force,
                              dry_run=args.dry_run, quiet=args.quiet,
                              no_retention=args.no_retention, log_path=log)
        if args.command == "status":
            return command_status(config, as_json=args.json)
        if args.command == "check":
            return command_check(config, max_age_hours=args.max_age_hours,
                                 deep=args.deep, as_json=args.json)
        if args.command == "list":
            return command_list(config, args.project)
        if args.command == "restore":
            return command_restore(config, args.project, Path(args.dest),
                                   snapshot=args.snapshot, force=args.force)
    except (BackupError, OSError, ValueError, TypeError, AttributeError) as exc:
        busy = isinstance(exc, AlreadyRunning)
        message = f"{'BUSY' if busy else 'ERROR'} {exc}"
        if args.command == "run" and (log is None or not log_line(log, message)):
            local_data = Path(os.environ.get("LOCALAPPDATA") or Path.home())
            log_line(local_data / "AI-Hub" / "backup-errors.log", message)
        print(message, file=sys.stderr)
        return 2 if busy else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
