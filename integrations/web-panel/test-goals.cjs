const assert=require('node:assert/strict');
const {validGoals,goalCardState,goalStageDone,goalStageEvidence,goalRequestText,goalPlanMarkers,goalComposerAvailable}=require('./test-panel-bundle.cjs');
const g={id:'test',title:'Цель',project:'Пример',why:'Зачем',deadline:'2027',updated:'2026-12-30',metrics:[{label:'Выручка',target:100,actual:null,unit:'₽',period:'2027'}],currentStage:'one',next:{task:'T-0001',title:'Записать',detail:'Объяснить',when:'Январь',duration:'15 мин'},planRefs:['P-0001'],stages:[{id:'one',period:'Январь',title:'Первый этап',detail:'Учиться',refs:['T-0001'],steps:[{when:'1–3 января',title:'Записать',detail:'Дубль',ref:'T-0001'}]}]};
const wrap=(x)=>({schema:1,goals:[x]}); const clone=()=>structuredClone(g);
assert(validGoals(wrap(g)));assert(validGoals({schema:1,goals:[]}));assert(!validGoals(null));assert(!validGoals({schema:2,goals:[g]}));assert(!validGoals({schema:1,goals:[g,g]}));
for(const fn of [x=>x.id='bad/id',x=>x.metric=null,x=>x.currentStage='missing',x=>x.next.task='../secret',x=>x.metrics[0].actual=30,x=>x.metrics[0].target=NaN,x=>x.stages[0].refs=['API-key']]){
 const x=clone();fn(x);if(x.metric===null)continue;assert(!validGoals(wrap(x)));
}
const measured=clone();measured.metrics[0]={...measured.metrics[0],actual:30,evidence:'Проверенный итог',asOf:'2027-01-31'};assert(validGoals(wrap(measured)));
const cards=new Map([['T-0001',{id:'T-0001',status:'WAITING_APPROVAL'}],['P-0001',{id:'P-0001',status:'ACTIVE',tasks:['T-0001'],waiting:{on:'owner'}}]]);
assert.equal(goalCardState('T-0001',cards,true).kind,'owner');assert.equal(goalCardState('P-0001',cards,true).label,'Ждут меня');
assert.equal(goalCardState('T-0001',cards,false).kind,'unknown');assert(!goalStageDone(g.stages[0],cards,true));
cards.get('T-0001').status='COMPLETED';assert(goalStageDone(g.stages[0],cards,true));assert(!goalStageDone(g.stages[0],cards,false));
const incomplete={...g.stages[0],steps:[...g.stages[0].steps,{when:'later',title:'ещё',detail:'later',ref:null}]};assert(!goalStageDone(incomplete,cards,true));
cards.get('T-0001').status='FAILED';assert(!goalStageDone(g.stages[0],cards,true));assert.equal(goalCardState('T-0001',cards,true).label,'Не выполнена');
console.log('PASS goal validation, evidence, shared owner status, stale status, partial stage, terminal failure.');

const historical={...g.stages[0],completedEvidence:{date:'2026-12-30',result:'Output verified'}};
assert.equal(goalStageEvidence(historical,new Map(),true),'Зафиксировано 2026-12-30');
assert.equal(goalStageEvidence(historical,cards,true),'Требует перепроверки');
assert.equal(goalStageEvidence(historical,cards,false),'Зафиксировано 2026-12-30');
let x=clone(); x.next.task='P-0001'; assert(!validGoals(wrap(x)));
x=clone(); x.refPaths={'T-0001':'tasks/T-0001-prototype.md','P-0001':'plans/P-0001-plan.md'};assert(validGoals(wrap(x)));
x.refPaths['T-0001']='plans/P-0001-plan.md';assert(!validGoals(wrap(x)));
x.refPaths['T-0001']='tasks/T-0001-../secret.md';assert(!validGoals(wrap(x)));
console.log('PASS persisted historical evidence, contradictory status, exact archive path and task-only next action.');

cards.get('T-0001').status='COMPLETED';
cards.set('T-0002',{status:'RUNNING'});
const conflict={...historical,steps:[...historical.steps,{when:'Jan',title:'other',detail:'other',ref:'T-0002'}]};
assert.equal(goalStageEvidence(conflict,cards,true),'Требует перепроверки');
console.log('PASS historical evidence checks every linked step.');
assert(goalRequestText('new',null,'Учиться SQL').startsWith('Новая цель: Учиться SQL'));
assert(goalRequestText('edit',g,'Перенести срок').includes('Измени цель test'));
assert.equal(goalRequestText('edit',null,'Изменить'),'');
assert.equal(goalRequestText('new',null,'  '),'');
assert.equal(goalRequestText('new',null,'x'.repeat(1501)),'');
console.log('PASS goal create/edit draft requests, explicit local confirmation, bounded empty inputs.');

const mapping=goalPlanMarkers(wrap(g));assert.deepEqual(mapping.get('P-0001'),['Цель']);assert.equal(mapping.size,1);assert.equal(goalPlanMarkers(null).size,0);
const {goalMarkerText}=require('./test-bundle.cjs');assert.equal(goalMarkerText(mapping,'P-0001',true,null).short,'Цель: Цель');
assert.equal(goalMarkerText(mapping,'T-0001',true,null),null);assert.equal(goalMarkerText(mapping,'P-0001',false,null),null);assert.equal(goalMarkerText(mapping,'P-0001',true,{}),null);
assert.equal(goalMarkerText(new Map([['P-0001',['Первая','Вторая']]]),'P-0001',true,null).short,'Цели: 2');
console.log('PASS plan-only goal markers, no demo private titles, stale hidden, multiple goals.');
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server'),{Coordination,createDisplayProjection}=require('./test-bundle.cjs');
const stamp=new Date().toISOString(),plan={id:'P-0001',title:'Plan',status:'DRAFT',tasks:[],path:'plans/P-0001-plan.md'};
const snapshot={generated_at:stamp,plans:{items:[plan],recent:{items:[plan]},total:1,owner_total:1},tasks:{items:[]},open_tasks:{items:[],total:0}};
const props={tasks:snapshot,openCard:()=>{},readObservation:async()=>({status:'ok',generated_at:stamp,runs:[]}),goalMarkers:new Map([['P-0001',['PRIVATE_GOAL_TITLE']]])};
const normal=renderToStaticMarkup(React.createElement(Coordination,props));assert.match(normal,/PRIVATE_GOAL_TITLE/);
const demo=renderToStaticMarkup(React.createElement(Coordination,{...props,displayProjection:createDisplayProjection()}));assert.doesNotMatch(demo,/PRIVATE_GOAL_TITLE/);
console.log('PASS actual Core renderer shows goal on existing plan, demo renders no private goal title.');

assert(!goalComposerAvailable('edit',null));assert(goalComposerAvailable('new',null));assert(goalComposerAvailable('edit',g));assert(!goalComposerAvailable('',g));console.log('PASS on loss of goal snapshot: edit composer closes without runtime error.');const {goalArchiveRequest,goalWorkMarkers}=require('./test-panel-bundle.cjs')
const archive={...structuredClone(g),archived:true}
assert(validGoals({schema:1,goals:[archive]}))
assert(!validGoals({schema:1,goals:[{...archive,archived:'false'}]}))
assert.equal(goalPlanMarkers({schema:1,goals:[archive]}).size,0)
assert.equal(goalWorkMarkers({schema:1,goals:[archive]},[]).size,0)
assert.match(goalArchiveRequest('archive',g),/Архивируй цель test/)
assert.match(goalArchiveRequest('restore',archive),/Восстанови цель test/)
assert.equal(goalArchiveRequest('archive',archive),'')
assert.equal(goalArchiveRequest('restore',g),'')
assert(!goalComposerAvailable('edit',archive))
console.log('PASS archive / restore drafts, archived goals do not create active markers, invalid archive status rejected.')
const {goalComposerMatches}=require('./test-panel-bundle.cjs')
assert(goalComposerMatches('archive',g,'test'))
assert(!goalComposerMatches('archive',{...g,id:'other'},'test'))
assert(!goalComposerMatches('restore',archive,'other'))
assert(goalComposerMatches('new',null,''))
console.log('PASS goal request selection is pinned to its exact ID across refresh.')
