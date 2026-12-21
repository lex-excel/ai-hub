"""Start the local dashboard at logon without a console or duplicate listener."""
import argparse
import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
BASE=Path(__file__).resolve().parent
def health(port):
    try:
        with build_opener(ProxyHandler({})).open(f'http://127.0.0.1:{port}/api/health',timeout=2) as res:
            return json.load(res).get('service')=='aihub-web-panel'
    except Exception:
        return False
def listener(port):
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=.5):return True
    except OSError:return False
def log(message):
    p=BASE/'startup.log'
    try:
        if p.exists() and p.stat().st_size>65536:p.write_text('',encoding='utf-8')
        with p.open('a',encoding='utf-8') as f:f.write(datetime.datetime.now().isoformat(timespec='seconds')+' '+message+'\n')
    except OSError:pass
def start(root,port,seconds):
    deadline=time.monotonic()+seconds
    while True:
        if health(port):
            log('ALREADY_RUNNING');return 0
        if listener(port):
            # Another service may be in its short startup window. Never kill it.
            time.sleep(2)
            if health(port):log('ALREADY_RUNNING');return 0
            log('PORT_OCCUPIED');return 2
        try: ready=(root/'AGENTS.md').is_file() and (root/'storage').is_dir()
        except OSError:ready=False
        if ready:
            try:
                proc=subprocess.Popen([sys.executable,'-B',str(BASE/'server.py'),'--root',str(root),'--port',str(port)],cwd=BASE,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                for _ in range(12):
                    if health(port):log('STARTED');return 0
                    if proc.poll() is not None:break
                    time.sleep(1)
                # If child is still alive, do not spawn another.
                if proc.poll() is None:
                    log('START_PENDING');return 3
            except OSError:pass
        if time.monotonic()>=deadline:log('SOURCE_OR_SERVER_UNAVAILABLE');return 1
        time.sleep(min(5,max(0,deadline-time.monotonic())))
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',required=True);parser.add_argument('--port',type=int,default=8765);parser.add_argument('--wait',type=int,default=180)
    a=parser.parse_args()
    return start(Path(a.root),a.port,max(0,min(300,a.wait)))
if __name__=='__main__':raise SystemExit(main())
