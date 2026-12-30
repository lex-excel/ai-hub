#!/usr/bin/env python3
"""Check repository-local paths in maintained Markdown without network access."""
from __future__ import annotations

from functools import lru_cache
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(?:<([^>]+)>|([^\s)]+))")
DEFINITION = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*(?:<([^>]+)>|([^\s]+))")
# Artifact snapshots are not maintained docs; release overlays are checked where they are shipped.
EXCLUDED = (".tmp/", "integrations/habblaud/app/", "archive/", "artifacts/", "tasks/T-", "plans/P-")
RELEASE_OVERLAYS = {"release/README.md", "release/CHANGELOG.md"}
WORKSPACE_DOCS = {"AGENTS.md", "BOOTSTRAP.md", "ENVIRONMENT.md", "OPERATIONS.md",
                  "PROJECTS.md", "RULES.md", "SKILLS.md", "WORK.md", "curator/tests/remotion/readme.md"}


@lru_cache(maxsize=8192)
def link_target(base: Path, link: str):
    target = (base / link).resolve()
    return target, target.exists()


def link_ok(root: Path, rel: str, link: str, workspace: Path | None = None) -> bool:
    # The release builder stages this exact source under docs/images/.
    if rel == "release/README.md" and link == "docs/images/coordination-demo.png":
        preview = (root / "release/images/coordination-demo.png").resolve()
        return preview.is_relative_to(root) and preview.is_file()
    file = root / (Path(rel).name if rel in RELEASE_OVERLAYS else rel)
    base = root if link.startswith("/") else file.parent
    target, exists = link_target(base, link.lstrip("/"))
    local = rel in WORKSPACE_DOCS or (rel.startswith("projects/") and rel.endswith("/PROJECT.md"))
    return exists and (target.is_relative_to(root) or (
        workspace is not None and local and target.is_relative_to(workspace)
    ))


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
    # The work checkout has both local entry points; portable checkouts remain repo-only.
    workspace = ROOT.parent if (ROOT / "WORK.md").is_file() and (ROOT / "PROJECTS.md").is_file() else None
    bad = []
    for rel in files:
        path = ROOT / rel
        if not path.is_file():
            continue  # Staged deletion and the working tree need not match.
        for number, link in destinations(path.read_text(encoding="utf-8-sig")):
            if not link_ok(ROOT, rel, link, workspace):
                bad.append(f"{rel}:{number}: {link}")
    for line in bad:
        print(line)
    print(f"Markdown: {len(files)} files, {len(bad)} missing or out-of-tree links")
    return int(bool(bad))


if __name__ == "__main__":
    raise SystemExit(main())
