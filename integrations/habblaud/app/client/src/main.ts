// Точка входа клиента: русский словарь загружается до построения интерфейса.
import { getLocale, registerDictionary } from '../../shared/i18n';
import { loadOfficeCast } from './world/office-cast';

const locale = getLocale();
void Promise.all([
  import('../../shared/locales/ru').then((m) => registerDictionary(locale, m.RU)).catch(() => undefined),
  new URLSearchParams(location.search).get("display") === "1" ? Promise.resolve() : loadOfficeCast(),
]).then(() => import('./app'))
  .then((app) => app.start());
