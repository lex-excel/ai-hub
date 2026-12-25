export type Signal={role:string,name?:string,source?:string,phase:string,started?:number,heartbeat?:number,task_id?:string|null,plan_id?:string|null}
export function roleState(r:Signal,now=Date.now()){
 const a=r.started??0,b=r.heartbeat??0
 if(!['coordinator-report','local-copy','office-event','role-v1'].includes(r.source??'')||!Number.isSafeInteger(a)||!Number.isSafeInteger(b)||a<=0||b<a||b>now||
    !(r.task_id===null||typeof r.task_id==='string'&&/^T-[0-9]{4,8}$/.test(r.task_id))||
    !(r.plan_id===null||typeof r.plan_id==='string'&&/^P-[0-9]{4,8}$/.test(r.plan_id)))return 'Нет подтверждения'
 if(r.phase==='heartbeat'&&a>=b)return 'Нет подтверждения'
 if(r.phase==='done')return 'Завершено'
 if(r.phase==='error')return 'Ошибка'
 if(!['start','heartbeat'].includes(r.phase))return 'Нет подтверждения'
 return now-b>=120000?'Сигнал устарел':'Работает'
}
