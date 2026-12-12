// Клиентская часть автопоказа рабочей панели: когда в чате появляется сессия,
// правая панель раскрывается и показывает вкладку «Рабочая панель» (kind balances).
// Панель по умолчанию свёрнута в каждой новой сессии, поэтому без плагина её
// приходится открывать вручную в каждом новом чате и после запуска Harness.

window.__ModuleLoader__.load({
  id: '@local/dsh-rightbar-autoshow',
  factory() {
    // Вкладка, которую нужно показать. Её регистрирует @local/dsh-balances-panel.
    const KIND = 'balances'
    // Сессия публикуется до того, как её стор и место панели готовы принимать
    // навигацию, поэтому первая попытка может упасть — повторяем недолго.
    const RETRY_MS = 100
    const MAX_TRIES = 40

    return {
      inject: ['sidebarRight'],
      apply(ctx) {
        ctx.effect(() => {
          let stopped = false
          let timer = 0
          let tries = 0
          // Сессия, для которой панель уже открывали в этом запуске страницы.
          // undefined у `mounted` (глобальная панель, экран без чата) не сбрасывает
          // отметку: возврат в тот же чат не должен снова распахивать панель,
          // которую пользователь только что свернул.
          let handled

          const openPanel = () => {
            timer = 0
            if (stopped) return
            try {
              if (ctx.sidebarRight.isExpanded()) return
              ctx.sidebarRight.openTab(KIND)
            } catch (error) {
              if (tries < MAX_TRIES) {
                tries += 1
                timer = setTimeout(openPanel, RETRY_MS)
                return
              }
              // Вкладка панели не зарегистрирована или стор так и не появился:
              // раскрываем панель штатной страницей, лишь бы она была открыта.
              try {
                if (!ctx.sidebarRight.isExpanded()) ctx.sidebarRight.toggleExpanded()
              } catch (ignored) {
                // Панели некуда открываться — молча ждём следующую сессию.
              }
            }
          }

          const sync = () => {
            const current = ctx.sidebarRight.mounted.getSnapshot()
            if (current === undefined || current === handled) return
            handled = current
            tries = 0
            if (timer) { clearTimeout(timer); timer = 0 }
            openPanel()
          }

          const unsubscribe = ctx.sidebarRight.mounted.subscribe(sync)
          sync()
          return () => {
            stopped = true
            unsubscribe()
            if (timer) clearTimeout(timer)
          }
        }, 'rightbar-autoshow: open the panel for every chat')
      },
    }
  },
})
