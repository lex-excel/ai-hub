#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сверка живого профиля DeepSeek Harness с эталоном ``harness/desktop`` (T-0230).

Возможности:

* ``merge`` — дополнить живой ``package.json`` недостающими зависимостями и
  элементами ``dsh.profile.bundles`` из эталона. Существующие и личные записи
  не удаляются и не перезаписываются; перед записью делается резервная копия,
  запись атомарная, без изменений файл не переписывается.
* ``check`` — показать недостающие зависимости/бандлы и расхождения файлов
  всех подключённых локальных плагинов (``plugins/<имя>`` против
  ``local-plugins/<имя>``, без ``node_modules`` и ``cordis.patch.yml``).
* ``verify`` — проверить установку: наличие зависимостей и бандлов эталона и
  каталогов ``node_modules/@local/<имя>``.
* ``export`` — снять живой профиль в ``config/harness/<profile>`` и записать
  ``_export.json`` с недостающими зависимостями/бандлами и расхождениями всех
  подключённых плагинов.

Модуль использует только стандартную библиотеку и общие примитивы ``hubio``.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import hubio  # noqa: E402

HUB = Path(os.environ.get("AI_HUB_ROOT") or HERE.parent)
REFERENCE_REL = Path("harness") / "desktop" / "package.json"
PROFILE_FILES = ("package.json", "cordis.yml", "cordis.patch.yml",
                 "pnpm-workspace.yaml", "pnpm-lock.yaml")
PLUGIN_EXCLUDED_DIRS = {"node_modules"}
PLUGIN_IGNORED_FILES = {"cordis.patch.yml"}
# T-0342: explicitly retired embedded panel packages; unrelated local plugins stay untouched.
RETIRED_PANEL_PACKAGES = frozenset({"@local/dsh-balances-panel", "@local/dsh-attention-panel", "@local/dsh-rightbar-autoshow"})


class ProfileError(ValueError):
    """Ошибка чтения или структуры профиля/эталона."""


def dsh_home_default() -> Path:
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def reference_path_default() -> Path:
    return HUB / REFERENCE_REL


def load_profile(path, label: str = "профиль") -> dict:
    """Прочитать JSON-объект; явная ошибка на отсутствие и битый JSON."""
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ProfileError(f"{label} не найден: {path}") from None
    except OSError as error:
        raise ProfileError(f"{label} не читается: {path}: {error}") from None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ProfileError(
            f"{label}: некорректный JSON в {path} "
            f"(строка {error.lineno}, столбец {error.colno}): {error.msg}"
        ) from None
    if not isinstance(data, dict):
        raise ProfileError(f"{label}: ожидался JSON-объект в {path}")
    return data


def _dependencies(data: dict, label: str) -> dict:
    deps = data.get("dependencies", {})
    if deps is None:
        return {}
    if not isinstance(deps, dict):
        raise ProfileError(f"{label}: dependencies должен быть объектом")
    return deps


def _bundles(data: dict, label: str) -> list:
    dsh = data.get("dsh")
    if dsh is None:
        return []
    if not isinstance(dsh, dict):
        raise ProfileError(f"{label}: dsh должен быть объектом")
    profile = dsh.get("profile")
    if profile is None:
        return []
    if not isinstance(profile, dict):
        raise ProfileError(f"{label}: dsh.profile должен быть объектом")
    bundles = profile.get("bundles", [])
    if bundles is None:
        return []
    if not isinstance(bundles, list) or any(not isinstance(item, str) for item in bundles):
        raise ProfileError(f"{label}: dsh.profile.bundles должен быть списком строк")
    return bundles


def composition_difference(live: dict, reference: dict) -> dict:
    """Чего не хватает живому профилю относительно эталона и что у него лишнее."""
    live_deps = _dependencies(live, "живой профиль")
    ref_deps = _dependencies(reference, "эталон")
    live_bundles = _bundles(live, "живой профиль")
    ref_bundles = _bundles(reference, "эталон")
    if RETIRED_PANEL_PACKAGES.intersection(ref_deps) or RETIRED_PANEL_PACKAGES.intersection(ref_bundles):
        raise ProfileError("Эталон содержит выведенные из эксплуатации плагины панели")
    live_bundle_set = set(live_bundles)
    ref_bundle_set = set(ref_bundles)
    return {
        "missing_dependencies": {
            name: value for name, value in ref_deps.items() if name not in live_deps
        },
        "missing_bundles": [name for name in ref_bundles if name not in live_bundle_set],
        "retired_dependencies": sorted(RETIRED_PANEL_PACKAGES.intersection(live_deps)),
        "retired_bundles": [name for name in live_bundles if name in RETIRED_PANEL_PACKAGES],
        "extra_dependencies": sorted(name for name in live_deps if name not in ref_deps and name not in RETIRED_PANEL_PACKAGES),
        "extra_bundles": [name for name in live_bundles if name not in ref_bundle_set and name not in RETIRED_PANEL_PACKAGES],
    }


def _plugin_dir_name(package: str, link) -> str:
    """Имя каталога плагина: из link:.../<имя>, иначе из имени пакета."""
    if isinstance(link, str) and link.startswith("link:"):
        target = link[5:].replace("\\", "/").rstrip("/")
        name = target.rsplit("/", 1)[-1]
        if name and name not in (".", ".."):
            return name
    name = package.split("/", 1)[1] if "/" in package else package
    if name.startswith("dsh-"):
        name = name[4:]
    return name


def connected_plugins(profile: dict) -> list:
    """Подключённые локальные плагины: зависимости @local/* живого профиля."""
    deps = _dependencies(profile, "живой профиль")
    result = []
    for package, link in deps.items():
        if not isinstance(package, str) or not package.startswith("@local/"):
            continue
        result.append({
            "package": package,
            "name": _plugin_dir_name(package, link),
            "link": link,
        })
    return result


def _sha256(path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _plugin_files(root: Path) -> dict:
    """Файлы каталога плагина без node_modules и cordis.patch.yml."""
    files = {}
    if not root.is_dir():
        return files
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in PLUGIN_EXCLUDED_DIRS)
        for name in sorted(filenames):
            if name in PLUGIN_IGNORED_FILES:
                continue
            path = Path(dirpath) / name
            files[path.relative_to(root).as_posix()] = path
    return files


def compare_plugin_dirs(source, live) -> dict:
    """Сравнить файлы исходника и живой копии плагина по SHA-256."""
    source = Path(source)
    live = Path(live)
    if not source.is_dir():
        return {"state": "skipped", "differences": []}
    if not live.is_dir():
        return {"state": "missing", "differences": ["missing-live"]}
    source_files = _plugin_files(source)
    live_files = _plugin_files(live)
    differences = []
    for rel in sorted(set(source_files) | set(live_files)):
        if rel not in live_files:
            differences.append(f"only-hub {rel}")
        elif rel not in source_files:
            differences.append(f"only-live {rel}")
        elif _sha256(source_files[rel]) != _sha256(live_files[rel]):
            differences.append(f"diff {rel}")
    return {"state": "diff" if differences else "match", "differences": differences}


def compare_profile(live_path, reference_path=None, plugins_root=None, dsh_home=None) -> dict:
    """Сравнить живой профиль с эталоном и файлы подключённых локальных плагинов."""
    live_path = Path(live_path)
    reference_path = Path(reference_path) if reference_path else reference_path_default()
    plugins_root = Path(plugins_root) if plugins_root else HUB / "plugins"
    dsh_home = Path(dsh_home) if dsh_home else dsh_home_default()
    live = load_profile(live_path, "живой профиль")
    reference = load_profile(reference_path, "эталон")
    diff = composition_difference(live, reference)
    reference_deps = _dependencies(reference, "эталон")
    plugins = []
    for entry in connected_plugins(live):
        source = plugins_root / entry["name"]
        plugin_live = dsh_home / "local-plugins" / entry["name"]
        state = compare_plugin_dirs(source, plugin_live)
        plugins.append({
            **entry,
            "in_reference": entry["package"] in reference_deps,
            "source": str(source),
            "live": str(plugin_live),
            "state": state["state"],
            "differences": state["differences"],
        })
    problem_plugins = [
        plugin for plugin in plugins
        if plugin["in_reference"] and plugin["state"] in ("diff", "missing")
    ]
    ok = not diff["missing_dependencies"] and not diff["missing_bundles"] and not problem_plugins and not diff["retired_dependencies"] and not diff["retired_bundles"]
    return {
        "ok": ok,
        "live": str(live_path),
        "reference": str(reference_path),
        "dshHome": str(dsh_home),
        "missing_dependencies": diff["missing_dependencies"],
        "missing_bundles": diff["missing_bundles"],
        "retired_dependencies": diff["retired_dependencies"],
        "retired_bundles": diff["retired_bundles"],
        "extra_dependencies": diff["extra_dependencies"],
        "extra_bundles": diff["extra_bundles"],
        "plugins": plugins,
        "plugin_differences": problem_plugins,
    }


def _unique_backup_path(live_path: Path) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = live_path.with_name(f"{live_path.name}.bak-{stamp}")
    counter = 1
    while backup.exists():
        backup = live_path.with_name(f"{live_path.name}.bak-{stamp}-{counter}")
        counter += 1
    return backup


def merge_profile(live_path, reference_path=None) -> dict:
    """Дополнить профиль эталоном; удалить только явно снятые интеграции панели."""
    live_path = Path(live_path)
    reference_path = Path(reference_path) if reference_path else reference_path_default()
    live = load_profile(live_path, "живой профиль")
    reference = load_profile(reference_path, "эталон")
    diff = composition_difference(live, reference)
    added_deps = diff["missing_dependencies"]
    added_bundles = diff["missing_bundles"]
    removed_deps = diff["retired_dependencies"]
    removed_bundles = diff["retired_bundles"]
    if not added_deps and not added_bundles and not removed_deps and not removed_bundles:
        return {
            "changed": False,
            "path": str(live_path),
            "backup": None,
            "added_dependencies": {},
            "added_bundles": [],
            "removed_dependencies": [],
            "removed_bundles": [],
        }
    if added_deps:
        if live.get("dependencies") is None:
            live["dependencies"] = {}
        live["dependencies"].update(added_deps)
    if added_bundles:
        if live.get("dsh") is None:
            live["dsh"] = {}
        if live["dsh"].get("profile") is None:
            live["dsh"]["profile"] = {}
        if live["dsh"]["profile"].get("bundles") is None:
            live["dsh"]["profile"]["bundles"] = []
        live["dsh"]["profile"]["bundles"].extend(added_bundles)
    for name in removed_deps:
        live["dependencies"].pop(name, None)
    if removed_bundles:
        live["dsh"]["profile"]["bundles"] = [name for name in live["dsh"]["profile"]["bundles"] if name not in RETIRED_PANEL_PACKAGES]
    backup = _unique_backup_path(live_path)
    shutil.copy2(live_path, backup)
    text = json.dumps(live, ensure_ascii=False, indent=2) + "\n"
    hubio.write_text_atomic(live_path, text)
    return {
        "changed": True,
        "path": str(live_path),
        "backup": str(backup),
        "added_dependencies": added_deps,
        "added_bundles": added_bundles,
        "removed_dependencies": removed_deps,
        "removed_bundles": removed_bundles,
    }


def verify_profile(live_path, reference_path=None, dsh_home=None) -> dict:
    """Проверить состав профиля и каталоги node_modules/@local после установки."""
    live_path = Path(live_path)
    reference_path = Path(reference_path) if reference_path else reference_path_default()
    dsh_home = Path(dsh_home) if dsh_home else dsh_home_default()
    del dsh_home  # путь профиля берётся из live_path; параметр оставлен для единого API
    live = load_profile(live_path, "живой профиль")
    reference = load_profile(reference_path, "эталон")
    diff = composition_difference(live, reference)
    node_modules = live_path.parent / "node_modules"
    missing_node_modules = []
    for package in sorted(_dependencies(reference, "эталон")):
        if not package.startswith("@local/"):
            continue
        scope, _, name = package.partition("/")
        if not name:
            continue
        if not (node_modules / scope / name).is_dir():
            missing_node_modules.append(package)
    lock = live_path.parent / "pnpm-lock.yaml"
    retired_lock_entries = sorted(name for name in RETIRED_PANEL_PACKAGES if lock.is_file() and name in lock.read_text(encoding="utf-8-sig"))
    retired_node_modules = sorted(name for name in RETIRED_PANEL_PACKAGES if os.path.lexists(node_modules / name))
    ok = (not diff["missing_dependencies"] and not diff["missing_bundles"]
          and not missing_node_modules and not diff["retired_dependencies"] and not diff["retired_bundles"]
          and not retired_lock_entries and not retired_node_modules)
    return {
        "ok": ok,
        "live": str(live_path),
        "reference": str(reference_path),
        "node_modules": str(node_modules),
        "missing_dependencies": diff["missing_dependencies"],
        "missing_bundles": diff["missing_bundles"],
        "missing_node_modules": missing_node_modules,
        "retired_lock_entries": retired_lock_entries,
        "retired_node_modules": retired_node_modules,
        "retired_dependencies": diff["retired_dependencies"],
        "retired_bundles": diff["retired_bundles"],
    }


def export_profile(profile: str = "desktop", dsh_home=None, target=None,
                   reference_path=None, plugins_root=None) -> dict:
    """Скопировать живой профиль в config/harness/<profile> и записать _export.json."""
    dsh_home = Path(dsh_home) if dsh_home else dsh_home_default()
    source = dsh_home / "profiles" / profile
    if not source.is_dir():
        raise ProfileError(f"живой профиль не найден: {source}")
    comparison = compare_profile(source / "package.json", reference_path, plugins_root, dsh_home)
    lock = source / "pnpm-lock.yaml"
    if comparison["retired_dependencies"] or comparison["retired_bundles"] or (lock.is_file() and any(name in lock.read_text(encoding="utf-8-sig") for name in RETIRED_PANEL_PACKAGES)):
        raise ProfileError("Сначала удалите снятые интеграции из живого package.json и pnpm-lock.yaml (merge, затем штатная установка).")
    target = Path(target) if target else HUB / "config" / "harness" / profile
    target.mkdir(parents=True, exist_ok=True)
    files = []
    for name in PROFILE_FILES:
        source_file = source / name
        if not source_file.is_file():
            continue
        shutil.copy2(source_file, target / name)
        files.append({"name": name, "sha256": _sha256(source_file)})
    meta = {
        "exportedAt": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "profile": profile,
        "source": str(source),
        "dshHome": str(dsh_home),
        "files": files,
        "missingDependencies": comparison["missing_dependencies"],
        "missingBundles": comparison["missing_bundles"],
        "extraDependencies": comparison["extra_dependencies"],
        "extraBundles": comparison["extra_bundles"],
        "plugins": comparison["plugins"],
        "note": "Live profile is authoritative. Re-run this export after changing the profile.",
    }
    hubio.write_json_atomic(target / "_export.json", meta)
    return meta


def _live_path(args) -> Path:
    if getattr(args, "live", None):
        return Path(args.live)
    return Path(args.dsh_home) / "profiles" / args.profile / "package.json"


def _print_composition(result: dict, *, show_extra: bool = False) -> None:
    for name in result.get("retired_dependencies", []):
        print(f"  - устаревшая зависимость: {name}")
    for name in result.get("retired_bundles", []):
        print(f"  - устаревший бандл: {name}")
    missing_deps = result.get("missing_dependencies") or {}
    missing_bundles = result.get("missing_bundles") or []
    print(f"Недостающие зависимости: {len(missing_deps)}")
    for name, value in missing_deps.items():
        print(f"  - {name} = {value}")
    print(f"Недостающие бандлы: {len(missing_bundles)}")
    for name in missing_bundles:
        print(f"  - {name}")
    if show_extra:
        extra_deps = result.get("extra_dependencies") or []
        extra_bundles = result.get("extra_bundles") or []
        print(f"Личные/лишние зависимости (не ошибка): {len(extra_deps)}")
        for name in extra_deps:
            print(f"  ~ {name}")
        print(f"Личные/лишние бандлы (не ошибка): {len(extra_bundles)}")
        for name in extra_bundles:
            print(f"  ~ {name}")


def main(argv=None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--profile", default="desktop", help="имя профиля DSH")
    common.add_argument("--live", default=None, help="путь к живому package.json")
    common.add_argument("--reference", default=str(reference_path_default()),
                        help="путь к эталону harness/desktop/package.json")
    common.add_argument("--dsh-home", default=str(dsh_home_default()),
                        help="каталог .dsh (по умолчанию %USERPROFILE%/.dsh)")
    common.add_argument("--plugins", default=str(HUB / "plugins"),
                        help="каталог исходников плагинов")

    parser = argparse.ArgumentParser(description="Сверка живого профиля DSH с эталоном harness/desktop")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("merge", parents=[common], help="дополнить package.json недостающими записями эталона")
    sub.add_parser("check", parents=[common], help="показать недостающее и расхождения плагинов")
    sub.add_parser("verify", parents=[common], help="проверить установку профиля и node_modules/@local")
    export = sub.add_parser("export", parents=[common], help="снять живой профиль в config/harness/<profile>")
    export.add_argument("--target", default=None, help="каталог выгрузки (по умолчанию config/harness/<profile>)")
    args = parser.parse_args(argv)

    try:
        if args.command == "merge":
            result = merge_profile(_live_path(args), args.reference)
            if not result["changed"]:
                print(f"Профиль уже содержит зависимости и бандлы эталона: {result['path']}")
                return 0
            print(f"Профиль дополнен: {result['path']}")
            for name, value in result["added_dependencies"].items():
                print(f"  + dependency {name} = {value}")
            for name in result["added_bundles"]:
                print(f"  + bundle {name}")
            for name in result["removed_dependencies"]:
                print(f"  - retired dependency {name}")
            for name in result["removed_bundles"]:
                print(f"  - retired bundle {name}")
            print(f"  резервная копия: {result['backup']}")
            return 0
        if args.command == "check":
            result = compare_profile(_live_path(args), args.reference,
                                     args.plugins, args.dsh_home)
            print(f"Профиль: {result['live']}")
            print(f"Эталон: {result['reference']}")
            _print_composition(result, show_extra=True)
            print("Подключённые локальные плагины:")
            for plugin in result["plugins"]:
                if plugin["state"] == "skipped":
                    note = " (исходника нет в хабе — не ошибка)"
                elif not plugin["in_reference"]:
                    note = " (вне эталона — не ошибка)"
                else:
                    note = ""
                print(f"  {plugin['name']}: {plugin['state']}{note}")
                for difference in plugin["differences"]:
                    print(f"    {difference}")
            print("Итог: " + ("профиль и подключённые плагины соответствуют эталону"
                              if result["ok"] else "есть расхождения — см. выше"))
            return 0 if result["ok"] else 1
        if args.command == "verify":
            result = verify_profile(_live_path(args), args.reference, args.dsh_home)
            print(f"Профиль: {result['live']}")
            _print_composition(result)
            print(f"Нет каталогов node_modules/@local: {len(result['missing_node_modules'])}")
            for name in result["missing_node_modules"]:
                print(f"  - node_modules/{name}")
            for name in result["retired_lock_entries"]:
                print(f"  - устаревшая запись lock: {name}")
            for name in result["retired_node_modules"]:
                print(f"  - устаревшая ссылка node_modules: {name}")
            print("Итог: " + ("профиль установлен полностью" if result["ok"]
                              else "профиль установлен не полностью"))
            return 0 if result["ok"] else 1
        if args.command == "export":
            target = Path(args.target) if args.target else None
            meta = export_profile(args.profile, args.dsh_home, target,
                                  args.reference, args.plugins)
            print(f"Экспортирован профиль {args.profile}: {target or (HUB / 'config' / 'harness' / args.profile)}")
            print(f"Файлов профиля: {len(meta['files'])}; подключённых плагинов: {len(meta['plugins'])}")
            print(f"Недостающих зависимостей: {len(meta['missingDependencies'])}; "
                  f"бандлов: {len(meta['missingBundles'])}")
            for plugin in meta["plugins"]:
                if plugin["state"] in ("diff", "missing") and plugin["in_reference"]:
                    print(f"  плагин {plugin['name']}: {plugin['state']}")
                    for difference in plugin["differences"]:
                        print(f"    {difference}")
            return 0
    except ProfileError as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
