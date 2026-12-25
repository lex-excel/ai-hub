import {bounded} from './signal-io'
import {execFileSync} from 'node:child_process'
import {readdirSync,lstatSync} from 'node:fs'
import {join,basename} from 'node:path'
import {hostname} from 'node:os'
export function copyEvidence(root:string,now=Date.now()){
 const unknown={status:'offline' as const,title:'Копирование не подтверждено',lastRun:undefined}
 try{
  const cfg=JSON.parse(bounded(root,['config','backup.json'],262144))
  const d=cfg.destination
  if(!/^[A-Za-z]:[\\/]/.test(d))return unknown
  const lock=join(d,'_state','backup.lock')
  try{lstatSync(lock)}catch(err){if((err as NodeJS.ErrnoException).code==='ENOENT')return;return unknown}
  const [pid,host,at,...extra]=bounded(d,['_state','backup.lock'],256).trim().split(/\s+/)
  if(!pid||!host||!at||extra.length||!/^[1-9]\d{0,8}$/.test(pid)||host.toLowerCase()!==hostname().toLowerCase())return unknown
  const start=Date.parse(at)
  if(!Number.isFinite(start)||start>now||now-start>=21600000)return unknown
  process.kill(Number(pid),0)
  let best=0
  for(const p of cfg.projects){
    if(!p.name||basename(p.name)!==p.name||['.','..'].includes(p.name))continue
    const dir=join(d,p.name)
    let files:string[]
    try{if(lstatSync(dir).isSymbolicLink())return unknown;files=readdirSync(dir)}catch{continue}
    for(const file of files){
      if(!/^\.\d{4}-\d\d-\d\d_\d{6}_\d{6}(?:_\d{3})?\.partial$/.test(file))continue
      const info=lstatSync(join(dir,file))
      if(info.isDirectory()&&!info.isSymbolicLink()&&info.birthtimeMs>=start)best=Math.max(best,Math.floor(info.mtimeMs))
    }
  }
  if(best>=start&&best<=now){
    // Only while a copy is observable. No shell, no user arguments, no process command line.
    const probe=`import ctypes as c,sys
k=c.WinDLL('kernel32')
k.OpenProcess.restype=c.c_void_p
h=c.c_void_p(k.OpenProcess(0x101000,False,int(sys.argv[1])))
a,b,x,y=(c.c_uint64() for _ in range(4))
if h and k.GetProcessTimes(h,*[c.byref(i) for i in (a,b,x,y)]) and k.WaitForSingleObject(h,0)==258:print(a.value//10000-11644473600000)`
    const created=Number(execFileSync(join(process.env.SystemRoot||'C:\\Windows','py.exe'),['-3','-I','-S','-B','-c',probe,pid],{windowsHide:true,timeout:1500,maxBuffer:128,encoding:'utf8'}))
    if(!Number.isFinite(created)||created<start-21600000||created>start+999)return unknown
    return {status:now-best<120000?'working' as const:'offline' as const,title:now-best<120000?'Создаётся резервная копия':'Сигнал устарел',lastRun:start}
  }
  return unknown
 }catch{return unknown}
}
