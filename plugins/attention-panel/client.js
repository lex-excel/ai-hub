// Совместимость с установленными профилями DSH. Сборщик работает в index.js.
// Сигналы показывает balances-panel. Вторую вкладку не регистрируем.
window.__ModuleLoader__.load({
  id: '@local/dsh-attention-panel',
  factory() {
    return { inject: [], apply() {} }
  },
})
