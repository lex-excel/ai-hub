"""Best-effort, per-run observations for the local coordination panel."""
import json
import os
import re
import stat
from datetime import datetime, timezone
from threading import Event, Thread

RUN = re.compile(r'[A-Za-z0-9_-]{1,120}')
LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}')
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}(?:/[A-Za-z0-9][A-Za-z0-9_.:-]{0,79})?')


def _time():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def _ordinary(info):
    return not (stat.S_ISLNK(info.st_mode) or
                getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


class Observation:
    def __init__(self, root, plan, run_id):
        self.path = None
        self.fields = {}
        self.started_at = None
        self.stop_signal = None
        self.thread = None
        self.sequence = 0
        self.identity = None
        try:
            task = plan.get('task')
            if not isinstance(task, str) or not re.fullmatch(r'T-[0-9]{4,12}', task):
                return
            if not RUN.fullmatch(run_id):
                return
            self.fields = dict(task_id=task, run_id=run_id, source='delegate', confirmed_model=None)
            for key in ('part_id', 'route', 'worker', 'requested_model', 'effort'):
                value = plan.get('model' if key == 'requested_model' else key)
                if isinstance(value, str) and (MODEL if key == 'requested_model' else LABEL).fullmatch(value):
                    self.fields[key] = value
            self.path = root / 'storage' / 'coordination-events' / (run_id + '.jsonl')
        except Exception:
            self.path = None

    def emit(self, kind, *, receipt_written=None, ok=None):
        path = self.path
        if path is None or kind not in {'start', 'heartbeat', 'finish', 'error', 'blocked', 'launch_error'}:
            return
        receipt = {} if receipt_written is None else {'receipt_written': receipt_written, 'ok': ok}
        try:
            folder = path.parent
            storage_info = folder.parent.lstat()
            if not _ordinary(storage_info) or not stat.S_ISDIR(storage_info.st_mode):
                self.path = None
                return
            folder.mkdir(exist_ok=True)
            folder_info = folder.lstat()
            if not _ordinary(folder_info) or not stat.S_ISDIR(folder_info.st_mode):
                self.path = None
                return
            self.sequence += 1
            event = dict(self.fields, event_id=f"{self.fields['run_id']}:{self.sequence}",
                         kind=kind, observed_at=_time(), started_at=self.started_at, **receipt)
            line = (json.dumps(event, separators=(',', ':')) + '\n').encode('ascii')
            if self.sequence == 1:
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            else:
                info = path.lstat()
                if (not _ordinary(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or self.identity is None or not os.path.samestat(self.identity, info)):
                    return
                flags = os.O_WRONLY | os.O_APPEND
            fd = os.open(path, flags | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0), 0o600)
            try:
                info = os.fstat(fd)
                current = path.lstat()
                if (_ordinary(current) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and os.path.samestat(info, current)
                        and all(_ordinary(p.lstat()) and os.path.samestat(old, p.lstat())
                                for p, old in ((folder, folder_info), (folder.parent, storage_info)))
                        and os.write(fd, line) == len(line)):
                    self.identity = info
                else:
                    self.path = None
            finally:
                os.close(fd)
        except Exception:
            # Observation must never alter execution, accounting or the receipt.
            self.path = None

    def start(self):
        if self.path is None:
            return
        try:
            self.started_at = _time()
            self.emit('start')
            if self.path is None or self.identity is None:
                return
            self.stop_signal = Event()
            thread = Thread(target=self._heartbeat, daemon=True)
            thread.start()
            self.thread = thread
        except Exception:
            pass

    def _heartbeat(self):
        while not self.stop_signal.wait(30):
            self.emit('heartbeat')

    def stop(self):
        try:
            if self.stop_signal is not None:
                self.stop_signal.set()
            if self.thread is not None:
                self.thread.join(timeout=0.25)
                if self.thread.is_alive():
                    # A blocked observation write cannot hold up the executor.
                    self.path = None
        except Exception:
            self.path = None
