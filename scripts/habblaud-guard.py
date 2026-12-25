"""Сторож домашнего офиса Habblaud.

Запускается заданием Windows «AI-Hub Habblaud guard» при входе и каждые
3 минуты. Проверяет HTTP, при недоступности поднимает офис через его штатное
задание, а зависший процесс перезапускает только после трёх провалов подряд и
только если на 4949 действительно слушает наш node (чужой слушатель не
трогается). Состояние — storage/habblaud-home/guard.json.

Запуск:
    pythonw -B scripts/habblaud-guard.py
    python  -B scripts/habblaud-guard.py --check   # только отчёт, без действий
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Iterable

HUB = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:4949/api/health"
PORT = 4949
VPN_PORT = 10809
OFFICE_TASK = "AI-Hub Habblaud"
STATE_FILE = HUB / "storage" / "habblaud-home" / "guard.json"
NET_STATE_FILE = HUB / "storage" / "habblaud-home" / "office-net.json"
RESTART_AFTER_FAILURES = 3
READY_TIMEOUT_SECONDS = 90
READY_RETRY_SECONDS = 60
PROBE_TIMEOUT_SECONDS = 3.0
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# ---------------------------------------------------------------- наблюдение

def http_healthy(url: str = URL, timeout: float = PROBE_TIMEOUT_SECONDS) -> bool:
    """Офис жив, если /api/health ответил 200 и JSON."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as response:
            if response.status != 200:
                return False
            body = response.read(64 * 1024)
    except (urllib.error.URLError, OSError, ValueError):
        return False
    try:
        payload = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(payload, dict)


def parse_netstat(text: str, port: int = PORT) -> list[int]:
    """PID процессов в состоянии LISTENING на нужном порту."""
    pids: list[int] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        if parts[3].upper() != "LISTENING":
            continue
        local = parts[1]
        if not local.rsplit(":", 1)[-1] == str(port):
            continue
        try:
            pid = int(parts[4])
        except ValueError:
            continue
        if pid and pid not in pids:
            pids.append(pid)
    return pids


def listening_pids(port: int = PORT) -> list[int]:
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            encoding="oem",
            errors="replace",
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_netstat(result.stdout, port)


def image_name(pid: int) -> str:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="oem",
            errors="replace",
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in result.stdout.splitlines():
        cells = [cell.strip('" ') for cell in line.split('","')]
        if len(cells) >= 2 and cells[1].isdigit() and int(cells[1]) == pid:
            return cells[0].strip('"').lower()
    return ""


def office_pids(pids: Iterable[int]) -> list[int]:
    """Только процессы node: чужой слушатель на порту не трогаем."""
    return [pid for pid in pids if image_name(pid) == "node.exe"]


def decide(healthy: bool, listening: list[int], office: list[int], streak: int) -> str:
    """Чистое решение сторожа: none | start | wait | restart | blocked."""
    if healthy:
        return "none"
    if not listening:
        return "start"
    if not office:
        return "blocked"
    return "restart" if streak >= RESTART_AFTER_FAILURES - 1 else "wait"


def proxy_restart_needed(vpn_on: bool, net: dict) -> bool:
    """Офис жив, но запущен с другим состоянием прокси Happ, чем сейчас.

    До включения Happ офис поднимается без прокси, и OpenAI отвечает
    unsupported_country_region_territory, пока офис не перезапустят. Обратная
    ситуация хуже: Happ выключили после запуска офиса, а процесс сохранил
    HTTP(S)_PROXY на 127.0.0.1:10809 — тогда все внешние fetch падают с
    ECONNREFUSED, и DeepSeek API показывает «нет связи» (T-0310). Перезапуск
    один: следующий start.ps1 запишет фактическое состояние порта, поэтому
    цикла не будет. Если маркера нет (офис поднят старой версией скрипта) или
    в нём не логическое значение, ничего не делаем.
    """
    saved = net.get("proxy")
    return isinstance(saved, bool) and saved != bool(vpn_on)


def read_net_state(path: Path = NET_STATE_FILE) -> dict:
    """Маркер сети, который пишет start.ps1 при запуске офиса."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ------------------------------------------------------------------- действия

def run_quiet(args: list[str], timeout: int = 60) -> int:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="oem",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return 1
    return result.returncode


def stop_office_task() -> None:
    run_quiet(["schtasks", "/end", "/tn", OFFICE_TASK])


def start_office_task() -> None:
    run_quiet(["schtasks", "/run", "/tn", OFFICE_TASK])


def kill_pids(pids: list[int]) -> None:
    for pid in pids:
        run_quiet(["taskkill", "/PID", str(pid), "/F", "/T"])


def wait_ready(seconds: int = READY_TIMEOUT_SECONDS) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if http_healthy(timeout=2.0):
            return True
        time.sleep(1.5)
    return False


def recover(force: bool = False) -> bool:
    """Поднять офис штатным заданием.

    force=False — сначала просто запускаем задание: если оно уже поднимает
    сервер (например, при входе), не убиваем его на полпути. Если за отведённое
    время health не ожил, задание считаем зависшим и перезапускаем.
    force=True — задание заведомо надо перезапустить (зависший процесс уже убит).
    """
    if force:
        stop_office_task()
    start_office_task()
    if wait_ready():
        return True
    stop_office_task()
    start_office_task()
    return wait_ready(READY_RETRY_SECONDS)


def write_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = STATE_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, STATE_FILE)


def read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def emit(text: str) -> None:
    """Печать без зависимости от кодовой страницы консоли и без падений на ней."""
    encoding = (getattr(sys.stdout, "encoding", None) or "utf-8")
    try:
        sys.stdout.buffer.write((text + "\n").encode(encoding, "replace"))
        sys.stdout.buffer.flush()
    except (AttributeError, ValueError):
        print(text)


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    state = read_state()
    streak = int(state.get("failure_streak") or 0)
    healthy = http_healthy()
    listening = listening_pids()
    office = office_pids(listening) if listening else []
    action = decide(healthy, listening, office, streak)

    if check_only:
        action = "none"
    elif action == "none" and proxy_restart_needed(bool(listening_pids(VPN_PORT)), read_net_state()):
        # Офис жив, но его среда не совпадает с текущим состоянием Happ.
        action = "restart-proxy"

    error = ""
    if action == "none":
        streak = 0
    elif action == "start":
        streak += 1
        if not recover():
            error = "офис не ответил после запуска задания"
        else:
            streak = 0
    elif action == "wait":
        streak += 1
    elif action in ("restart", "restart-proxy"):
        kill_pids(office)
        streak = 0
        if not recover(force=True):
            error = "офис не ответил после перезапуска" if action == "restart" else "офис не перезапустился, чтобы подхватить состояние Happ"
    elif action == "blocked":
        streak = 0
        error = "порт 4949 занят не офисом: " + ", ".join(str(pid) for pid in listening)

    alive = http_healthy() if action in ("start", "restart", "restart-proxy") else healthy
    if action in ("start", "restart", "restart-proxy") and alive:
        listening = listening_pids()
        office = office_pids(listening) if listening else []
    state = {
        "updated": now_text(),
        "healthy": alive,
        "action": action,
        "url": URL,
        "task": OFFICE_TASK,
        "listening_pids": listening,
        "office_pids": office,
        "failure_streak": streak,
        "last_error": error,
        "last_ok": now_text() if alive else str(state.get("last_ok") or ""),
    }
    write_state(state)

    if argv and "--quiet" in argv:
        pass
    else:
        # ASCII в консоли: у PowerShell и python разные кодовые страницы.
        line = f"{state['updated']} office: {'ok' if alive else 'down'} | action: {action}"
        if error:
            line += " | details: storage/habblaud-home/guard.json"
        emit(line)
    return 0 if alive else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
