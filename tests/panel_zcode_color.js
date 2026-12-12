// Правило окраски подписки ZCode в рабочей панели (T-0167): план красится по
// давности остатка (plan_stale), расход — по давности журнала (stale). Свежий
// подарок выходных не должен выглядеть устаревшим из-за старого журнала запросов.
// node tests/panel_zcode_color.js plugins/balances-panel/client.js
'use strict'
const fs = require('fs')
const vm = require('vm')

const clientPath = process.argv[2]
const START = '/* zcode-colors:start */'
const END = '/* zcode-colors:end */'

const source = fs.readFileSync(clientPath, 'utf8')
const from = source.indexOf(START)
const to = source.indexOf(END)
if (from < 0 || to < 0 || to < from) {
  console.log('не найдены маркеры zcode-colors в ' + clientPath)
  process.exit(2)
}
const block = source.slice(from + START.length, to)
let zcodeColors
try {
  zcodeColors = vm.runInNewContext(block + '\nzcodeColors', {})
} catch (error) {
  console.log('правило не вычисляется: ' + error.message)
  process.exit(2)
}
if (typeof zcodeColors !== 'function') {
  console.log('в блоке zcode-colors нет функции zcodeColors')
  process.exit(2)
}

const AMBER = '#c08a1e'
const RED = '#c0473b'
const problems = []
const check = (name, actual, expected) => {
  const got = JSON.stringify(actual)
  const want = JSON.stringify(expected)
  if (got !== want) problems.push(`${name}: получено ${got}, ожидалось ${want}`)
}

// Сегодняшний случай: остаток плана свежий (13:53), журнал запросов старый (02:15).
check('свежий план при старом журнале', zcodeColors({ stale: true, plan_stale: false, blocked: false }),
  { plan: null, usage: AMBER })
// Всё свежее — подсказок об устаревании нет.
check('всё свежее', zcodeColors({ stale: false, plan_stale: false, blocked: false }),
  { plan: null, usage: null })
// Остаток в логе приложения устарел — предупреждаем именно план.
check('устарел остаток плана', zcodeColors({ stale: false, plan_stale: true, blocked: false }),
  { plan: AMBER, usage: null })
// Лимит исчерпан — и план, и расход красные, независимо от давности.
check('лимит исчерпан', zcodeColors({ stale: false, plan_stale: false, blocked: true }),
  { plan: RED, usage: RED })
// Источника нет (журнала ZCode нет) — окраски нет.
check('без источника', zcodeColors(null), { plan: null, usage: null })

if (problems.length) {
  console.log('ПРОБЛЕМЫ:\n' + problems.join('\n'))
  process.exit(1)
}
console.log('правило окраски ZCode: OK')
