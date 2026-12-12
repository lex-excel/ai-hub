/**
 * Context coach — следит за размером контекста и подсказывает, когда уходить
 * в новый чат с handoff-промтом.
 *
 * Плагин не делает модельных вызовов:
 *  - статическая секция системного промпта задаёт правила контекстной гигиены
 *    и формат handoff-промта (одна на агента, кэшируется провайдером);
 *  - dynamic runtime-context добавляет `<system-reminder>` только после
 *    перехода порога (warn/critical), поэтому снапшот не переписывается на
 *    каждом шаге и не рвёт кэш префикса.
 *
 * Регистрация — на agent.ctx в agent/created: живёт ровно столько, сколько
 * живёт агент, и не попадает в суб-агентов.
 */

const DEFAULTS = {
  warnTokens: 120000,
  criticalTokens: 200000,
  skipSubagents: true,
}

/** Порядок в блоке runtime-context: после sandbox/approval/working-directory. */
const CONTEXT_ORDER = 300

/** Порядок секции: рядом с plan/team policy, до справки по инструментам. */
const SECTION_ORDER = 650

const SECTION_TEXT = [
  'Контекстная гигиена (desktop):',
  '- Читай выборочно: сначала grep/glob, потом read с offset/limit; не выводи в контекст целые большие файлы,',
  '  дампы JSON и длинные логи.',
  '- Независимые вызовы инструментов объединяй в один шаг; проверяй целевыми тестами, а не полным прогоном.',
  '- Держи состояние задачи в карточке tasks/T-XXXX, а не в истории чата.',
  '- Когда runtime-контекст сообщает о пороге, заверши текущую подзадачу и выдай handoff:',
  '  одна строка «почему» и готовый промт в блоке ```text``` для вставки в новый чат.',
  '  В промте: номер задачи T-XXXX, что уже сделано, следующий шаг, какие файлы и карточки прочитать,',
  '  ограничения и уровень данных.',
].join('\n')

export const inject = ['systemPrompt', 'tokenMeter']

export function apply(ctx, config = {}) {
  const settings = {
    warnTokens: positive(config.warnTokens, DEFAULTS.warnTokens),
    criticalTokens: positive(config.criticalTokens, DEFAULTS.criticalTokens),
    skipSubagents: config.skipSubagents !== false,
  }
  if (settings.criticalTokens <= settings.warnTokens) {
    settings.criticalTokens = settings.warnTokens * 2
  }

  const seen = new WeakSet()

  ctx.on('agent/created', ({ agent }) => {
    if (!agent || !agent.ctx || !agent.session) return
    if (seen.has(agent)) return
    seen.add(agent)
    if (settings.skipSubagents && isSubagent(agent)) return

    try {
      const dispose = agent.ctx.effect(() => {
        const stopSection = agent.ctx.systemPrompt.section({
          name: 'context-coach:hygiene',
          order: SECTION_ORDER,
          interpolate: false,
          text: SECTION_TEXT,
        })
        const stopContext = agent.ctx.systemPrompt.context({
          name: 'context-coach',
          order: CONTEXT_ORDER,
          interpolate: false,
          text: () => reminder(ctx, agent, settings),
        })
        return () => {
          stopContext()
          stopSection()
        }
      })
      ctx.effect(() => dispose)
    } catch (error) {
      console.warn('[context-coach] не удалось подключиться к агенту:', error)
    }
  })
}

function isSubagent(agent) {
  try {
    const header = agent.session.header
    return header?.origin === 'subagent' || (Number(header?.delegationDepth) || 0) > 0
  } catch {
    return false
  }
}

function reminder(ctx, agent, settings) {
  let tokens = 0
  try {
    const measured = ctx.tokenMeter.measure(agent.session)
    tokens = Number(measured?.surfaceTokens) || 0
  } catch {
    return ''
  }
  if (!Number.isFinite(tokens) || tokens < settings.warnTokens) return ''

  const warnK = Math.round(settings.warnTokens / 1000)
  const criticalK = Math.round(settings.criticalTokens / 1000)

  if (tokens >= settings.criticalTokens) {
    return [
      `Контекст сессии перешёл критический порог ${criticalK}k токенов.`,
      'Не начинай новых правок и исследований. После текущего безопасного шага остановись',
      'и выдай владельцу handoff по формату из правил контекстной гигиены.',
      'Продолжение работы — только в новом чате.',
    ].join(' ')
  }

  return [
    `Контекст сессии перешёл порог ${warnK}k токенов.`,
    'Не начинай новых крупных работ. Когда текущая подзадача завершится, предложи владельцу',
    'новый чат и сразу дай handoff по формату из правил контекстной гигиены.',
  ].join(' ')
}

function positive(value, fallback) {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? Math.floor(number) : fallback
}
