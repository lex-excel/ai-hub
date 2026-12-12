// Клиентская часть «T-XXXX в заголовок»: пункт в меню «...» шапки сессии.
// Ставит метку задачи в начало заголовка текущего чата через публичный
// session.rename (источник — явный пользовательский rename), чтобы tools/spend.py
// и рабочая панель относили расход к карточке без ручного меню.
//
// Данные только из публичных источников: текущий заголовок — проекция 'title'
// сессии (или строка списка сессий), список задач — storage/tasks.json, который
// собирает задание «AI-Hub tasks» (tools/balances.py --tasks-only). Своей БД нет.

window.__ModuleLoader__.load({
  id: '@local/dsh-session-task-label',
  factory() {
    const CONTRIBUTION_ID = 'session-task-label'
    const ACTION_ID = 'session-task-label.pick'
    const ACTION_LABEL = 'T-XXXX в заголовок'
    const CLEAR_ID = 'session-task-label.clear'
    const TASKS_PATH = 'storage/tasks.json'
    // Разделитель метки и прежнего заголовка. Такой же формат разбирается и
    // при повторном вызове, поэтому вторая метка не дублируется.
    const SEPARATOR = ' · '
    // Заголовок метки: T-0113, T-12345 — ровно один номер без хвоста.
    const LABEL_RE = /^(T-\d{4,})(?:\s*·\s*([\s\S]*))?$/
    const TASK_RE = /^T-\d{4,}$/
    const MAX_TASKS = 15
    const MAX_MENU_CHARS = 90
    // Незавершённые статусы — тот же порядок важности, что у сборщика
    // storage/tasks.json (tools/balances.py, OPEN_STATUSES).
    const OPEN_STATUSES = new Set([
      'BLOCKED', 'WAITING_APPROVAL', 'REVIEW', 'RUNNING', 'QUEUED', 'PLANNING', 'DEFERRED',
    ])

    /** Делит заголовок на метку и прежний текст: «T-0113 · было» → { label, rest }. */
    function splitLabel(title) {
      const text = typeof title === 'string' ? title.trim() : ''
      const match = LABEL_RE.exec(text)
      if (!match) return { label: null, rest: text }
      return { label: match[1], rest: (match[2] || '').trim() }
    }

    /** Собирает заголовок «T-XXXX · прежний текст», не теряя прежний текст. */
    function labeledTitle(title, taskId) {
      const rest = splitLabel(title).rest.replace(/\s+/g, ' ')
      return rest ? taskId + SEPARATOR + rest : taskId
    }

    /** Текущий заголовок из публичной проекции 'title', иначе из строки списка. */
    function currentTitle(ctx, sessionId, fallback) {
      try {
        const binding = ctx.sessions.binding(sessionId)
        if (binding !== undefined) {
          const face = binding.session?.projections?.faceOf?.('title')
          const value = typeof face?.getSnapshot === 'function' ? face.getSnapshot() : face
          if (typeof value === 'string' && value.trim() !== '') return value
        }
      } catch (error) {
        console.warn('session-task-label: cannot read title projection:', error)
      }
      try {
        const list = typeof ctx.sessions.list?.getSnapshot === 'function'
          ? ctx.sessions.list.getSnapshot()
          : undefined
        const row = list?.byId?.[sessionId]
        if (row !== undefined) {
          if (typeof row.title === 'string' && row.title.trim() !== '') return row.title
          if (typeof row.displayTitle === 'string' && row.displayTitle.trim() !== '') return row.displayTitle
        }
      } catch (error) {
        console.warn('session-task-label: cannot read session list row:', error)
      }
      return typeof fallback === 'string' ? fallback : ''
    }

    /** Текст результата Remote-вызова: строка, { text } или байты. */
    function extractText(result) {
      if (typeof result === 'string') return result
      if (!result || typeof result !== 'object') return ''
      if (typeof result.text === 'string') return result.text
      const inner = result.value && typeof result.value === 'object' ? result.value : null
      if (inner && typeof inner.text === 'string') return inner.text
      const bytes = result.data || (inner && inner.data)
      if (bytes) {
        try {
          return new TextDecoder('utf-8').decode(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes))
        } catch (error) {
          return ''
        }
      }
      return ''
    }

    function resultField(result, name) {
      if (!result || typeof result !== 'object') return undefined
      if (result[name] !== undefined) return result[name]
      const inner = result.value && typeof result.value === 'object' ? result.value : null
      return inner ? inner[name] : undefined
    }

    /**
     * Читает файл рабочей папки постранично: workspaceFiles.read отдаёт не
     * больше страницы строк. Потолок — 40 страниц: список задач панели
     * укладывается с запасом, а сбойный ответ не зацикливает меню.
     */
    async function readWorkspaceFile(remote, sessionId, path) {
      if (!remote?.workspaceFiles || typeof remote.workspaceFiles.read !== 'function') return ''
      const parts = []
      let offset = 1
      for (let page = 0; page < 40; page += 1) {
        const result = await Promise.resolve(remote.workspaceFiles.read(sessionId, path, { offset }))
        const text = extractText(result)
        if (text) parts.push(text)
        const lines = Number(resultField(result, 'lines')) || 0
        const eof = resultField(result, 'eof')
        if (!lines || eof !== false) break
        offset += lines
      }
      return parts.join('\n')
    }

    /** Открытые задачи сверху, затем свежие карточки (без повторов). */
    function taskChoices(data) {
      const items = []
      const seen = new Set()
      const push = (item) => {
        const id = item?.id
        if (typeof id !== 'string' || !TASK_RE.test(id) || seen.has(id)) return
        seen.add(id)
        items.push({ id, title: String(item.title || ''), status: String(item.status || '') })
      }
      const open = data?.open_tasks?.items
      if (Array.isArray(open)) open.forEach(push)
      const recent = data?.tasks?.items
      if (Array.isArray(recent)) recent.forEach(push)
      return items.slice(0, MAX_TASKS)
    }

    /** Подпись пункта меню: номер, название и статус для закрытых карточек. */
    function menuLabel(item) {
      const title = item.title.trim()
      const closed = item.status && !OPEN_STATUSES.has(item.status) ? ` (${item.status})` : ''
      const text = item.id + (title ? ' — ' + title : '') + closed
      return text.length > MAX_MENU_CHARS ? text.slice(0, MAX_MENU_CHARS - 1) + '…' : text
    }

    /** Понятная причина отказа хоста вместо английского текста. */
    function renameFailure(detail) {
      const text = String(detail || '')
      if (/already owned by an active write handle/i.test(text)) {
        return 'сессия уже открыта в другом окне — переименовать её можно только там, где она открыта (например, закройте чат в приложении Desktop и повторите)'
      }
      return text || 'хост отказал'
    }

    /** Переименование через публичный session.rename; ошибка не портит заголовок. */
    async function renameSession(ctx, sessionId, title) {
      let binding
      try {
        binding = ctx.sessions.binding(sessionId)
      } catch (error) {
        binding = undefined
      }
      if (binding === undefined) {
        ctx.contextMenus.notify('Сессия уже закрыта — заголовок не изменён.', false)
        return
      }
      try {
        const result = await binding.session.rename(title)
        if (result?.ok !== true) {
          const detail = result?.error?.message || result?.error?.code || 'хост отказал'
          ctx.contextMenus.notify(`Заголовок не изменён: ${renameFailure(detail)}`, false)
          return
        }
        ctx.contextMenus.notify(`Заголовок: ${result.value.title}`, true)
      } catch (error) {
        ctx.contextMenus.notify(
          `Заголовок не изменён: ${String(error?.message || error)}`,
          false,
        )
      }
    }

    /** Ставит метку выбранной задачи, сохраняя прежний заголовок суффиксом. */
    async function applyLabel(ctx, sessionId, taskId, fallbackTitle) {
      if (!TASK_RE.test(taskId)) {
        ctx.contextMenus.notify('Номер задачи должен выглядеть как T-0113.', false)
        return
      }
      const title = currentTitle(ctx, sessionId, fallbackTitle)
      const next = labeledTitle(title, taskId)
      if (title.trim() === next) {
        ctx.contextMenus.notify(`Метка уже стоит: ${next}`, true)
        return
      }
      await renameSession(ctx, sessionId, next)
    }

    /** Снимает метку, возвращая прежний заголовок. */
    async function clearLabel(ctx, sessionId, fallbackTitle) {
      const parsed = splitLabel(currentTitle(ctx, sessionId, fallbackTitle))
      if (parsed.label === null) {
        ctx.contextMenus.notify('В заголовке нет метки T-XXXX.', false)
        return
      }
      if (parsed.rest === '') {
        ctx.contextMenus.notify('В заголовке только метка — прежний заголовок не сохранён.', false)
        return
      }
      await renameSession(ctx, sessionId, parsed.rest)
    }

    /** Короткий текст причины для пункта меню. */
    function shortReason(text) {
      const value = String(text || '').replace(/\s+/g, ' ').trim()
      if (!value) return ''
      return value.length > 60 ? value.slice(0, 59) + '…' : value
    }

    /** Пункты меню: список задач из storage/tasks.json и снятие метки. */
    async function resolveActions(ctx, target) {
      const sessionId = target?.sessionId
      if (sessionId === undefined) return []
      const fallbackTitle = target?.displayTitle
      const parsed = splitLabel(currentTitle(ctx, sessionId, fallbackTitle))
      let data
      let readError = ''
      try {
        if (!ctx.remote?.workspaceFiles || typeof ctx.remote.workspaceFiles.read !== 'function') {
          readError = 'нет доступа remote.workspaceFiles'
        } else {
          const text = await readWorkspaceFile(ctx.remote, sessionId, TASKS_PATH)
          if (text) data = JSON.parse(text)
          else readError = 'файл пуст или недоступен'
        }
      } catch (error) {
        console.warn('session-task-label: cannot read task list:', error)
        readError = String(error?.message || error || 'ошибка чтения')
        data = undefined
      }
      const choices = taskChoices(data)
      const children = choices.map(item => ({
        id: `${ACTION_ID}.${item.id}`,
        label: menuLabel(item),
        run: () => applyLabel(ctx, sessionId, item.id, fallbackTitle),
      }))
      if (children.length === 0) {
        const reason = shortReason(readError)
        children.push({
          id: `${ACTION_ID}.empty`,
          label: data === undefined
            ? `нет storage/tasks.json${reason ? ' — ' + reason : ' — запустите задание «AI-Hub tasks»'}`
            : 'нет открытых задач',
          disabled: true,
        })
      }
      if (parsed.label !== null && parsed.rest !== '') {
        children.push({
          id: CLEAR_ID,
          label: `Снять метку ${parsed.label}`,
          separatorBefore: true,
          run: () => clearLabel(ctx, sessionId, fallbackTitle),
        })
      }
      return [{ id: ACTION_ID, label: ACTION_LABEL, children }]
    }

    return {
      inject: ['sessions', 'contextMenus', 'remote', 'remote.workspaceFiles'],
      apply(ctx) {
        // Резервный и единственный путь: меню «...» в шапке открытого чата.
        // Target sessionHeader отдаёт sessionId и displayTitle этой сессии.
        ctx.effect(
          () => ctx.contextMenus.register({
            id: CONTRIBUTION_ID,
            target: 'sessionHeader',
            order: 40,
            resolve: target => resolveActions(ctx, target),
          }),
          'session-task-label: session header action',
        )
      },
    }
  },
})
