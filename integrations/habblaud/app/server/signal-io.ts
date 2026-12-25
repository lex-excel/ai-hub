import {closeSync,constants,fstatSync,lstatSync,openSync,readSync,realpathSync} from 'node:fs'
import {join,resolve} from 'node:path'

export function bounded(root:string,parts:string[],limit:number,tail=false,card=false){
  const anchor=resolve(root)
  function check(path:string,dir:boolean){
    const s=lstatSync(path,{bigint:true})
    if(!s.ino||s.isSymbolicLink()|| (dir?!s.isDirectory():!s.isFile()||s.nlink!==1n) ||
        realpathSync.native(path).toLowerCase()!==path.toLowerCase())throw Error('invalid path')
    return s
  }
  if(!parts.length||parts.some((p,i)=>!(card&&i===parts.length-1&&parts.length===2&&['tasks','plans'].includes(parts[0]!) ? /^(?:T|P)-[0-9]{4,8}(?:-[^\\/:*?"<>|\u0000-\u001f]+)?\.md$/i.test(p) : /^[_a-z0-9][-a-z0-9._]*$/i.test(p))))throw Error('component')
  const parents=parts.map((_,i)=>join(anchor,...parts.slice(0,i)))
  const ids=parents.map(p=>check(p,true))
  const file=join(anchor,...parts),first=check(file,false)
  if(!tail&&first.size>BigInt(limit))throw Error('oversize')
  const fd=openSync(file,constants.O_RDONLY|(constants.O_NOFOLLOW||0)|(constants.O_NONBLOCK||0))
  try{
    const verify=()=>{
      const info=fstatSync(fd,{bigint:true})
      if(!info.isFile()||info.nlink!==1n||[info,check(file,false)].some(s=>s.dev!==first.dev||s.ino!==first.ino||s.size!==first.size||s.mtimeNs!==first.mtimeNs)||
        parents.some((p,i)=>{const s=check(p,true);return s.dev!==ids[i]!.dev||s.ino!==ids[i]!.ino}))throw Error('changed')
    }
    verify()
    const pos=Math.max(0,Number(first.size)-limit),bytes=Buffer.alloc(Number(first.size)-pos)
    if(readSync(fd,bytes,0,bytes.length,pos)!==bytes.length)throw Error('partial')
    verify()
    return new TextDecoder('utf-8',{fatal:true}).decode(pos?bytes.subarray(bytes.indexOf(10)<0?bytes.length:bytes.indexOf(10)+1):bytes)
  }finally{closeSync(fd)}
}
