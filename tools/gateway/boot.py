r"""AI Hub: подготовка процесса шлюза LiteLLM до его запуска.

Подключается scripts/gateway-start.cmd до litellm.proxy.proxy_cli и решает две
задачи, обе проверены 2026-12-07 на рабочем ПК.

1. Совместимость LiteLLM 1.108.20 с prisma-client-py 0.15.0.
   LiteLLM хранит обёртку движка в Prisma._Prisma__engine, а в prisma-client-py
   0.15.0 то же состояние лежит за свойством Prisma._engine (внутри
   _internal_engine). Без псевдонима PrismaWrapper.connect() падает с
   AttributeError: 'Prisma' object has no attribute '_Prisma__engine'; клиент
   остаётся без учёта запросов, а после переподключения к БД не восстанавливается
   (симптомы: 503 на /v1/chat/completions, httpx.ConnectError к движку Prisma).
   Псевдоним повторяет штатное свойство целиком, включая ClientNotConnectedError
   на отключённом клиенте, поэтому поведение LiteLLM не меняется.

2. Журнал причин остановки.
   uvicorn пишет "Shutting down" без причины. Обёртка Server.handle_exit
   добавляет в журнал строку с номером сигнала, чтобы graceful shutdown можно
   было отличить от программной остановки и связать с внешним событием.

3. Скрытая консоль движка Prisma на Windows.
   Шлюз запускается без консоли (DETACHED_PROCESS, gateway-task.ps1), поэтому
   каждый запуск движка Prisma (query-engine-windows.exe из
   %USERPROFILE%\.cache\prisma-python\...) получал НОВУЮ видимую консоль. Пока
   PostgreSQL недоступен, LiteLLM переподключается каждые 30 с и окно с
   "prisma" в заголовке мигало посреди экрана (жалоба владельца 2026-12-07).
   Запуск движка оборачивается один раз и получает CREATE_NO_WINDOW

   (0x08000000): консоль создаётся, но не показывается, stdin/stdout движка
   остаются прежними (свои каналы). Остальные процессы шлюза не затрагиваются.

4. Наблюдение за процессом движка Prisma на Windows.
   LiteLLM 1.108.20 определяет смерть движка через os.kill(pid, 0) (utils.py,
   PrismaClient._poll_engine_proc / _is_engine_alive). На Windows это не проба
   живости: CPython для сигнала 0 вызывает GenerateConsoleCtrlEvent(CTRL_C_EVENT)
   и/или TerminateProcess. Измерено 2026-12-07 на рабочем ПК:
   * процесс с консолью (attached): os.kill(pid, 0) доставляет Ctrl+C в консоль -
     именно это давало "shutdown: signal SIGINT (2)" сразу после вызова dsh;
   * процесс без консоли (DETACHED_PROCESS): вызов завершается
     SystemError "<built-in function kill> returned a result with an exception set"
     (внутри OSError [WinError 6]) и убивает целевой процесс с кодом 0 - движок
     Prisma умирал, health_check() получал httpx.ConnectError, старт падал.
   Поэтому на Windows наблюдатель за движком выключается (штатный waitpid и pidfd
   там всё равно недоступны, а цикл _poll_engine_proc - единственный путь), а
   проба живости _is_engine_alive заменяется на OpenProcess + WaitForSingleObject.
   Смерть движка при этом ловится штатным watchdog'ом БД (SELECT 1 ->
   attempt_db_reconnect). Site-packages не правятся.
"""

import signal
import sys

_PRISMA_ENGINE_ATTR = "_Prisma__engine"


def _log(message: str) -> None:
    print(f"[AI Hub] {message}", flush=True)


def apply_prisma_compat() -> str:
    """Сделать Prisma._Prisma__engine доступным для LiteLLM.

    Возвращает "native", если установленная prisma-client-py уже отдаёт этот
    атрибут, "aliased" после установки псевдонима и "skipped", если Prisma
    импортировать не удалось (тогда LiteLLM запустится как есть).
    """
    try:
        from prisma.client import Prisma
    except Exception as exc:  # noqa: BLE001 - шлюз должен пережить сбой пробы
        _log(f"prisma compat: skip ({exc!r})")
        return "skipped"

    if hasattr(Prisma, _PRISMA_ENGINE_ATTR):
        _log("prisma compat: native")
        return "native"

    def get_engine(self):
        return self._engine

    def set_engine(self, engine):
        self._engine = engine

    setattr(Prisma, _PRISMA_ENGINE_ATTR, property(get_engine, set_engine))
    _log("prisma compat: aliased _Prisma__engine -> _engine")
    return "aliased"


def install_shutdown_trace() -> bool:
    """Писать в журнал сигнал, по которому uvicorn начал graceful shutdown."""
    try:
        from uvicorn.server import Server
    except Exception as exc:  # noqa: BLE001 - трассировка не критична
        _log(f"shutdown trace: skip ({exc!r})")
        return False

    if getattr(Server.handle_exit, "_aihub_traced", False):
        return True

    original = Server.handle_exit

    def handle_exit(self, sig, frame):
        try:
            name = signal.Signals(sig).name
        except ValueError:
            name = str(sig)
        _log(f"shutdown: signal {name} ({sig})")
        return original(self, sig, frame)

    handle_exit._aihub_traced = True
    Server.handle_exit = handle_exit
    _log("shutdown trace: installed")
    return True


def windows_pid_alive(pid: int) -> bool:
    """Проверить живость процесса через Win32, не посылая ему сигналов.

    Замена os.kill(pid, 0), который на Windows доставляет Ctrl+C/TerminateProcess,
    а не проверяет существование процесса (см. пункт 3 в docstring).
    """
    import ctypes
    from ctypes import wintypes

    synchronize = 0x00100000
    wait_timeout = 0x102
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(synchronize, False, pid)
    if not handle:
        # ERROR_ACCESS_DENIED: процесс существует, но недоступен для SYNCHRONIZE.
        return ctypes.get_last_error() == 5
    try:
        return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
    finally:
        kernel32.CloseHandle(handle)


def apply_windows_engine_watch_compat() -> str:
    """Убрать опасный os.kill(pid, 0) из наблюдения за движком Prisma на Windows.

    Возвращает "patched" после установки обёрток, "native" на других платформах
    и "skipped", если LiteLLM импортировать не удалось (тогда шлюз работает как
    есть; на Windows это снова приведёт к падению старта - см. docstring).
    """
    if sys.platform != "win32":
        return "native"

    try:
        from litellm.proxy import utils as proxy_utils
    except Exception as exc:  # noqa: BLE001 - шлюз должен пережить сбой правки
        _log(f"windows engine watch: skip ({exc!r})")
        return "skipped"

    prisma_client = proxy_utils.PrismaClient
    if getattr(prisma_client, "_aihub_windows_watch", False):
        return "patched"

    async def _start_engine_watcher_noop(self) -> None:
        _log(
            "engine watcher: disabled on Windows "
            "(os.kill(pid, 0) is not a liveness probe); "
            "the DB health watchdog SELECT 1 covers engine death"
        )

    def _is_engine_alive(self) -> bool:
        if self._engine_pid <= 0:
            return True
        return windows_pid_alive(self._engine_pid)

    prisma_client._start_engine_watcher = _start_engine_watcher_noop
    prisma_client._is_engine_alive = _is_engine_alive
    prisma_client._aihub_windows_watch = True

    # Тот же дефект в служебной пробе prometheus-очистки: она вызывается на
    # старте и проверяет живость pid'ов из файлов многопроцессного режима.
    try:
        from litellm.proxy import prometheus_cleanup

        prometheus_cleanup._is_running = windows_pid_alive
    except Exception:  # noqa: BLE001 - проба не критична для старта
        pass

    _log("windows engine watch: patched os.kill(pid, 0) -> OpenProcess probe")
    return "patched"


_CREATE_NO_WINDOW = 0x08000000


def _looks_like_prisma_engine(executable: str) -> bool:
    """Движок Prisma или его node-обёртка (см. пункт 3 в docstring)."""
    name = executable.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    if name.startswith("query-engine") or name in ("prisma", "prisma.cmd", "prisma.exe"):
        return True
    return "prisma-python" in executable.lower()


def apply_windows_hidden_engine_spawn() -> str:
    """Не показывать консольное окно движка Prisma на Windows.

    Возвращает "patched" после подмены subprocess.Popen и "native" на других
    платформах.
    """
    if sys.platform != "win32":
        return "native"

    import os
    import subprocess

    original = subprocess.Popen
    if getattr(original, "_aihub_no_console_window", False):
        return "patched"

    class _HiddenConsolePopen(original):  # type: ignore[misc, valid-type]
        _aihub_no_console_window = True

        def __init__(self, args, *pargs, **kwargs):  # noqa: D401 - тонкая обёртка
            try:
                executable = os.fspath(args[0] if isinstance(args, (list, tuple)) else args)
            except (IndexError, TypeError):
                executable = ""
            if isinstance(executable, str) and _looks_like_prisma_engine(executable):
                kwargs["creationflags"] = int(kwargs.get("creationflags") or 0) | _CREATE_NO_WINDOW
            super().__init__(args, *pargs, **kwargs)

    subprocess.Popen = _HiddenConsolePopen  # type: ignore[assignment]
    _log("prisma engine spawn: CREATE_NO_WINDOW (console window stays hidden)")
    return "patched"


def main() -> None:
    apply_prisma_compat()
    apply_windows_hidden_engine_spawn()
    apply_windows_engine_watch_compat()
    install_shutdown_trace()


if __name__ == "__main__":
    main()
    sys.stdout.flush()
