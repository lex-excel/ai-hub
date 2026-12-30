#!/usr/bin/env python3
"""Проверка слоёв: в Git-индексе нет личных записей, путей и секретов (T-0175).

Запуск из корня хаба:

    python scripts/check-layers.py

Код 0 — общий слой чистый; 1 — найдено личное, путь нужно снять с учёта или
обезличить.

Проверяется индекс (`git ls-files`), а не рабочее дерево: личные файлы на
устройстве остаются, в репозиторий не попадают. Кроме имён путей читается
содержимое текстовых файлов: абсолютные пути этого ПК, личные имена из списка
и значения, похожие на ключи. Образцы `*.example.*` и заглушки `<...>`
разрешены — это документация, а не данные.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent

# Пути, которых не должно быть в общем слое. Шаблоны и README остаются.
PERSONAL = [
    (re.compile(r"^tasks/T-\d{4}"), "карточка задачи"),
    (re.compile(r"^plans/P-\d{4}"), "карточка плана"),
    (re.compile(r"^plans/INDEX\.md$"), "индекс планов (генерируется)"),
    (re.compile(r"^knowledge/(facts|howto)/"), "личная запись знаний"),
    (re.compile(r"^projects/(?!_TEMPLATE/)[^/]+/"), "экземпляр проекта"),
    (re.compile(r"^(storage|backups|artifacts)/"), "служебные данные"),
    (re.compile(r"^integrations/habblaud/app/dist/"), "сборка офиса"),
    (re.compile(r"^config/(branding\.json|backup\.json|subscriptions\.yaml|budget\.yaml)$"),
     "настройка этого устройства"),
    (re.compile(r"(^|/)\.env$"), "файл .env"),
]

SECRETS = [
    (re.compile(r"(^|/)(credentials|secret)[^/]*$", re.I), "файл учётных данных"),
    (re.compile(r"\.(key|pem|p12|pfx)$", re.I), "ключ или сертификат"),
]

# Содержимое общего слоя: абсолютные пути личного диска и имена владельца.
# Заглушки вида C:\Users\<имя> и %USERPROFILE% разрешены.
CONTENT_PATHS = [
    (re.compile(r"(?<![\w<%.])[A-Za-z]:[\\/](?:Users|Projects|Backups|GoogleDrive)[\\/](?!<|%)",
                re.I),
     "абсолютный путь к личному каталогу"),
]

# Личные имена постоянных персонажей офиса и владельца: в общем слое их нет,
# персонажи обезличены. Список короткий и без вариантов склонения.
CONTENT_NAMES = [
    (re.compile(r"(?i)\b(?:алексей|алексея|алексею|алексеем|алёша|лёша|лёша)\b"), "личное имя"),
    (re.compile(r"(?i)\b(?:ирина|ирины|ирине|ирину|владик|владика|владику)\b"), "личное имя"),
    (re.compile(r"(?i)\b(?:aleks?ei|irina|vladik)\b"), "личное имя латиницей"),
]

# Значения, похожие на секреты. Ссылки на переменные (os.environ/...), пустые
# значения и заглушки <...> не считаются.
CONTENT_SECRETS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "приватный ключ"),
    (re.compile(r"\b(?:sk|pk|rk)-(?:live|test|proj)?-?[A-Za-z0-9]{24,}\b"), "похоже на API-ключ"),
    (re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|password|secret)\b\s*[:=]\s*['\"]?"
                r"(?!os\.environ|%|<|\$)[A-Za-z0-9_\-]{20,}"), "значение ключа в файле"),
]

# Двоичные и служебные файлы не читаются: байты не текст.
SKIP_CONTENT = re.compile(
    r"\.(png|jpe?g|gif|webp|ico|svg|woff2?|ttf|otf|mp[34]|wav|zip|gz|7z|pdf|docx?|xlsx?|"
    r"pptx?|bundle|db|sqlite3?|pyc|class|jar|exe|dll)$", re.I)

MAX_CONTENT_BYTES = 512 * 1024

# Свой файл не сканируется: в нём лежит список запрещённых имён — это правило,
# а не данные. Всё остальное содержимое проверяется.
SELF = "scripts/check-layers.py"

# Exact public scanner source is code, not a stored credential. Skip filename
# similarity only; all content checks below still apply.
PUBLIC_SCANNER_SOURCE = "tools/secret_scan.py"


def secret_path_problem(rel: str) -> str | None:
    if rel == PUBLIC_SCANNER_SOURCE:
        return None
    for pattern, label in SECRETS:
        if pattern.search(rel):
            return label
    return None


def tracked_files(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-files", "-z"],
        cwd=root, capture_output=True,
    )
    if result.returncode != 0:
        sys.exit(f"git ls-files не отработал в {root}: "
                 f"{result.stderr.decode('utf-8', 'replace').strip()}")
    return [p for p in result.stdout.decode("utf-8", "replace").split("\0") if p]


def content_problems(path: Path) -> list[str]:
    """Первая находка по каждому правилу: строка и причина."""
    try:
        data = path.read_bytes()
    except OSError:
        return []
    if b"\0" in data[:4096] or len(data) > MAX_CONTENT_BYTES:
        return []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        for pattern, label in CONTENT_PATHS + CONTENT_NAMES + CONTENT_SECRETS:
            if label in seen or not pattern.search(line):
                continue
            seen.add(label)
            found.append(f"{label} (строка {number})")
    return found


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    files = tracked_files(HUB)
    problems: list[str] = []
    for rel in files:
        for pattern, label in PERSONAL:
            if pattern.search(rel):
                problems.append(f"{rel}: {label} в общем слое")
                break
        label = secret_path_problem(rel)
        if label:
            problems.append(f"{rel}: {label} в индексе")
        if rel == SELF or SKIP_CONTENT.search(rel) or rel.startswith(".git/"):
            continue
        for note in content_problems(HUB / rel):
            problems.append(f"{rel}: {note}")
    if problems:
        print("Общий слой содержит личные данные:")
        for line in problems[:40]:
            print(f"  !! {line}")
        if len(problems) > 40:
            print(f"  ... ещё {len(problems) - 40}")
        print(f"\nИтог: {len(problems)} находк(и) нужно снять с учёта или обезличить.")
        return 1
    print(f"Общий слой чистый: {len(files)} файлов в индексе, личных записей, "
          f"путей и секретов нет.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
