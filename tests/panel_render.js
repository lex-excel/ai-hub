// Рендер рабочей панели без Harness: мини-React с состоянием и эффектами читает
// storage/*.json как это делает Harness, обходит всё дерево и падает, если компонент
// бросил исключение или в style попал объект вместо значения (белая панель, 12.12.2026).
// node tests/panel_render.js integrations/web-panel/panel.js storage
'use strict'
const fs = require('fs')
const path = require('path')
const vm = require('vm')

const [clientPath, storageDir] = process.argv.slice(2)
const missing = new Set()
let dirty = false
const stores = new Map()

function hooksFor(key) {
  if (!stores.has(key)) stores.set(key, { hooks: [], effects: [] })
  return stores.get(key)
}

const React = {
  createElement(type, props, ...children) {
    const flat = children.flat(Infinity)
    const full = props || {}
    if (flat.length) full.children = flat.length === 1 ? flat[0] : flat
    return { type, props: full, children: flat }
  },
  useState(initial) {
    const store = hooksFor(currentPath)
    const index = store.cursor++
    if (!(index in store.hooks)) store.hooks[index] = typeof initial === 'function' ? initial() : initial
    const set = value => {
      const next = typeof value === 'function' ? value(store.hooks[index]) : value
      if (!Object.is(next, store.hooks[index])) { store.hooks[index] = next; dirty = true }
    }
    return [store.hooks[index], set]
  },
  // The real React provider is scoped to its rendered subtree. Keep the same
  // value for descendant useContext and restore it after leaving that subtree.
  createContext(value) { const ctx = { current: value }; ctx.Provider = { testContext: ctx }; return ctx },
  useContext: ctx => ctx.current,
  useRef: value => React.useState(() => ({ current: value }))[0],
  useMemo(factory, deps) {
    const store = hooksFor(currentPath), index=store.cursor++;
    const prev=store.hooks[index];
    if(!prev || !deps || deps.length!==prev.deps?.length || deps.some((x,i)=>!Object.is(x,prev.deps[i]))) store.hooks[index]={value:factory(),deps};
    return store.hooks[index].value;
  },
  useCallback: (fn,deps) => React.useMemo(()=>fn,deps),
  useDeferredValue: value => value,
  useEffect: (fn, deps) => queueEffect(fn, deps),
  useLayoutEffect: (fn, deps) => queueEffect(fn, deps),
  Fragment: 'fragment',
}

function queueEffect(fn, deps) {
  const store = hooksFor(currentPath)
  const index = store.cursor++
  const previous = store.effects[index]
  const changed = !previous || !deps || deps.some((item, i) => !Object.is(item, previous.deps && previous.deps[i]))
  store.effects[index] = { deps, ran: previous ? previous.ran : 0 }
  if (changed) pending.push(() => { store.effects[index].ran += 1; fn() })
}

let currentPath = ''
let pending = []
const text = []
const problems = []
const tabsByGroup = new Map()
const buttons = new Map()
const fields = new Map()
let clipboard = ''
let group = ''


const remote = {
  workspaceFiles: {
    read(sessionId, file, options) {
      const full = path.join(storageDir, '..', String(file).replace(/\\/g, '/'))
      let body = ''
      try { body = fs.readFileSync(full, 'utf8') } catch (error) { missing.add(file) }
      return Promise.resolve({ text: body, eof: true, lines: body ? body.split('\n').length : 0 })
    },
    write() { return Promise.resolve({ ok: true }) },
  },
  session: { get() { return Promise.resolve({ id: 'stand' }) } },
}

function render(node, key) {
  if (node === null || node === undefined || node === false || node === true) return
  if (typeof node === 'string' || typeof node === 'number') { text.push(String(node)); return }
  if (Array.isArray(node)) { node.forEach((item, i) => render(item, `${key}/${i}`)); return }
  if (typeof node !== 'object') { problems.push(`узел типа ${typeof node}`); return }
  const style = node.props && node.props.style
  if (style !== undefined && style !== null) {
    if (Array.isArray(style)) problems.push('style = массив')
    else if (typeof style !== 'object') problems.push(`style = ${typeof style}`)
    else Object.entries(style).forEach(([name, value]) => {
      if (value !== null && typeof value === 'object') problems.push(`style.${name} = объект ${JSON.stringify(value)}`)
    })
  }
  if (['input', 'textarea', 'select'].includes(node.type)) fields.set(node.props['aria-label'], node.props)
  if (node.type === 'button' && node.props['aria-label']) buttons.set(node.props['aria-label'], node.props)
  if (node.props.role === 'tablist') {
    const parentGroup = group
    group = node.props['aria-label']
    tabsByGroup.set(group, new Map())
    render(node.children, key)
    group = parentGroup
    return
  }
  if (node.props.role === 'tab' && tabsByGroup.has(group)) {
    tabsByGroup.get(group).set(node.children.find(child => typeof child === 'string'), node.props)
  }
  if (node.type?.testContext) { const ctx=node.type.testContext, prior=ctx.current; ctx.current=node.props.value; try { render(node.children,key) } finally { ctx.current=prior }; return }
  if (node.type === 'fragment') { render(node.children, key); return }
  if (typeof node.type !== 'function') { render(node.children, key); return }
  const nextKey = `${key}<${node.type.name}>`
  const parentPath = currentPath
  currentPath = nextKey
  hooksFor(nextKey).cursor = 0
  let result
  try { result = node.type(node.props) } catch (error) { problems.push(`${node.type.name}: ${error.message}`) }
  currentPath = parentPath
  if (result) render(result, nextKey)
}

const flush = () => new Promise(resolve => setTimeout(resolve, 30))

async function main() {
  const source = fs.readFileSync(clientPath, 'utf8').replace(/^import .*$/gm, '').replace(/^\s*export\s*\{[^}]+\};?\s*$/gm, '').replace(/^([ \t]*)export\s+(?=(?:function|const|let|class)\b)/gm, '$1')
  const coordinationSource = fs.readFileSync(path.join(path.dirname(clientPath), 'coordination.js'), 'utf8').replace(/^import .*$/gm, '').replace(/^export /gm, '')
  const workflow = vm.runInNewContext(coordinationSource + '\n;({partitionPlanCards,taskWorkflowState,planWorkflowState,workflowColor,workflowLabel,workflowCardLabel,WORKFLOW_PALETTE,workflowBucket,TASK_SNAPSHOT_TTL,validTaskSnapshot,taskSnapshotFresh,lastKnownTaskSnapshot})', {React: {...React,memo: fn => fn}})
  const Balances = vm.runInNewContext(source + '\nBalancesPanel', {
    React, Coordination: () => null, RoleStrip: () => null, ...workflow, window: {}, console, setTimeout: (fn,ms)=>{const timer=setTimeout(fn,ms);timer.unref();return timer}, clearTimeout, setInterval: () => 0, clearInterval() {},
    document: { hidden: false, addEventListener() {}, removeEventListener() {} }, navigator: { clipboard: { writeText: async value => { clipboard = value } } }, Intl, Date, Math, JSON,
    TextDecoder, TextEncoder, location: { href: 'http://127.0.0.1/', origin: 'http://127.0.0.1' },
    localStorage: { getItem: () => null, setItem() {} }, URL, Blob,
  }, { filename: clientPath })
  if (!Balances) { console.log('Standalone BalancesPanel не найден'); process.exit(2) }

  const sessionId = 'stand'
  async function paint() {
    for (let pass = 0; pass < 12; pass += 1) {
      dirty = false
      text.length = 0
      tabsByGroup.clear()
      buttons.clear()
      fields.clear()
      pending = []
      let tree
      try { tree = React.createElement(Balances, { remote, sessionId, openTask() {} }) } catch (error) { problems.push('Balances: ' + error.message) }
      if (tree) render(tree, 'root')
      const effects = pending.slice()
      effects.forEach(fn => { try { fn() } catch (error) { problems.push('effect: ' + error.message) } })
      await flush()
      await flush()
      if (!dirty) break
    }
  }
  await paint()
  const topTabs = tabsByGroup.get('Разделы рабочей панели')
  if (!topTabs) throw new Error('Panel navigation not rendered: ' + problems.join('; '))
  const tabLabels = ['Ядро', 'Цели', 'Пульт', 'Проекты', 'Возможности', 'Правила']
  if ([...topTabs.keys()].join('|') !== tabLabels.join('|')) problems.push('изменился состав вкладок')
  if (topTabs.get('Ядро')?.['aria-selected'] !== 'true') problems.push('Ядро не выбрана по умолчанию')
  topTabs.get('Пульт').onClick()
  await paint()

  const joined = text.filter(part => part.trim()).join(' ')
  console.log(`символов текста: ${joined.length}`)
  const expected = process.argv.slice(4)
  if (expected[0] === '--catalog') {
    expected.shift()
    tabsByGroup.get('Разделы рабочей панели').get('Возможности').onClick()
    await paint()
    const change = async (name, value) => {
      fields.get(name).onChange({ target: { value } })
      await paint()
    }
    if (!text.includes('Доклад')) problems.push('потеряна карточка')
    await change('Навыки, связанные с проектом', 'video')
    if (text.includes('Доклад')) problems.push('не сработал фильтр проекта')
    await change('Что хотите сделать?', 'несуществующее')
    if (text.includes('Коллаж')) problems.push('не сработал поиск')
    await change('Что хотите сделать?', 'ролик')
    await buttons.get('Скопировать запрос · Коллаж').onClick()
    if (clipboard !== 'Проект «video». Сделай ролик') problems.push('ошибка копирования')
    buttons.get('Уточнить запрос · Коллаж').onClick()
    await paint()
    await change('Черновик запроса', 'Мой вариант')
    await buttons.get('Скопировать запрос · Коллаж').onClick()
    if (clipboard !== 'Мой вариант') problems.push('черновик не скопирован')
  }
  if (expected[0] === '--task-tabs') {
    expected.shift()
    const groupName = 'Что показать в задачах'
    const getTabs = () => tabsByGroup.get(groupName) || new Map()
    const hasOwner = expected.shift() === 'owner'
    const labels = ['Ждут меня', 'В работе', 'В ожидании', 'Отложенные', 'Все']
    const check = (condition, message) => { if (!condition) problems.push(message) }
    const active = () => [...getTabs()].find(([, p]) => p['aria-selected'] === 'true')?.[0]
    check([...getTabs().keys()].join('|') === labels.join('|'), 'Неверный порядок вкладок задач')
    check(active() === (hasOwner ? labels[0] : labels[1]), 'Неверная вкладка задач по умолчанию')
    const waiting = getTabs().get(labels[0])
    check(waiting && !waiting.disabled && waiting['aria-disabled'] !== 'true', 'Вкладка Ждут меня должна быть доступна')
    if (waiting) {
      waiting.onClick()
      await paint()
      check(active() === labels[0], 'Клик не открыл Ждут меня')
      check(text.includes(hasOwner ? 'Задача на приёмке' : 'Задач, ждущих вашего решения, нет'), 'Не показано нужное содержимое Ждут меня')
      if (!hasOwner) check(!text.some(part => part.includes('решение за вами:')), 'При нуле видна подсказка о требуемом решении')
      getTabs().get(labels[0])?.onKeyDown({ key: 'ArrowRight', preventDefault() {}, currentTarget: {} })
      await paint()
      check(active() === labels[1], 'Стрелка не вернула на «В работе»')
      check(text.includes('Проверка очереди'), 'Открытая задача не показана')
      getTabs().get(labels[1])?.onKeyDown({ key: 'End', preventDefault() {}, currentTarget: {} })
      await paint()
      check(active() === labels[4], 'Клавиша End не открыла Все')
      check(text.includes('Закрытая задача стенда'), 'Закрытая задача отсутствует во вкладке Все')
    }
  }
  if (expected[0] === '--sections') {
    expected.shift()
    const plan = 'Какие планы показать'
    const economy = 'Что показать в экономике'
    const subscriptions = 'Что показать в блоке лимитов и очереди'
    const expectTabs = (groupName, labels) => {
      const names = [...(tabsByGroup.get(groupName) || []).keys()].join('|')
      if (names !== labels.join('|')) problems.push(groupName + ': ' + names)
    }
    const assertText = (label, visible = true) => {
      if (text.includes(label) !== visible) problems.push('видимость «' + label + '» должна быть ' + visible)
    }
    const select = async (groupName, label, keyboard) => {
      const tabs = tabsByGroup.get(groupName)
      const button = tabs?.get(label)
      if (!button) { problems.push('нет вкладки ' + label); return }
      if (keyboard) {
        const active = [...tabs.values()].find(props => props['aria-selected'] === 'true')
        active?.onKeyDown({ key: keyboard, preventDefault() {}, currentTarget: {} })
      } else {
        button.onClick()
      }
      await paint()
      if (tabsByGroup.get(groupName)?.get(label)?.['aria-selected'] !== 'true') problems.push('не выбрана вкладка ' + label)
    }
    expectTabs(plan, ['Ждут меня', 'В работе', 'В ожидании', 'Отложенные', 'Все'])
    expectTabs(economy, ['Бюджет', 'Остатки API', 'Платежи'])
    if (tabsByGroup.has(subscriptions)) problems.push('В лимитах осталась вкладка очереди')
    assertText('Очередь', false)
    assertText('План решения')
    assertText('План стенда', false)
    await select(plan, 'В работе')
    assertText('План стенда')
    assertText('План решения', false)
    assertText('План отложен', false)
    await select(plan, 'В ожидании', 'ArrowRight')
    assertText('План ждёт события')
    assertText('План стенда', false)
    await select(plan, 'Отложенные', 'ArrowRight')
    assertText('План отложен')
    assertText('План на паузе из полного списка')
    assertText('План стенда', false)
    assertText('План из архива', false)
    await select(plan, 'Все', 'End')
    assertText('План из архива')
    assertText('План отложен')
    assertText('Недельный бюджет API')
    await select(economy, 'Остатки API')
    assertText('Пополнять не нужно')
    assertText('Недельный бюджет API', false)
    await select(economy, 'Платежи')
    assertText('Codex тестовая подписка')
    assertText('VPS · demo.example')
    assertText('19.12.2026 · через 1 дн. · 1 234 ₸')
    assertText('worker ещё не запускался', false)
    assertText('Лимиты Codex')
    if (text.some(part => /zcode/i.test(part))) problems.push('Устаревшие данные не должны показываться')
  }
  if (expected[0] === '--project-costs') {
    expected.shift()
    tabsByGroup.get('Разделы рабочей панели').get('Проекты').onClick()
    await paint()
    const check = (ok, msg) => { if (!ok) problems.push(msg) }
    check(text.includes('Как считаются расходы'), 'Нет выноски о формуле')
    check(text.includes('Курсы, подписка и неполные данные'), 'Нет деталей формулы')
    check(text.includes('245 ₽') && text.includes('225 ₽') && text.includes('20 ₽'), 'Суммы не сошлись')
    check(!text.some(s => s.includes('(часть)') || s === 'нет оценки'), 'Текст смешан с суммой')
    const tooltip = [...buttons.entries()].find(([label]) => label.startsWith('Неполная оценка.') && label.includes('нет пары замеров'))
    check(!!tooltip, 'Не показывает неполноту в день с известным Codex')
    if (tooltip) {
      tooltip[1].onClick()
      await paint()
      check(text.some(s => s.startsWith('Неполная оценка.') && s.includes('нет пары замеров')), 'Значок не открывает пояснение')
    }
    expected.push('Как считаются расходы')
  }
  if (expected[0] === '--receipt') {
    expected.shift()
    const id = expected.shift()
    if(!buttons.get('Детали задачи ' + id)){tabsByGroup.get('Что показать в задачах')?.get('В ожидании')?.onClick();await paint()}
    const button = buttons.get('Детали задачи ' + id)
    if (!button) problems.push('нет деталей ' + id)
    else { button.onClick({ stopPropagation() {} }); await paint() }
    if (!text.includes('Квитанция задачи')) problems.push('нет квитанции')
    if (tabsByGroup.has('Что показать в блоке лимитов и очереди')) problems.push('вкладка очереди осталась')
  }
  for (const label of expected.length ? expected : ['Задачи', 'Планы']) {
    if (!text.includes(label)) problems.push('панель не показала: ' + label)
  }
  if (missing.size) console.log('нет файлов: ' + [...missing].join(', '))
  console.log(problems.length ? 'ПРОБЛЕМЫ:\n' + problems.join('\n') : 'ПРОБЛЕМ НЕТ')
  process.exit(problems.length ? 1 : 0)
}

main().catch(error => { console.log('стенд упал: ' + error.stack); process.exit(3) })
