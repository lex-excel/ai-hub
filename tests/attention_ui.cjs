// Проверяем реальный клиент DSH без файлов пользователя и сети.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')
let helpers, group = 'all'
const tabs = []
const react = {
  createElement(type, props, ...children) {
    return typeof type === 'function' ? type(props || {}) : {type, props, children}
  },
  useState() { return [group, value => { group = value }] },
}
for (const plugin of ['attention-panel', 'balances-panel']) {
  const source = fs.readFileSync(path.join(__dirname, '../plugins', plugin, 'client.js'), 'utf8')
  let options
  const env = { window: {__ModuleLoader__: {load: o => {options = o}}}, Date,
    expose: api => { helpers = api } }
  vm.runInNewContext(source.replace('    function BalancesPanel(props) {',
    '    expose({attentionState, Attention, TaskContext, rubRate})\n    function BalancesPanel(props) {'), env)
  options.factory(() => react).apply({
    effect: fn => fn(), sidebarRightTabs: {register(t) { tabs.push(t.title()) }},
    slots: {inject: (_, fn) => fn(), register() {}},
  })
}
assert.deepEqual(tabs, ['Рабочая панель'])
function find(node, type) {
  if (Array.isArray(node)) return node.flatMap(n => find(n, type))
  if (!node?.children) return []
  return [...(node.type === type ? [node] : []), ...find(node.children, type)]
}
const {attentionState, Attention, TaskContext, rubRate} = helpers
assert.equal(rubRate({}, 'RUB'), 1)
const items = [
  {id:'T-9000',kind:'running',status:'RUNNING',title:'Идёт',project:'a'},
  {id:'T-9001',kind:'review',status:'REVIEW',title:'Приёмка',project:'b',goal:'Цель',checks:'Проверка'},
  {id:'T-9002',kind:'blocked',status:'BLOCKED',title:'Препятствие',project:'a',path:'tasks/demo.md', action:'недоверенный текст'},
  {id:'T-9003',kind:'stale',status:'RUNNING',title:'Задержка',project:'b'},
  {id:'API',kind:'money',title:'Бюджет'},
]
const cards = new Map(items.slice(0,4).map(item => [item.id,item]))
const snapshot = {ok:true,checked_at:new Date().toISOString(),items}
const info = attentionState(snapshot, cards, true)
assert.equal(info.alerts.length,3)
assert.match(JSON.stringify(TaskContext({info:info.details.get('T-9001')})), /Проверка/)
let copied, opened, money
const render = scope => Attention({info,cards,scope,onOpen:c => {opened = c.id},
  onCopy:c => {copied = c},onMoney:() => {money = true}})
const filtered = render('a')
assert.doesNotMatch(JSON.stringify(filtered), /Задержка|Идёт|Приёмка/)
assert.match(JSON.stringify(filtered), /Бюджет/)
const click = (tree,label) => find(tree,'button').find(b => b.children[0] === label).props.onClick()
click(filtered,'Скопировать команду контекста')
assert.equal(copied,'python tools/hub.py task context T-9002')
click(filtered,'Открыть карточку')
assert.equal(opened,'T-9002')
click(filtered,'Экономика')
assert.equal(find(render('a'),'article').length,1)
click(render('a'),'К расходам')
assert.ok(money)
for (const bad of [null, {ok:false}, {...snapshot,checked_at:'2000-01-01'}]) {
  const fallback = attentionState(bad,cards,true)
  assert.equal(fallback.fresh,false)
  assert.equal(fallback.alerts.length,1)
  assert.equal(fallback.alerts[0].kind,'blocked')
}
cards.set('T-9002',{id:'T-9002', status:'COMPLETED'})
cards.delete('T-9003')
const clean = attentionState({...snapshot,items:items.slice(0,4)},cards,true)
assert.equal(clean.details.has('T-9002'),false)
assert.equal(Attention({info:clean,cards}),null)
console.log('Один пульт, фильтры, действия, свежесть, закрытые задачи и расчёт RUB проверены')
