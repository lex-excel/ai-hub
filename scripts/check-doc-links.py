#!/usr/bin/env python3
"""Check repository-local paths in maintained Markdown without network access."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(?:<([^>]+)>|([^\s)]+))")
DEFINITION = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*(?:<([^>]+)>|([^\s]+))")
EXCLUDED = ("integrations/habblaud/app/", "archive/", "tasks/T-", "plans/P-")


def destinations(text: str):
    open_fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if match:
            token = match[1]
            if open_fence is None:
                open_fence = token
            elif token[0] == open_fence[0] and len(token) >= len(open_fence) and not line[match.end():].strip():
                open_fence = None
            continue
        if open_fence:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for item in list(LINK.finditer(line)) + list(DEFINITION.finditer(line)):
            href = item[1] or item[2]
            if href.startswith(("#", "//")) or re.match(r"^[\w+.-]+:", href):
                continue
            value = unquote(href.split("#", 1)[0].split("?", 1)[0])
            if value:
                yield number, value


def main():
    raw = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.md"], cwd=ROOT)
    files = sorted({name for name in raw.decode("utf-8").split("\0") if name and not name.startswith(EXCLUDED)})
    bad = []
    for rel in files:
        path = ROOT / rel
        if not path.is_file():
            continue  # Staged deletion and the working tree need not match.
        for number, link in destinations(path.read_text(encoding="utf-8-sig")):
            candidate = ((ROOT / link.lstrip("/")) if link.startswith("/") else (path.parent / link)).resolve()
            if not candidate.is_relative_to(ROOT) or not candidate.exists():
                bad.append(f"{rel}:{number}: {link}")
    for line in bad:
        print(line)
    print(f"Markdown: {len(files)} files, {len(bad)} missing or out-of-tree links")
    return int(bool(bad))


if __name__ == "__main__":
    raise SystemExit(main())
