"""Bounded local observation files. Trusted anchor is the configured hub root."""
import os, stat, tempfile, json
from pathlib import Path
from contextlib import contextmanager, ExitStack

def checked(p, directory=False):
    s = p.lstat()
    valid = stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink == 1
    if not valid or not s.st_ino or getattr(s,'st_file_attributes',0) & 1024:
        raise OSError('not an ordinary entry')
    return s

def tree(root, path):
    root = Path(root).absolute()
    parts = path.absolute().relative_to(root).parts
    if not parts or '..' in parts: raise ValueError('invalid path')
    return [root.joinpath(*parts[:i]) for i in range(len(parts))]

def bounded(root, path, limit, tail=False):
    dirs = [(p,checked(p,True)) for p in tree(root,path)]
    before = checked(path)
    if not tail and before.st_size > limit: raise ValueError('too large')
    fd = os.open(path, os.O_RDONLY | getattr(os,'O_BINARY',0) | getattr(os,'O_NOFOLLOW',0) | getattr(os,'O_NONBLOCK',0))
    try:
        def verify():
            s=os.fstat(fd)
            if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or not os.path.samestat(s,before)
                or not os.path.samestat(s,checked(path)) or s.st_size!=before.st_size
                or s.st_mtime_ns!=before.st_mtime_ns
                or any(not os.path.samestat(checked(p,True),old) for p,old in dirs)):
                raise OSError('signal changed')
        verify()
        offset=max(0,before.st_size-limit)
        if offset:os.lseek(fd,offset,0)
        raw=os.read(fd,limit)
        verify()
        if len(raw)!=before.st_size-offset:raise ValueError('bad length')
        return raw.partition(bytes([10]))[2] if offset else raw
    finally: os.close(fd)

@contextmanager
def pinned(root,path):
    # On Windows hold each directory without FILE_SHARE_DELETE until rename completes.
    with ExitStack() as stack:
        for p in tree(root,path):
            if p == path.parent and not p.exists():p.mkdir(exist_ok=True)
            before=checked(p,True)
            if os.name=='nt':
                import ctypes as c
                from ctypes import wintypes as w
                kernel=c.WinDLL('kernel32',use_last_error=True)
                create=kernel.CreateFileW
                create.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
                create.restype=w.HANDLE
                h=create(str(p),0x80,3,None,3,0x02200000,None)
                if h in (None,c.c_void_p(-1).value):raise OSError('cannot pin')
                stack.callback(kernel.CloseHandle,w.HANDLE(h))
                data=(w.DWORD*13)()
                if not kernel.GetFileInformationByHandle(w.HANDLE(h),c.byref(data)) or data[0]&1024 or not data[0]&16 or ((data[11]<<32)|data[12])!=before.st_ino:
                    raise OSError('unsafe directory')
            if not os.path.samestat(checked(p,True),before):raise OSError('changed')
        yield

def publish(root,event):
    path=root/'storage/role-signals/model-watch.json'
    if set(event)!=set('source role execution phase started heartbeat task_id plan_id'.split()) or event['role']!='model-watch' or event['source']!='role-v1' or event['task_id'] is not None or event['plan_id'] is not None or not __import__('re').fullmatch('[a-f0-9]{32}',event['execution']):raise ValueError()
    with pinned(root,path), exclusive(path.with_suffix('.lock')):
        try: old=json.loads(bounded(root,path,1024))
        except FileNotFoundError:old=None
        if old and (old['started']>event['started'] or (old['started']==event['started'] and
            (old['execution']!=event['execution'] or old['phase'] in ('error','done') or old['heartbeat']>=event['heartbeat'] and event['phase'] not in ('done','error')))):return
        replace_event(path,event)

def replace_event(path,event):
        raw=json.dumps(event).encode()
        fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.watch-')
        with os.fdopen(fd,'wb') as f:
            identity=os.fstat(f.fileno())
            if identity.st_nlink!=1 or not os.path.samestat(identity,checked(Path(tmp))):raise OSError('unsafe temp')
            f.write(raw)
        if not os.path.samestat(identity,checked(Path(tmp))) or bounded(path.parents[2],Path(tmp),1024)!=raw:raise OSError('changed temp')
        os.replace(tmp,path)

@contextmanager
def exclusive(path):
    with path.open('xb') as lock:
        identity=os.fstat(lock.fileno())
        try:yield
        finally:
            lock.close()
            if os.path.samestat(identity,checked(path)):path.unlink()
