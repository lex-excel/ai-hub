"""Локальный резервный сборщик сигналов панели, без вызовов моделей."""
from __future__ import annotations
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
FRESH_SECONDS = 75
TIMEOUT_SECONDS = 40

def fresh(path: Path, now: dt.datetime | None = None) -> bool:
    """Локальный сборщик публикует тот же контракт; свежую публикацию не дублируем."""
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        snap = json.loads(path.read_text(encoding="utf-8-sig"))
        if snap.get("ok") is not True or not isinstance(snap.get("items"), list):
            return False
        checked = dt.datetime.fromisoformat(snap["checked_at"].replace("Z", "+00:00"))
        if checked.tzinfo is None:
            return False
        return abs((now - checked).total_seconds()) <= FRESH_SECONDS
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return False

def collect(root: Path) -> dict:
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-B", str(root/"tools/hub.py"),
         "now", "--dashboard", "--json", "--limit", "20"],
        cwd=root, capture_output=True, encoding="utf-8", timeout=TIMEOUT_SECONDS,
        check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    value = json.loads(proc.stdout)
    if not isinstance(value.get("items"), list) or not isinstance(value.get("receipts", {}), dict):
        raise ValueError("snapshot contract")
    return value

def publish(root: Path, runner=collect) -> str:
    path = root / "storage/attention.json"
    if fresh(path):
        return "FRESH_SKIP"
    started = time.monotonic()
    data = runner(root)
    # Если другой локальный запуск опубликовал результат во время чтения, оставить его.
    if fresh(path):
        return "FRESH_SKIP_AFTER_COLLECT"
    now = dt.datetime.now(dt.timezone.utc)
    snapshot = {
        "schema": 1, "ok": True, "checked_at": now.isoformat(),
        "source": "local attention_snapshot.py", "root": str(root),
        "took_ms": round((time.monotonic()-started)*1000),
        "count": len(data["items"]), "items": data["items"],
        "receipts": data.get("receipts", {}),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".attention-", suffix=".tmp", delete=False) as f:
            temp = Path(f.name)
            json.dump(snapshot, f, ensure_ascii=False, separators=(",", ":"))
        for attempt in range(3):
            if fresh(path):
                return "FRESH_SKIP_BEFORE_REPLACE"
            try:
                os.replace(temp, path)
                return "UPDATED"
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(.2)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
    raise RuntimeError("unreachable")

def main() -> int:
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print("Usage: attention_snapshot.py (publish a local snapshot; --help is read-only)")
        return 0
    try:
        result = publish(ROOT)
        if result.startswith("FRESH_SKIP"):
            return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        # Оставляем прежний снимок: предупреждение честно отразит его устаревание.
        result = "ERROR " + type(exc).__name__
    try:
        (ROOT / "storage/attention-collector.log").write_text(
            dt.datetime.now(dt.timezone.utc).isoformat() + " " + result + "\n",
            encoding="utf-8")
    except OSError:
        pass
    print(result)
    return 0 if result == "UPDATED" else 1

if __name__ == "__main__":
    raise SystemExit(main())
