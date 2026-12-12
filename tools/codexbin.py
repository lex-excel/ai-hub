"""Поиск исполняемого файла Codex CLI (подписка ChatGPT) без жёсткого пути.

Codex CLI приходит вместе с приложением ChatGPT и при каждом обновлении
переезжает в каталог `%LOCALAPPDATA%\\OpenAI\\Codex\\bin\\<хеш>\\codex.exe`.
Шим `%LOCALAPPDATA%\\AI-Hub\\bin\\codex.cmd` (см. knowledge/howto/
codex-cli-from-chatgpt-app.md) сам находит свежий exe. Полагаться только на
PATH нельзя: процесс, стартовавший до правки PATH (сессия DSH, ранее созданное
задание), `shutil.which("codex")` не видит, и маршрут подписки молча не
запускается — работа уходит в платный API. Поэтому порядок поиска:

  1. PATH — штатный случай (шим уже в PATH);
  2. шим AI-Hub `%LOCALAPPDATA%\\AI-Hub\\bin\\codex.cmd`;
  3. самый свежий codex.exe приложения ChatGPT.

Модуль ничего не запускает: только отвечает, чем запускать.

Использование:
    py -3 -B tools/codexbin.py            # путь и источник
    py -3 -B tools/codexbin.py --json     # все кандидаты по порядку
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

SHIM_RELATIVE = ("AI-Hub", "bin", "codex.cmd")
APP_BIN_RELATIVE = ("OpenAI", "Codex", "bin")
APP_PROGRAMS_RELATIVE = ("Programs", "Codex")


def _localappdata(value: str | Path | None = None) -> Path | None:
    if value is not None:
        return Path(value)
    env = (os.environ.get("LOCALAPPDATA") or "").strip()
    return Path(env) if env else None


def shim_path(localappdata: str | Path | None = None) -> Path | None:
    """Шим AI-Hub, который сам находит свежий codex.exe приложения."""
    base = _localappdata(localappdata)
    return base.joinpath(*SHIM_RELATIVE) if base is not None else None


def _app_exe_dirs(base: Path) -> list[Path]:
    """Каталоги, где приложение ChatGPT держит codex.exe (включая версии)."""
    roots = [base.joinpath(*APP_BIN_RELATIVE), base.joinpath(*APP_PROGRAMS_RELATIVE)]
    dirs: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        dirs.append(root)
        try:
            dirs.extend(child for child in root.iterdir() if child.is_dir())
        except OSError:
            continue
    return dirs


def newest_app_exe(localappdata: str | Path | None = None) -> Path | None:
    """Самый свежий codex.exe приложения ChatGPT (обновления меняют папку)."""
    base = _localappdata(localappdata)
    if base is None:
        return None
    newest: tuple[float, Path] | None = None
    for folder in _app_exe_dirs(base):
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.name.casefold() != "codex.exe":
                continue
            try:
                if not entry.is_file():
                    continue
                stamp = entry.stat().st_mtime
            except OSError:
                continue
            if newest is None or stamp > newest[0]:
                newest = (stamp, entry)
    return newest[1] if newest else None


def candidates(localappdata: str | Path | None = None,
               path_value: str | None = None) -> list[dict]:
    """Кандидаты в порядке приоритета: только существующие, без повторов."""
    picked = _localappdata(localappdata)
    rows: list[dict] = []

    on_path = shutil.which("codex", path=path_value)
    if on_path:
        rows.append({"path": on_path, "source": "PATH",
                     "reason": "шим или CLI в PATH текущего процесса"})

    shim = shim_path(picked)
    if shim is not None and shim.is_file():
        rows.append({"path": str(shim), "source": "shim",
                     "reason": "шим AI-Hub: работает без codex в PATH (старая сессия)"})

    exe = newest_app_exe(picked)
    if exe is not None:
        rows.append({"path": str(exe), "source": "app",
                     "reason": "свежий codex.exe из приложения ChatGPT"})

    unique: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        key = os.path.normcase(os.path.abspath(row["path"]))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def find_codex(localappdata: str | Path | None = None,
               path_value: str | None = None) -> str | None:
    """Путь к codex или None, если CLI действительно не найден."""
    rows = candidates(localappdata=localappdata, path_value=path_value)
    return rows[0]["path"] if rows else None


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = list(sys.argv[1:] if argv is None else argv)
    rows = candidates()
    if "--json" in args:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0 if rows else 1
    if not rows:
        print("codex CLI не найден: нет в PATH, нет шима AI-Hub, нет codex.exe приложения")
        return 1
    print(f"{rows[0]['path']} ({rows[0]['source']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
