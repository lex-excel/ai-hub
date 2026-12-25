"""Read-only local AI-Hub dashboard. Standard library; no provider calls."""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
import time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, parse_qs
from coordination_reader import read_coordination
HOST = '127.0.0.1'
DEFAULT_PORT = 8765
BASE = Path(__file__).resolve().parent
STATIC = {'/': ('index.html','text/html; charset=utf-8'), '/index.html':('index.html','text/html; charset=utf-8'), '/app.js':('app.js','text/javascript; charset=utf-8'), '/style.css':('style.css','text/css; charset=utf-8'), '/favicon.svg':('favicon.svg','image/svg+xml')}
SNAPSHOTS = frozenset('storage/'+name+'.json' for name in ('balances','tasks','spend','economy','agents','attention','queue','projects','version'))
MAX_BYTES=16*1024*1024
SENSITIVE = frozenset(('password','passwd','secret','api_key','apikey','access_token','refresh_token','authorization','client_secret','private_key','bearer_token'))
def scrub(value):
    if isinstance(value,dict):return {k:scrub(v) for k,v in value.items() if k.lower() not in SENSITIVE}
    if isinstance(value,list):return [scrub(v) for v in value]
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
class PanelServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,root,port=DEFAULT_PORT,public=None,rules=None):
        self.root=Path(root).resolve(strict=True)
        self.public=Path(public or (BASE/'public')).resolve(strict=True)
        self.rules=frozenset(rules if rules is not None else json.loads((BASE/'rules-allowlist.json').read_text(encoding='utf-8')))
        super().__init__((HOST,port),Handler)
    def resolve(self,raw):
        p=normalized(raw)
        if not allowed(p,self.rules):raise PermissionError('Not allowed')
        candidate=(self.root/p).resolve(strict=True)
        if not candidate.is_relative_to(self.root) or not candidate.is_file():raise PermissionError('Not allowed')
        if candidate.stat().st_size>MAX_BYTES:raise ValueError('File too large')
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
    def _send(self,code,body,content_type='application/json; charset=utf-8'):
        self.send_response(code)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        if self.command!='HEAD':self.wfile.write(body)
    def _json(self,code,value):
        self._send(code,json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8'))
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
        if url.path=='/api/roles' and not url.query:
            from role_signal import snapshot
            roles=snapshot(Path(self.server.root))
            return self._json(200 if roles is not None else 503,roles or [])
        if url.path=='/api/coordination' and not url.query:
            snapshot=read_coordination(self.server.root)
            return self._json(200 if snapshot['status']=='ok' else 503,snapshot)
        if url.path=='/api/file':
            try:
                q=parse_qs(url.query,strict_parsing=True,max_num_fields=2)
                if set(q)-{'path','kind'} or len(q.get('path',[]))!=1 or len(q.get('kind',['read']))!=1:raise ValueError()
                kind=q.get('kind',['read'])[0]
                p,path=self.server.resolve(q['path'][0])
                if kind=='stat':return self._json(200,{'absolutePath':str(path)})
                if kind!='read':raise ValueError()
                text=path.read_text(encoding='utf-8-sig')
                if p in SNAPSHOTS: text=json.dumps(scrub(json.loads(text)),ensure_ascii=False,separators=(',',':'))
                return self._json(200,{'text':text,'lines':max(1,text.count('\n')+1),'eof':True})
            except PermissionError:return self._json(403,{'error':'Not allowed'})
            except FileNotFoundError:return self._json(404,{'error':'File unavailable'})
            except (ValueError,UnicodeError):return self._json(400,{'error':'Invalid or incomplete data'})
            except OSError:return self._json(503,{'error':'Source unavailable'})
        entry=STATIC.get(url.path)
        if entry is None or url.query:return self._json(404,{'error':'Not found'})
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
