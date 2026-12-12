"""Run the normal Habblaud entry point without creating a console on Windows."""

import os
from pathlib import Path
import subprocess
import sys
import traceback


def main() -> int:
    hub = Path(__file__).resolve().parents[1]
    entry = hub / "integrations" / "habblaud" / "start.ps1"
    powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    logs = hub / "storage" / "habblaud-home"
    logs.mkdir(parents=True, exist_ok=True)
    current_log = logs / "autostart.log"
    if current_log.exists():
        # Запущенный офис держит прошлый лог открытым: ротация может не удаться.
        # Это не повод падать — задача автозапуска должна завершаться успешно.
        try:
            current_log.replace(logs / "autostart.previous.log")
        except OSError:
            pass

    with current_log.open("wb") as log:
        try:
            # Windows PowerShell refused the repository script under RemoteSigned.
            # Apply the override only to this child process and its fixed entry point.
            result = subprocess.run(
                [
                    str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive",
                    "-ExecutionPolicy", "Bypass", "-File", str(entry),
                ],
                cwd=hub,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            log.write(traceback.format_exc().encode("utf-8"))
            return 1
        return result.returncode


if __name__ == "__main__":
    sys.exit(main())
