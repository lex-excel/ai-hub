// Хост собирает сигналы для пульта в balances-panel/client.js.
// Клиент не запускает процессы. Команда now --dashboard выполняется здесь.
//
// Контракт снимка:
//   { schema, ok, checked_at, source, root, took_ms, count, items: [...], receipts?: { T-id: { runs, truncated } }, error? }
// Пункт: id, title, status, priority, kind, reason, recommendation, action,
//        age_days, score — как в tools/attention.py.
// Ошибка запуска Python не роняет панель: причина и подсказка попадают в error,
// пульт предупреждает о недоступности свежего снимка.
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdir, rename, unlink, writeFile } from 'node:fs/promises'
import { dirname, isAbsolute, join, resolve } from 'node:path'

const DEFAULT_PYTHON = 'python'
const DEFAULT_LIMIT = 20
const DEFAULT_INTERVAL_SECONDS = 30
const DEFAULT_TIMEOUT_SECONDS = 20
const DEFAULT_OUTPUT = 'storage/attention.json'
// Потолки чтения вывода: hub.py now печатает JSON на несколько килобайт,
// а сбойный Python может вылить в stderr что угодно — панель не должна
// съесть память приложения.
const MAX_STDOUT_BYTES = 2 * 1024 * 1024
const MAX_STDERR_BYTES = 16 * 1024
const MAX_STDERR_IN_SNAPSHOT = 4000
const SNAPSHOT_SCHEMA = 1

function stringOf(value) {
  return typeof value === 'string' ? value.trim() : ''
}

function integerOf(value, fallback, min, max) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return fallback
  const number = Math.round(value)
  if (number < min || number > max) return fallback
  return number
}

function messageOf(error) {
  if (!error) return 'неизвестная ошибка'
  if (typeof error === 'string') return error
  return String(error.message || error)
}

function readSettings(config) {
  const raw = config && typeof config === 'object' && !Array.isArray(config) ? config : {}
  return {
    root: stringOf(raw.root),
    python: stringOf(raw.python) || DEFAULT_PYTHON,
    limit: integerOf(raw.limit, DEFAULT_LIMIT, 1, 500),
    intervalSeconds: integerOf(raw.intervalSeconds, DEFAULT_INTERVAL_SECONDS, 5, 3600),
    timeoutSeconds: integerOf(raw.timeoutSeconds, DEFAULT_TIMEOUT_SECONDS, 3, 300),
    output: stringOf(raw.output) || DEFAULT_OUTPUT,
  }
}

function commandOf(settings) {
  return `${settings.python} tools/hub.py now --dashboard --json --limit ${settings.limit}`
}

/**
 * Корень хаба: явный config.root, затем AI_HUB_ROOT, затем вверх от каталога
 * процесса. Признак хаба — tools/hub.py: подменять корень догадкой нельзя,
 * иначе панель молча покажет чужой каталог.
 */
function findHubRoot(settings) {
  const candidates = []
  const push = (value) => {
    const text = stringOf(value)
    if (text) candidates.push(text)
  }
  push(settings.root)
  push(process.env.AI_HUB_ROOT)
  let directory = process.cwd()
  for (let depth = 0; depth < 8; depth += 1) {
    candidates.push(directory)
    const parent = dirname(directory)
    if (parent === directory) break
    directory = parent
  }
  const seen = new Set()
  for (const candidate of candidates) {
    const root = isAbsolute(candidate) ? resolve(candidate) : resolve(process.cwd(), candidate)
    const key = root.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    try {
      if (existsSync(join(root, 'tools', 'hub.py'))) return { root }
    } catch (error) {
      // Каталог без прав чтения — просто следующий кандидат.
    }
  }
  return {
    error: {
      code: 'root-not-found',
      message: 'Не найден корень хаба: в кандидатах нет tools/hub.py',
      hint: `Задайте config.root в cordis.patch.yml плагина (сейчас: ${settings.root || 'не задан'}) `
        + 'или переменную окружения AI_HUB_ROOT.',
    },
  }
}

function textOf(value) {
  return typeof value === 'string' ? value : ''
}

function finiteOf(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

/**
 * Оставляет в снимке только поля контракта: панель не должна зависеть от
 * посторонних ключей ответа и от порядка, в котором они пришли.
 */
function normalizeItems(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('ответ не JSON-объект')
  }
  if (!Array.isArray(payload.items)) throw new Error('в ответе нет массива items')
  const items = []
  for (const entry of payload.items) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue
    const id = stringOf(entry.id)
    if (!id) continue
    items.push({
      id,
      title: textOf(entry.title),
      project: textOf(entry.project),
      goal: textOf(entry.goal),
      checks: textOf(entry.checks),
      status: textOf(entry.status),
      priority: stringOf(entry.priority) || 'normal',
      kind: textOf(entry.kind),
      reason: textOf(entry.reason),
      recommendation: textOf(entry.recommendation),
      action: textOf(entry.action),
      age_days: finiteOf(entry.age_days),
      score: finiteOf(entry.score),
    })
  }
  return items
}

function decodeChunks(chunks) {
  try {
    return Buffer.concat(chunks).toString('utf8')
  } catch (error) {
    return ''
  }
}

export function normalizeReceipts(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  const entries = []
  for (const [id, receipt] of Object.entries(value)) {
    if (!/^T-\d{4,}$/.test(id) || !Array.isArray(receipt?.runs)) continue
    const runs = []
    for (const run of receipt.runs.slice(0, 5)) {
      if (!run || typeof run !== 'object' || !/^[A-Za-z0-9_-]{1,120}$/.test(String(run.id || ''))) continue
      const safe = { id: run.id, ok: run.ok === true }
      for (const key of ['route', 'model', 'worker', 'effort', 'part_id']) {
        if (typeof run[key] === 'string' && /^[A-Za-z0-9_./:+-]{1,120}$/.test(run[key])) safe[key] = run[key]
      }
      if (typeof run.why === 'string') safe.why = run.why.slice(0, 250)
      if (['settled', 'pending_reconciliation', 'released'].includes(run.accounting)) safe.accounting = run.accounting
      for (const key of ['actual_rub', 'reserved_rub']) {
        if (Number.isFinite(run[key]) && run[key] >= 0 && run[key] <= 1e9) safe[key] = run[key]
      }
      runs.push(safe)
    }
    if (runs.length) entries.push([id, { runs, truncated: receipt.truncated === true || receipt.runs.length > 5 }])
  }
  return Object.fromEntries(entries)
}

function baseSnapshot(settings, startedAt) {
  return {
    schema: SNAPSHOT_SCHEMA,
    ok: false,
    checked_at: new Date().toISOString(),
    source: commandOf(settings),
    root: null,
    took_ms: Math.max(0, Date.now() - startedAt),
    count: 0,
    items: [],
  }
}

function failureSnapshot(settings, startedAt, error) {
  return { ...baseSnapshot(settings, startedAt), error }
}

/**
 * Один запуск `hub.py now`. Промис всегда разрешается снимком: падение Python,
 * таймаут и мусор в stdout становятся полем error, а не исключением.
 */
function runHubNow(settings, root, control) {
  const startedAt = Date.now()
  const source = commandOf(settings)
  let child
  try {
    child = spawn(settings.python, ['tools/hub.py', 'now', '--dashboard', '--json', '--limit', String(settings.limit)], {
      cwd: root,
      windowsHide: true,
      // hub.py сам переводит stdout в UTF-8, но до его main() ошибки импорта
      // печатаются кодировкой консоли — просим UTF-8 заранее.
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
      stdio: ['ignore', 'pipe', 'pipe'],
    })
  } catch (error) {
    // Синхронный отказ spawn (неверные аргументы, запрет политики) — тоже
    // причина в снимке, а не исключение из плагина.
    const snapshot = failureSnapshot(settings, startedAt, {
      code: 'python-spawn-failed',
      message: `Не удалось запустить Python (${settings.python}): ${messageOf(error)}`,
      hint: 'Проверьте config.python в cordis.patch.yml плагина и доступность интерпретатора.',
      exit_code: null,
      stderr: '',
    })
    return Promise.resolve({ ...snapshot, root })
  }
  control.child = child

  return new Promise((settle) => {
    let finished = false
    let timedOut = false
    const stdout = []
    const stderr = []
    let stdoutBytes = 0
    let stderrBytes = 0

    const finish = (snapshot) => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      clearTimeout(hardTimer)
      if (control.child === child) control.child = null
      settle({ ...snapshot, root })
    }

    const timeoutSnapshot = () => {
      const stderrText = decodeChunks(stderr).trim().slice(0, MAX_STDERR_IN_SNAPSHOT)
      return failureSnapshot(settings, startedAt, {
        code: 'timeout',
        message: `Python не ответил за ${settings.timeoutSeconds} с`,
        hint: `Проверьте команду вручную в корне хаба: ${source}`,
        exit_code: null,
        stderr: stderrText,
      })
    }

    const timer = setTimeout(() => {
      timedOut = true
      try {
        child.kill()
      } catch (error) {
        // Процесс уже завершился — ждём close.
      }
    }, settings.timeoutSeconds * 1000)
    // Если kill не подействовал, снимок с причиной всё равно нужен:
    // иначе панель осталась бы без обновлений навсегда.
    const hardTimer = setTimeout(() => finish(timeoutSnapshot()), (settings.timeoutSeconds + 5) * 1000)

    child.stdout.on('data', (chunk) => {
      if (stdoutBytes >= MAX_STDOUT_BYTES) return
      stdout.push(chunk)
      stdoutBytes += chunk.length
    })
    child.stderr.on('data', (chunk) => {
      if (stderrBytes >= MAX_STDERR_BYTES) return
      stderr.push(chunk)
      stderrBytes += chunk.length
    })

    child.on('error', (error) => {
      const missing = error && error.code === 'ENOENT'
      finish(failureSnapshot(settings, startedAt, {
        code: missing ? 'python-not-found' : 'python-spawn-failed',
        message: missing
          ? `Python не найден: ${settings.python}`
          : `Не удалось запустить Python (${settings.python}): ${messageOf(error)}`,
        hint: 'Укажите интерпретатор в cordis.patch.yml плагина (config.python, например C:/Python312/python.exe) '
          + 'или добавьте Python в PATH.',
        exit_code: null,
        stderr: '',
      }))
    })

    child.on('close', (code, signal) => {
      const stderrText = decodeChunks(stderr).trim()
      if (timedOut) {
        finish(timeoutSnapshot())
        return
      }
      if (code !== 0) {
        finish(failureSnapshot(settings, startedAt, {
          code: 'python-failed',
          message: `hub.py now завершился с кодом ${code}${signal ? ` (${signal})` : ''}`,
          hint: 'Причина — в stderr ниже. Повторите команду в терминале в корне хаба, чтобы увидеть полный след.',
          exit_code: code,
          stderr: stderrText.slice(0, MAX_STDERR_IN_SNAPSHOT),
        }))
        return
      }
      let payload
      try {
        payload = JSON.parse(decodeChunks(stdout))
      } catch (error) {
        finish(failureSnapshot(settings, startedAt, {
          code: 'bad-json',
          message: `hub.py now вернул не JSON: ${messageOf(error)}`,
          hint: `Проверьте команду вручную: ${source}`,
          exit_code: 0,
          stderr: stderrText.slice(0, MAX_STDERR_IN_SNAPSHOT),
        }))
        return
      }
      let items
      try {
        items = normalizeItems(payload)
      } catch (error) {
        finish(failureSnapshot(settings, startedAt, {
          code: 'bad-contract',
          message: `Ответ hub.py now не по контракту: ${messageOf(error)}`,
          hint: 'Ожидается {"count": N, "items": [...]} от tools/attention.py.',
          exit_code: 0,
          stderr: stderrText.slice(0, MAX_STDERR_IN_SNAPSHOT),
        }))
        return
      }
      finish({
        schema: SNAPSHOT_SCHEMA,
        ok: true,
        checked_at: new Date().toISOString(),
        source,
        root,
        took_ms: Math.max(0, Date.now() - startedAt),
        count: items.length,
        items,
        receipts: normalizeReceipts(payload.receipts),
      })
    })
  })
}

/**
 * Атомарная запись снимка: клиент в любой момент видит либо старый файл,
 * либо новый, но не половину. На Windows rename поверх существующего файла
 * может кратко упасть (файл открыт читателем) — повторяем.
 */
async function writeSnapshot(file, snapshot) {
  const text = `${JSON.stringify(snapshot, null, 2)}\n`
  await mkdir(dirname(file), { recursive: true })
  const temporary = `${file}.${process.pid}.tmp`
  await writeFile(temporary, text, 'utf8')
  for (let attempt = 0; ; attempt += 1) {
    try {
      await rename(temporary, file)
      return
    } catch (error) {
      if (attempt >= 20) {
        await unlink(temporary).catch(() => {})
        throw error
      }
      await new Promise((wake) => setTimeout(wake, 25))
    }
  }
}

export function apply(ctx, config) {
  const settings = readSettings(config)
  const outputFile = (root) => (isAbsolute(settings.output) ? settings.output : resolve(root, settings.output))
  const logger = () => {
    try {
      return ctx.logger && typeof ctx.logger.warn === 'function' ? ctx.logger : null
    } catch (error) {
      return null
    }
  }
  // Журнал DSH не должен ломать сборщик: любая ошибка логирования глотается.
  const say = (level, text) => {
    try {
      const target = logger()
      if (target && typeof target[level] === 'function') target[level](`attention-panel: ${text}`)
      else if (typeof console[level] === 'function') console[level](`attention-panel: ${text}`)
    } catch (error) {
      // Ничего: сообщение уже некуда деть.
    }
  }
  const logged = new Map()
  // Одинаковый сбой не должен заливать журнал DSH: не чаще раза в 5 минут.
  const warnOnce = (key, text) => {
    const now = Date.now()
    if (now - (logged.get(key) || 0) < 5 * 60 * 1000) return
    logged.set(key, now)
    say('warn', text)
  }

  ctx.effect(() => {
    let stopped = false
    let running = false
    let timer = 0
    let firstSuccess = false
    const control = { child: null }

    const tick = async () => {
      if (stopped || running) return
      running = true
      try {
        const found = findHubRoot(settings)
        if (found.error) {
          warnOnce('root', `${found.error.message}. ${found.error.hint}`)
          return
        }
        const snapshot = await runHubNow(settings, found.root, control)
        if (stopped) return
        try {
          await writeSnapshot(outputFile(found.root), snapshot)
        } catch (error) {
          warnOnce('write', `не удалось записать снимок очереди: ${messageOf(error)}`)
          return
        }
        if (snapshot.ok === true) {
          if (!firstSuccess) {
            firstSuccess = true
            say('info', `очередь внимания собирается: ${snapshot.count} пункт(ов), ${snapshot.took_ms} мс`)
          }
        } else if (snapshot.error) {
          warnOnce(snapshot.error.code, `${snapshot.error.code}: ${snapshot.error.message}`)
        }
      } catch (error) {
        // Таймер вызывает tick через void: необработанный отказ стал бы
        // невидимым, а панель — молча устаревшей.
        warnOnce('tick', `сбой сборщика очереди: ${messageOf(error)}`)
      } finally {
        running = false
      }
    }

    timer = setInterval(() => {
      void tick()
    }, settings.intervalSeconds * 1000)
    void tick()

    return () => {
      stopped = true
      if (timer) clearInterval(timer)
      const child = control.child
      control.child = null
      if (child) {
        try {
          child.kill()
        } catch (error) {
          // Процесс уже завершился.
        }
      }
    }
  }, 'attention-panel: collect hub attention queue')
}
