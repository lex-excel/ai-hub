"""Read-only local AI-Hub dashboard. Standard library; no provider calls."""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
import time
import hashlib
import threading
import socket
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, parse_qs
from coordination_reader import read_coordination
from signal_io import checked, bounded
HOST = '127.0.0.1'
DEFAULT_PORT = 8765
BASE = Path(__file__).resolve().parent
STATIC = {'/': ('index.html','text/html; charset=utf-8'), '/index.html':('index.html','text/html; charset=utf-8'), '/app.js':('app.js','text/javascript; charset=utf-8'), '/style.css':('style.css','text/css; charset=utf-8'), '/favicon.svg':('favicon.svg','image/svg+xml')}
SNAPSHOTS = frozenset('storage/'+name+'.json' for name in ('balances','tasks','spend','economy','agents','attention','queue','projects','version','goals'))
MAX_BYTES=16*1024*1024
SENSITIVE = frozenset(('password','passwd','secret','api_key','apikey','access_token','refresh_token','authorization','client_secret','private_key','bearer_token'))
def scrub(value):
    if isinstance(value,dict):return {k:scrub(v) for k,v in value.items() if k.lower() not in SENSITIVE}
    if isinstance(value,list):return [scrub(v) for v in value]
    return value
def project_goals(value):
    """Strict, bounded owner-goal projection. No arbitrary properties or links."""
    import math
    def text(x,n): return isinstance(x,str) and 0<len(x.strip())<=len(x)<=n
    def ref(x): return isinstance(x,str) and re.fullmatch(r'[TP]-[0-9]{4,8}',x)
    def slug(x): return isinstance(x,str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',x)
    def finite(x): return type(x) in (int,float) and -10**15<=x<=10**15 and math.isfinite(x)
    def keys(x,req,opt=()):
        return isinstance(x,dict) and set(req)<=x.keys()<=set(req)|set(opt)
    def refs(x): return isinstance(x,list) and len(x)<=20 and all(ref(a) for a in x)
    if not keys(value,('schema','goals')) or type(value['schema']) is not int or value['schema']!=1 or not isinstance(value['goals'],list) or len(value['goals'])>12:raise ValueError('goals schema')
    gids=set()
    for g in value['goals']:
        if not keys(g,('id','title','project','why','deadline','updated','metrics','next','planRefs','stages','currentStage'),('refPaths','archived')) or not slug(g['id']) or g['id'] in gids or not all(text(g[k],lim) for k,lim in [('title',120),('project',120),('why',1000),('deadline',80),('updated',80)]):raise ValueError('goal')
        if 'archived' in g and type(g['archived']) is not bool:raise ValueError('archived')
        gids.add(g['id'])
        if not isinstance(g['metrics'],list) or not 1<=len(g['metrics'])<=8:raise ValueError('metrics')
        for m in g['metrics']:
            if not keys(m,('label','target','actual','unit','period'),('evidence','asOf')) or not all(text(m[k],lim) for k,lim in [('label',100),('unit',16),('period',80)]) or not finite(m['target']) or m['target']<=0:raise ValueError('metric')
            if m['actual'] is not None and (not finite(m['actual']) or m['actual']<0 or not text(m.get('evidence'),500) or not text(m.get('asOf'),80)):raise ValueError('actual needs evidence')
            if m['actual'] is None and ('evidence' in m or 'asOf' in m):raise ValueError('unmeasured actual')
        n=g['next']
        if not keys(n,('task','title','detail','when','duration')) or not ref(n['task']) or not n['task'].startswith('T-') or not all(text(n[k],lim) for k,lim in [('title',200),('detail',500),('when',80),('duration',60)]):raise ValueError('next')
        if not refs(g['planRefs']) or not all(v.startswith('P-') for v in g['planRefs']):raise ValueError('plans')
        if not isinstance(g['stages'],list) or not 1<=len(g['stages'])<=24:raise ValueError('stages')
        paths=g.get('refPaths',{})
        if not isinstance(paths,dict) or len(paths)>100:raise ValueError('ref paths')
        for id,path in paths.items():
            if not ref(id) or not isinstance(path,str) or len(path)>240 or '..' in path or not re.fullmatch(('plans/' if id.startswith('P-') else 'tasks/')+id+r'-[^/\\:]+\.md',path):raise ValueError('ref path')
        stages=set()
        for st in g['stages']:
            if not keys(st,('id','period','title','detail','refs'),('steps','completedEvidence')) or not slug(st['id']) or st['id'] in stages or not refs(st['refs']) or not all(text(st[k],lim) for k,lim in [('period',80),('title',160),('detail',500)]):raise ValueError('stage')
            stages.add(st['id'])
            if 'completedEvidence' in st:
                e=st['completedEvidence']
                if not keys(e,('date','result')) or not text(e['date'],80) or not text(e['result'],500):raise ValueError('evidence')
            steps=st.get('steps',[])
            if not isinstance(steps,list) or len(steps)>30:raise ValueError('steps')
            for step in steps:
                if not keys(step,('when','title','detail','ref')) or not all(text(step[k],lim) for k,lim in [('when',80),('title',160),('detail',500)]) or not (step['ref'] is None or ref(step['ref'])):raise ValueError('step')
        if not slug(g['currentStage']) or g['currentStage'] not in stages:raise ValueError('current stage')
    return value
def normalized(raw):
    p=raw.replace('\\','/')
    if not p or p.startswith('/') or ':' in p or '\x00' in p or len(p)>512:raise ValueError('path')
    # Reject traversal even if OS would normalize it.
    parts=p.split('/')
    if any(x in ('','.','..') or x.endswith((' ','.')) or x.startswith('.') for x in parts):raise ValueError('path')
    return '/'.join(parts)
def allowed(p, rules):
    if p in SNAPSHOTS or p in rules or p in ('VERSION','plans/INDEX.md'):return True
    parts=PurePosixPath(p).parts
    if len(parts)<2:return False
    if any(re.search(r'(?:secret|password|credentials|\.env|token)',x,re.I) for x in parts):return False
    if len(parts)==2 and parts[0] in ('tasks','plans') and re.fullmatch(r'[TP]-\d{4,}-[^/]+\.md',parts[1]):return True
    if len(parts)==3 and parts[0]=='projects' and parts[2] in ('PROJECT.md','STATE.md','DECISIONS.md'):return True
    if len(parts)==2 and parts[0]=='agents' and p.endswith('.md'):return True
    if parts[0]=='skills' and parts[-1]=='SKILL.md':return True
    if parts[0]=='knowledge' and p.endswith('.md'):return True
    return False
# The API still projects only validated observations. A revision contains local
# metadata only, hashed and never returned to clients. SMB can hide a same-size
# in-place change: a hard periodic re-read is mandatory even without a revision.
MAX_REVISION_ENTRIES=4096
OBSERVATION_FALLBACK=7.5

def _signature(path, directory=False, optional=False):
    try: info=checked(path,directory)
    except FileNotFoundError:
        if optional:return None
        raise
    return (info.st_dev,info.st_ino,info.st_mtime_ns,info.st_size,info.st_mode,info.st_nlink,
            getattr(info,'st_file_attributes',0))

def observation_revision(root, kind):
    root=Path(root)
    storage=root/'storage'
    anchor=_signature(root,True)
    storage_sig=_signature(storage,True,optional=True)
    parent=storage/('role-signals' if kind.startswith('roles') else 'coordination-events')
    before=_signature(parent,True,optional=True) if storage_sig is not None else None
    entries=[]
    if before is not None:
        with os.scandir(parent) as listing:
            for index,entry in enumerate(listing):
                if index>=MAX_REVISION_ENTRIES:raise ValueError('revision scan limit')
                # Enumeration metadata is not an authorization decision. The
                # ordinary-file checks, pinned bounded reads and link checks
                # remain in the full reader; fallback also revalidates them.
                # Windows DirEntry.stat omits device/inode/link count; use
                # lstat for the actual identity and never follow a link.
                if kind=='roles_without_dot' and entry.name.casefold().startswith('dot-work'):continue
                i=os.lstat(entry.path)
                entries.append((entry.name,i.st_mtime_ns,i.st_size,i.st_mode,i.st_dev,i.st_ino,i.st_nlink,
                                getattr(i,'st_file_attributes',0)))
        if before!=_signature(parent,True) or storage_sig[:2]!=_signature(storage,True)[:2]:
            raise OSError('revision changed during enumeration')
    other=[]
    if kind.startswith('roles'):
        for rel,is_dir in [('agents',True),('agents/office.json',False),
                           ('tasks',True),('plans',True),('storage/tasks.json',False),
                           ('config',True),('config/backup.json',False),
                           ('storage/backup-status.json',False)]:
            other.append((rel,_signature(root/rel,is_dir,optional=True)))
    if anchor[:2]!=_signature(root,True)[:2]:raise OSError('root changed')
    return hashlib.sha256(repr((anchor[:2],storage_sig[:2] if storage_sig else None,
                                before,sorted(entries),other)).encode('utf8')).digest()

def role_deadline(rows, wall_now):
    # Never serve the cached API fresh flag across an actual expiry boundary.
    deadlines=[]
    now=wall_now*1000
    for parent in rows or []:
        for row in [parent,*parent.get('capabilities',[]),*parent.get('executions',[]),*parent.get('dot_attempts',[])]:
            stamp=row.get('heartbeat')
            if type(stamp) is not int:continue
            phase=row.get('phase')
            delta=120000 if phase in ('start','heartbeat') else 86400000 if phase in ('done','error') else 0
            if row.get('freshness')=='fresh' and delta and stamp+delta<=now:return 0
            if delta and stamp+delta>now:deadlines.append((stamp+delta-now)/1000)
    return min(deadlines,default=OBSERVATION_FALLBACK)

class ObservationCache:
    """Per-server single-flight cache of an already validated public projection."""
    def __init__(self, revision, read, valid, deadline=lambda value,now:OBSERVATION_FALLBACK,
                 *, fallback=OBSERVATION_FALLBACK, monotonic=time.monotonic, wall=time.time,
                 lock_timeout=3.8):
        self.revision=revision;self.read=read;self.valid=valid;self.deadline=deadline
        self.fallback=fallback;self.monotonic=monotonic;self.wall=wall
        self.lock=threading.Lock();self.lock_timeout=lock_timeout
        self.value=None;self.rev=None;self.expires=0
    def get(self):
        if not self.lock.acquire(timeout=self.lock_timeout):return None
        try:
            try: rev=self.revision()
            except (OSError,ValueError,TypeError):rev=None
            if rev is not None and rev==self.rev and self.value is not None and self.monotonic()<self.expires:
                return self.value
            # Clear before a full scan: failure/unavailability must never
            # fall back to an earlier active observation.
            self.value=None;self.rev=None;self.expires=0
            try:value=self.read()
            except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):return None
            if not self.valid(value):return value
            if rev is not None:
                # If something changed while the reader was running, the
                # validated response may be returned once, but not reused.
                try:after=self.revision()
                except (OSError,ValueError,TypeError):after=None
                if after==rev:
                    self.value=value;self.rev=rev
                    self.expires=self.monotonic()+max(0,min(self.fallback,self.deadline(value,self.wall())))
            return value
        finally:self.lock.release()

class DotObservationBusy(Exception):
    """Coalescing deadline, not a verdict about the underlying observation."""

class DotObservationCache:
    """Short coalescing window across browser views, no stale-on-error fallback."""
    def __init__(self,read,monotonic=time.monotonic,lock_timeout=5.5,ttl=2.0):
        self.read=read; self.monotonic=monotonic; self.lock=threading.Lock();self.value=None;self.expires=0
        self.lock_timeout=lock_timeout;self.ttl=ttl
    def get(self):
        if not self.lock.acquire(timeout=self.lock_timeout):raise DotObservationBusy()
        try:
            if self.value is not None and self.monotonic()<self.expires:return self.value
            self.value=None;self.expires=0
            try:value=self.read()
            except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):return None
            if value.get('dot_status')=='ok':self.value=value;self.expires=self.monotonic()+self.ttl
            return value
        finally:self.lock.release()

class PanelServer(ThreadingHTTPServer):
    daemon_threads=True
    def server_bind(self):
        # On Windows SO_REUSEADDR permits multiple independent listeners on
        # the same localhost port. Prevent an old dashboard serving stale code.
        if os.name=='nt' and hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.allow_reuse_address=False
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        return super().server_bind()
    def __init__(self,root,port=DEFAULT_PORT,public=None,rules=None):
        self.root=Path(root).resolve(strict=True)
        self.public=Path(public or (BASE/'public')).resolve(strict=True)
        self.rules=frozenset(rules if rules is not None else json.loads((BASE/'rules-allowlist.json').read_text(encoding='utf-8')))
        from role_signal import snapshot,dot_snapshot
        self.dot_cache=DotObservationCache(lambda:dot_snapshot(self.root))
        self.roles_cache=ObservationCache(lambda:observation_revision(self.root,'roles'),lambda:snapshot(self.root),
                                          lambda v:isinstance(v,list),role_deadline,lock_timeout=6.0)
        self.roles_without_dot_cache=ObservationCache(lambda:observation_revision(self.root,'roles_without_dot'),lambda:snapshot(self.root,include_dot=False),lambda v:isinstance(v,list),role_deadline,lock_timeout=6.0)
        self.coordination_cache=ObservationCache(lambda:observation_revision(self.root,'coordination'),
                                                lambda:read_coordination(self.root),
                                                lambda v:isinstance(v,dict) and v.get('status')=='ok')
        super().__init__((HOST,port),Handler)
    def resolve(self,raw):
        p=normalized(raw)
        if not allowed(p,self.rules):raise PermissionError('Not allowed')
        candidate=(self.root/p).resolve(strict=True)
        if not candidate.is_relative_to(self.root) or not candidate.is_file():raise PermissionError('Not allowed')
        if candidate.stat().st_size>(65536 if p=='storage/goals.json' else MAX_BYTES):raise ValueError('File too large')
        return p,candidate
class Handler(BaseHTTPRequestHandler):
    server_version='AIHubPanel/0.1'
    sys_version=''
    def log_message(self,fmt,*args):pass # no file paths/query contents logged
    def _origin_ok(self):
        port=self.server.server_port
        hosts={f'localhost:{port}',f'127.0.0.1:{port}'}
        origin=self.headers.get('Origin')
        return self.headers.get('Host','').lower() in hosts and (not origin or origin in {'http://'+h for h in hosts})
    def _send(self,code,body,content_type='application/json; charset=utf-8',etag=None):
        self.send_response(code)
        self.send_header('Content-Type',content_type)
        if code!=304:self.send_header('Content-Length',str(len(body)))
        if etag is not None:self.send_header('ETag',etag)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        if self.command!='HEAD' and code!=304:self.wfile.write(body)
    def _json(self,code,value,etag=None):
        self._send(code,json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8'),etag=etag)
    def do_HEAD(self):self.do_GET()
    def do_POST(self):self._json(405,{'error':'Read only'})
    do_PUT=do_POST
    do_DELETE=do_POST
    do_PATCH=do_POST
    do_OPTIONS=do_POST
    def do_GET(self):
        if not self._origin_ok():
            return self._json(403,{'error':'Local host only'})
        url=urlsplit(self.path)
        if url.path.startswith('/api/') and self.headers.get('Sec-Fetch-Site')=='cross-site':
            return self._json(403,{'error':'Cross site denied'})
        if url.path=='/api/health':
            ready=all((self.server.root/p).is_file() for p in ('storage/tasks.json','storage/balances.json'))
            return self._json(200,{'service':'aihub-web-panel','ready':ready,'version':'0.1.0'})
        if url.path=='/api/dot' and not url.query:
            try:dot=self.server.dot_cache.get()
            except DotObservationBusy:
                # Concurrent polling is a temporary transport failure. Do not
                # falsely invalidate a previously validated local attestation.
                return self._json(503,{'error':'Dot observation busy'})
            # An explicit read failure is source-unavailable (not a network timeout).
            return self._json(200,dot if dot is not None else {'role':'dot-work','source':'coordinator-report','name':'Dot','dot_status':'unavailable','dot_attempts':[],'dot_workflow_v1':True})
        if url.path=='/api/roles' and url.query in ('','without_dot=1'):
            roles=(self.server.roles_without_dot_cache if url.query else self.server.roles_cache).get()
            return self._json(200 if roles is not None else 503,roles or [])
        if url.path=='/api/coordination' and not url.query:
            snapshot=self.server.coordination_cache.get()
            if snapshot is None:snapshot={'source':'delegate','generated_at':None,'status':'unavailable','truncated':False,'runs':[]}
            return self._json(200 if snapshot['status']=='ok' else 503,snapshot)
        if url.path=='/api/file':
            try:
                q=parse_qs(url.query,strict_parsing=True,max_num_fields=2)
                if set(q)-{'path','kind'} or len(q.get('path',[]))!=1 or len(q.get('kind',['read']))!=1:raise ValueError()
                kind=q.get('kind',['read'])[0]
                p=normalized(q['path'][0])
                if p=='storage/goals.json':
                    if kind!='read':raise PermissionError('Not allowed')
                    raw=bounded(self.server.root,self.server.root/p,65536)
                    text=json.dumps(project_goals(json.loads(raw.decode('utf-8-sig'))),ensure_ascii=False,separators=(',',':'))
                    etag='"'+hashlib.sha256(text.encode('utf-8')).hexdigest()+'"'
                    if self.headers.get('If-None-Match')==etag:return self._send(304,b'',etag=etag)
                    return self._json(200,{'text':text,'lines':1,'eof':True},etag=etag)
                p,path=self.server.resolve(q['path'][0])
                if kind=='stat':return self._json(200,{'absolutePath':str(path)})
                if kind!='read':raise ValueError()
                text=path.read_text(encoding='utf-8-sig')
                etag=None
                if p in SNAPSHOTS:
                    text=json.dumps(scrub(json.loads(text)),ensure_ascii=False,separators=(',',':'))
                    # Exact already-authorized scrubbed content, never an mtime-only shortcut;
                    # re-read each request so tampering, permission and parse failures are not hidden.
                    etag='"'+hashlib.sha256(text.encode('utf-8')).hexdigest()+'"'
                    if self.headers.get('If-None-Match')==etag:return self._send(304,b'',etag=etag)
                return self._json(200,{'text':text,'lines':max(1,text.count('\n')+1),'eof':True},etag=etag)
            except PermissionError:return self._json(403,{'error':'Not allowed'})
            except FileNotFoundError:return self._json(404,{'error':'File unavailable'})
            except (ValueError,UnicodeError):return self._json(400,{'error':'Invalid or incomplete data'})
            except OSError:return self._json(503,{'error':'Source unavailable'})
        entry=STATIC.get(url.path)
        display_entry=url.path in ('/','/index.html') and url.query=='display=1'
        if entry is None or (url.query and not display_entry):return self._json(404,{'error':'Not found'})
        try:data=(self.server.public/entry[0]).read_bytes()
        except OSError:return self._json(503,{'error':'Build unavailable'})
        return self._send(200,data,entry[1])
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root',required=True,help='AI-Hub root (UNC supported)')
    ap.add_argument('--port',type=int,default=DEFAULT_PORT)
    args=ap.parse_args()
    server=PanelServer(args.root,args.port)
    # Only this copy writes its own PID, never project snapshots.
    pid=BASE/'web-panel.pid';pid.write_text(str(os.getpid()),encoding='ascii')
    try:server.serve_forever(poll_interval=.5)
    finally:
        server.server_close()
        if pid.exists() and pid.read_text(encoding='ascii')==str(os.getpid()):pid.unlink()
if __name__=='__main__':main()
