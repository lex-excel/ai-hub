// Клиентская часть «Продолжить в новом чате»: кнопка в поле ввода текущего чата
// (слот conversation.input.right — рядом с выбором модели и Send) и тот же пункт
// в меню «...» шапки как резервный путь. Берёт последний готовый handoff-блок из
// ответов ассистента (context-coach требует оформлять его как ```text) и открывает
// новый чат в том же workspace, вставив текст в черновик. Автоматической отправки
// нет — владелец видит промпт и отправляет сам.

window.__ModuleLoader__.load({
  id: '@local/dsh-continue-chat',
  factory(require) {
    const React = require('react')
    const h = React.createElement

    // Только блоки с языком text: context-coach задаёт именно такой формат,
    // а произвольные ```-блоки часто оказываются кодом.
    const TEXT_FENCE = /```text[ \t]*\r?\n([\s\S]*?)```/gi
    // Признак handoff: номер задачи T-XXXX или явное «Задача/Цель/Следующий шаг».
    const HANDOFF_HINT = /T-\d{3,}|Задача|Следующий шаг|Цель:/i
    const ACTION_ID = 'continue-chat.open'
    const ACTION_LABEL = 'Продолжить в новом чате'
    // Класс кнопки в поле ввода: стили живут в <style>, который рендерит сам
    // компонент, поэтому исчезают вместе с ним и не зависят от CSS-модулей хоста.
    const BUTTON_CLASS = 'dsh-continue-chat-button'

    /** Достаёт text-блоки из строки в порядке появления. */
    function textFences(text) {
      const found = []
      if (typeof text !== 'string' || text === '') return found
      TEXT_FENCE.lastIndex = 0
      let match
      while ((match = TEXT_FENCE.exec(text)) !== null) found.push(match[1].trim())
      return found
    }

    /** Склеивает текстовые блоки сообщения ассистента. */
    function messageText(event) {
      const content = event?.data?.message?.content
      if (!Array.isArray(content)) return ''
      return content
        .filter(block => block?.type === 'text' && typeof block.text === 'string')
        .map(block => block.text)
        .join('\n')
    }

    /**
     * Последний handoff из окна событий сессии.
     * Идём от конца: свежий перенос важнее старого. Сначала ищем блок с
     * признаком handoff, затем — просто последний text-блок.
     */
    function lastHandoff(entries) {
      let fallback
      for (let index = entries.length - 1; index >= 0; index -= 1) {
        const entry = entries[index]
        if (entry?.type !== 'event' || entry?.event?.type !== 'assistant/message') continue
        const fences = textFences(messageText(entry.event))
        for (let fence = fences.length - 1; fence >= 0; fence -= 1) {
          const text = fences[fence]
          if (HANDOFF_HINT.test(text)) return text
          if (fallback === undefined) fallback = text
        }
      }
      return fallback
    }

    /** Читает окно событий сессии, не падая на освобождённой или чужой сессии. */
    function handoffFor(ctx, sessionId) {
      try {
        const binding = ctx.sessions.binding(sessionId)
        if (binding === undefined) return undefined
        return lastHandoff(binding.eventSource.getSnapshot().entries)
      } catch (error) {
        console.warn('continue-chat: cannot read session events:', error)
        return undefined
      }
    }

    function continueInNewChat(ctx, sessionId) {
      const prompt = handoffFor(ctx, sessionId)
      if (prompt === undefined) {
        ctx.contextMenus.notify(
          'В этом чате нет готового handoff-блока ```text. Попросите модель подготовить перенос.',
          false,
        )
        return
      }
      // workspaceId не передаём: новый чат остаётся в текущем workspace.
      // whenDraftExists=append не стирает чужой черновик, если Harness
      // переиспользовал пустой чат с набранным текстом.
      ctx.uiWorkspace.startSession(undefined, { prompt, whenDraftExists: 'append' })
    }

    /** Стрелка, уходящая в новый кадр, — «продолжить в другом чате». */
    function ContinueIcon() {
      return h('svg', {
        viewBox: '0 0 16 16',
        width: 16,
        height: 16,
        fill: 'none',
        stroke: 'currentColor',
        strokeWidth: 1.4,
        strokeLinecap: 'round',
        strokeLinejoin: 'round',
        'aria-hidden': true,
        focusable: false,
      },
        h('path', { d: 'M8.5 2.75h3.25a1.5 1.5 0 0 1 1.5 1.5v7.5a1.5 1.5 0 0 1-1.5 1.5h-7a1.5 1.5 0 0 1-1.5-1.5v-2.5' }),
        h('path', { d: 'M2.75 8h5.5' }),
        h('path', { d: 'M6.5 5.75 8.75 8l-2.25 2.25' }),
      )
    }

    /**
     * Кнопка в поле ввода. Размер и посадка — как у кнопки «+» (28px, круг,
     * фон --dsw-specific-selector); цвета берутся из темы, поэтому светлая и
     * тёмная схемы подхватываются без отдельных правил.
     */
    function ContinueButton({ startNewChat }) {
      return h(React.Fragment, null,
        h('style', null, `
          .${BUTTON_CLASS} {
            display: grid;
            place-items: center;
            flex: none;
            width: 28px;
            height: 28px;
            padding: 0;
            border: none;
            border-radius: 999px;
            background: var(--dsw-specific-selector, var(--dsw-alias-button-tool-bar-fill-invisible, transparent));
            color: var(--dsw-alias-label-primary, currentColor);
            cursor: pointer;
          }
          .${BUTTON_CLASS}:hover {
            background: var(--dsw-alias-interactive-bg-hover-solid, var(--dsw-alias-button-floating-hover, var(--dsw-specific-selector, transparent)));
          }
          .${BUTTON_CLASS}:focus-visible {
            outline: 2px solid var(--dsw-focus-ring-color, var(--dsw-alias-border-selected, currentColor));
            outline-offset: 2px;
          }
        `),
        h('button', {
          type: 'button',
          className: BUTTON_CLASS,
          title: ACTION_LABEL,
          'aria-label': ACTION_LABEL,
          onClick: startNewChat,
        }, h(ContinueIcon)),
      )
    }

    return {
      inject: ['sessions', 'uiWorkspace', 'contextMenus', 'slots'],
      apply(ctx) {
        // Основной путь: кнопка всегда на виду в поле ввода открытого чата.
        // Слот conversation.input.right — list, scope session: получает sessionId.
        ctx.slots.inject('conversation.input.right', () => ctx.slots.register({
          name: 'conversation.input.right',
          id: 'continue-chat',
          order: 20,
          inject: sessionId => ({ startNewChat: () => continueInNewChat(ctx, sessionId) }),
        }, ContinueButton))

        // Резервный путь: тот же переход из меню «...» шапки чата.
        ctx.effect(
          () => ctx.contextMenus.register({
            id: 'continue-chat',
            target: 'sessionHeader',
            order: 50,
            resolve(target) {
              return [{
                id: ACTION_ID,
                label: ACTION_LABEL,
                run: () => continueInNewChat(ctx, target.sessionId),
              }]
            },
          }),
          'continue-chat: session header action',
        )
      },
    }
  },
})
