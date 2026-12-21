import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'

const docs = dirname(fileURLToPath(import.meta.url))
const hub = join(docs, '..', '..', '..')
const bookPath = join(docs, 'rules-sources.json')
const args = process.argv.slice(2)
const refresh = args[0] === '--refresh'
const expected = []
const usage = 'Запуск: node plugins/balances-panel/docs/rules-check.mjs [--refresh --expect <путь> [--expect <путь> ...]]'
if (args.length && !refresh) throw new Error(usage)
for (let i = 1; i < args.length; i += 2) {
  if (args[i] !== '--expect' || !args[i + 1] || args[i + 1].startsWith('--')) {
    throw new Error(usage)
  }
  if (expected.includes(args[i + 1])) throw new Error('Повтор источника в --expect: ' + args[i + 1])
  expected.push(args[i + 1])
}

const client = readFileSync(join(docs, '..', 'client.js'), 'utf8')
const start = client.indexOf('    const RULE_GROUPS =')
const end = client.indexOf('    function estimateRuleTokens', start)
if (start < 0 || end < 0) throw new Error('В client.js не найден каталог правил')
const { groups, presets } = runInNewContext(
  client.slice(start, end) + '\n;({ groups: RULE_GROUPS, presets: RULE_TOKEN_PRESETS })',
  {},
  { timeout: 100 },
)

const references = new Map()
function addReference(source, label) {
  if (!/^(?:[\w-]+\/)*[\w.-]+\.(?:md|json|ya?ml)$/.test(source)) {
    throw new Error('Ожидался относительный путь к источнику: ' + source)
  }
  if (!references.has(source)) references.set(source, new Set())
  references.get(source).add(label)
}
for (const [category, rules] of groups) {
  for (const [title, , ...sources] of rules) {
    if (!sources.length) throw new Error('У пункта нет источника: ' + title)
    for (const source of sources) addReference(source, category + ' / ' + title)
  }
}
for (const files of Object.values(presets)) {
  for (const source of files) {
    if (!references.has(source)) addReference(source, 'Бюджет инструкций')
  }
}

const readSource = (source) => {
  try {
    const content = readFileSync(join(hub, source), 'utf8').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n')
    return createHash('sha256').update(content).digest('hex')
  } catch (error) {
    throw new Error('Недоступен источник ' + source, { cause: error })
  }
}
const current = Object.fromEntries([...references.keys()].sort().map(source => [source, readSource(source)]))

let previous = {}
try {
  previous = JSON.parse(readFileSync(bookPath, 'utf8'))
} catch (error) {
  if (!refresh || error.code !== 'ENOENT') throw error
}
const changed = [...new Set([...Object.keys(current), ...Object.keys(previous)])]
  .filter(source => current[source] !== previous[source]).sort()

for (const source of changed) {
  const state = !Object.hasOwn(current, source) ? 'убран из каталога'
    : !Object.hasOwn(previous, source) ? 'новый источник' : 'изменился'
  console.log(source + ' (' + state + ')')
  for (const label of references.get(source) || []) console.log('  ' + label)
}
if (refresh) {
  const missing = changed.filter(source => !expected.includes(source))
  const extra = expected.filter(source => !changed.includes(source))
  if (!expected.length || missing.length || extra.length) {
    console.error('Отпечатки не записаны: --expect должен точно перечислять все изменившиеся источники после ручной сверки.')
    if (missing.length) console.error('Не указаны: ' + missing.join(', '))
    if (extra.length) console.error('Лишние: ' + extra.join(', '))
    process.exitCode = 1
  } else {
    writeFileSync(bookPath, JSON.stringify(current, null, 2) + '\n', 'utf8')
    console.log('Версии сверенных источников обновлены. Файлов: ' + changed.length)
  }
} else if (changed.length) {
  console.error('Сверьте затронутые формулировки и источники; для каждого изменившегося пути явно укажите --expect <путь> вместе с --refresh.')
  process.exitCode = 1
} else {
  console.log('Источники вкладки «Правила» актуальны. Проверено файлов: ' + references.size)
}
