// Точка входа клиента: русский словарь загружается до построения интерфейса.
import { getLocale, registerDictionary } from '../../shared/i18n';

const locale = getLocale();
void import('../../shared/locales/ru')
  .then((m) => registerDictionary(locale, m.RU))
  .catch(() => undefined)
  .then(() => import('./app'))
  .then((app) => app.start());
