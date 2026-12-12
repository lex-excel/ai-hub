// Рендер рабочей панели без Harness: мини-React с состоянием и эффектами читает
// storage/*.json как это делает Harness, обходит всё дерево и падает, если компонент
// бросил исключение или в style попал объект вместо значения (белая панель, 12.12.2026).
// node tests/panel_render.js plugins/balances-panel/client.js storage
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
  useRef: value => React.useState(() => ({ current: value }))[0],
  useMemo: factory => factory(),
  useCallback: fn => fn,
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
  let factory
  vm.runInNewContext(fs.readFileSync(clientPath, 'utf8'), {
    window: { __ModuleLoader__: { load(mod) { factory = mod.factory } } },
    console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {},
    document: { hidden: true, addEventListener() {}, removeEventListener() {} }, navigator: { clipboard: {} }, Intl, Date, Math, JSON,
    TextDecoder, TextEncoder, location: { href: 'http://127.0.0.1/', origin: 'http://127.0.0.1' },
    localStorage: { getItem: () => null, setItem() {} }, URL, Blob,
  }, { filename: clientPath })
  const mod = factory(name => (name === 'react' ? React : (() => { throw new Error('require ' + name) })))
  const apply = typeof mod.apply === 'function' ? mod.apply : (mod.plugin && mod.plugin.apply)
  if (!apply) { console.log('форма модуля: ' + Object.keys(mod || {}).join(',')); process.exit(2) }
  let Balances = null
  const register = (def, component) => {
    if (def && def.key === '@local/dsh-balances-panel' && component) Balances = component
    return () => {}
  }
  apply({
    effect(fn) { try { fn() } catch (error) { problems.push('effect: ' + error.message) } },
    slots: { register, inject(kind, make) { return make() } },
    sidebarRightTabs: { register: () => () => {} },
    sidebarRight: { openResource() {} },
    remote,
  })
  if (!Balances) { console.log('Balances не найден'); process.exit(2) }

  const sessionId = 'stand'
  for (let pass = 0; pass < 12; pass += 1) {
    dirty = false
    text.length = 0
    pending = []
    let tree
    try { tree = Balances({ remote, sessionId }) } catch (error) { problems.push('Balances: ' + error.message) }
    if (tree) render(tree, 'root')
    const effects = pending.slice()
    effects.forEach(fn => { try { fn() } catch (error) { problems.push('effect: ' + error.message) } })
    await flush()
    await flush()
    if (!dirty) break
  }

  const joined = text.filter(part => part.trim()).join(' ')
  console.log(`символов текста: ${joined.length}`)
  const expected = process.argv.slice(4)
  for (const label of expected.length ? expected : ['Задачи', 'Планы']) {
    if (!text.includes(label)) problems.push('панель не показала: ' + label)
  }
  if (missing.size) console.log('нет файлов: ' + [...missing].join(', '))
  console.log(problems.length ? 'ПРОБЛЕМЫ:\n' + problems.join('\n') : 'ПРОБЛЕМ НЕТ')
  process.exit(problems.length ? 1 : 0)
}

main().catch(error => { console.log('стенд упал: ' + error.stack); process.exit(3) })
