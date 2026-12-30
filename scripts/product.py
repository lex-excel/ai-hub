"""Локальные пакеты кода. Без сетевых запросов, Git и исполнения кода пакета."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from secret_scan import find_secrets

ROOT = Path(__file__).resolve().parents[1]
STATE = "artifacts/product-installed.json"
INDEX = "product-manifest.json"
# Explicit portable standalone panel paths only. Do not broaden to all integrations,
# runtime caches, user data or snapshots; existing DLP and symlink checks still apply.
RETIRED_HARNESS_PANEL_DIRS = frozenset({"balances-panel", "attention-panel", "rightbar-autoshow"})
PRODUCT_DOC_FILES = frozenset({"docs/ROLE_EXECUTION.md", "docs/PRODUCT_GOALS.md", "docs/GOALS.md"})
WEB_PANEL_PRODUCT_FILES = frozenset("integrations/web-panel/" + name for name in (
    "panel.js", "coordination.js", "entry.jsx", "build.mjs", "package.json", "server.py", "style.css", "provenance.json",
    "coordination_reader.py", "role-state.ts", "role_signal.py", "role_execution.py", "specialists.py", "backup_run.py", "signal_io.py",
    "rules-allowlist.json", "launch.py", "install-windows-autostart.py",
    "docs/DETAIL.md", "docs/rules-check.mjs", "docs/rules-sources.json",
    "public/app.js", "public/index.html", "public/style.css", "public/favicon.svg",
))



def checked(root, name):
    p = root / name
    if p.resolve() != p or p.is_symlink():
        raise ValueError(f"Ссылки не поддерживаются: {name}")
    return p


def allowed(root):
    data = json.loads(checked(root, "config/product-files.json").read_text(encoding="utf-8"))
    names = data["files"]
    if (data["schema"] != 1 or not isinstance(names, list) or not names
            or not all(isinstance(name, str) and name for name in names)
            or len({s.casefold() for s in names}) != len(names)):
        raise ValueError("Некорректный список поставки")
    for name in names:
        if find_secrets(name):
            raise ValueError("Список поставки содержит признак секрета в имени файла")
        parts = name.casefold().split("/")
        if len(parts) >= 3 and parts[0] == "plugins" and parts[1] in RETIRED_HARNESS_PANEL_DIRS:
            raise ValueError("Retired Harness panel plugin is not transferable")
        if name in WEB_PANEL_PRODUCT_FILES or name in PRODUCT_DOC_FILES:
            continue
        if not re.fullmatch(r"(tools|plugins|harness/desktop|scripts)/([a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+", name):
            raise ValueError(f"Недопустимый путь: {name}")
        p = Path(name)
        if p.name.startswith(".") or p.suffix not in {
                ".py", ".js", ".cmd", ".sh", ".ps1", ".vbs", ".json", ".yaml", ".yml", ".svg"}:
            raise ValueError(f"Недопустимый файл: {name}")
    return names


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(content):
    return (json.dumps(content, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def guard_text(name, text):
    if find_secrets(text):
        raise ValueError(f"Проверьте секреты: {name}")
    if re.search(r"(?i)(?:[a-z]:[\\/]+users[\\/]+[^%<>\\/]+|"
                 r"[\w.+-]+@[\w-]+\.[a-z]{2,}\b)", text):
        raise ValueError(f"Проверьте личные данные: {name}")


def package_version(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+(?:\.\d+){0,2}", value):
        raise ValueError("Некорректная версия пакета")
    return value


def export(root, out):
    files = {}
    for name in allowed(root):
        data = checked(root, name).read_bytes()
        text = data.decode("utf-8-sig")
        guard_text(name, text)
        files[name] = data
    manifest = {"schema": 1, "version": package_version(checked(root, "VERSION").read_text(encoding="utf-8").strip()),
                "files": {n: digest(v) for n, v in files.items()}}
    out.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    (out / INDEX).write_bytes(encode(manifest))
    return manifest


def replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temp = Path(tmp.name)
            tmp.write(data)
        if path.exists():
            temp.chmod(path.stat().st_mode)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def update(root, package, apply=False):
    names = allowed(root)
    state = checked(root, STATE)
    prior = state.read_bytes() if state.exists() else None
    installed = json.loads(prior.decode("utf-8")) if prior is not None else {"files": {}}
    previous = installed["files"]
    manifest = json.loads(checked(package, INDEX).read_text(encoding="utf-8"))
    package_version(manifest["version"])
    if manifest["schema"] != 1 or set(manifest["files"]) != set(names):
        raise ValueError("Состав пакета отличается от локального списка поставки")
    changes = []
    for name in names:
        data = checked(package, name).read_bytes()
        if digest(data) != manifest["files"][name]:
            raise ValueError(f"Ошибка SHA-256: {name}")
        guard_text(name, data.decode("utf-8-sig"))
        path = checked(root, name)
        old = path.read_bytes() if path.exists() else None
        if old == data:
            continue
        if old is not None and digest(old) != previous.get(name):
            raise ValueError(f"Конфликт с локальной версией: {name}")
        if old is None and name in previous:
            raise ValueError(f"Файл удалён локально: {name}")
        changes.append((path, old, data))
    if apply and (changes or installed.get("version") != manifest["version"] or previous != manifest["files"]):
        history = installed.get("history", [])
        if not isinstance(history, list):
            raise ValueError("Повреждён локальный журнал пакетов")
        history.append({"at": datetime.now(timezone.utc).isoformat(), "from": installed.get("version"),
                        "to": manifest["version"], "manifest_sha256": digest(encode(manifest)),
                        "changed": [p.relative_to(root).as_posix() for p, _, _ in changes]})
        written = []
        try:
            for path, old, data in changes:
                if (path.read_bytes() if path.exists() else None) != old:
                    raise ValueError(f"Файл изменился: {path}")
                replace(path, data)
                written.append((path, old, data))
            if (state.read_bytes() if state.exists() else None) != prior:
                raise ValueError("Параллельно изменился журнал пакетов")
            replace(state, encode({"schema": 1, "version": manifest["version"],
                                   "files": manifest["files"], "history": history}))
        except Exception:
            for path, old, installed_data in reversed(written):
                if not path.exists() or path.read_bytes() != installed_data:
                    continue  # Не затираем изменения, сделанные после установки файла.
                if old is None:
                    path.unlink()
                else:
                    replace(path, old)
            raise
    return {"version": manifest["version"], "files": [p.relative_to(root).as_posix() for p, _, _ in changes]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "plan", "apply"))
    parser.add_argument("name", help="имя локального пакета в artifacts/product/")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", args.name):
        parser.error("Некорректное имя пакета")
    try:
        package = checked(ROOT, "artifacts/product/" + args.name)
        if args.action == "export":
            result = export(ROOT, package)
        else:
            result = update(ROOT, package, args.action == "apply")
            for path in result["files"]:
                print(path)
        print(args.action, result["version"], len(result["files"]))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
