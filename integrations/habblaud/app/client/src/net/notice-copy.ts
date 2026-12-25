import type { Notice, NoticeLevel } from '../../../shared/types';

// Совместимость с уже запущенным сервером: исправляем только старые системные
// шаблоны, не меняя статус, ссылки, пояснения и тексты других уведомлений.
const legacy = [
  ['success', /^✅ (.+?) завершил за (.+)$/u, '✅ $1: этап завершён · кабинет «$2»'],
  ['alert', /^✋ (.+?) ждёт вас в (.+?): ([\s\S]+)$/u, '✋ $1 ждёт вашего ответа · кабинет «$2»: $3'],
  ['info', /^👋 (.+?) входит в комнату (.+?)( \([^()]+\))?$/u, '👋 $1: вход в кабинет «$2»$3'],
  ['info', /^🚪 (.+?) завершил сессию$/u, '🚪 $1: сессия завершена'],
  ['info', /^⏳ (.+?) ждёт (?:shell|оболочку) в (.+?)(: [\s\S]+)?$/u, '⏳ $1 ждёт завершения команды · кабинет «$2»$3'],
  ['success', /^✅ (.+?): оболочка завершена в (.+?) — ([\s\S]+)$/u, '✅ $1: команда выполнена · кабинет «$2» · $3'],
  ['warn', /^❌ (.+?): сбой оболочки в (.+?) — ([\s\S]+)$/u, '❌ $1: ошибка команды · кабинет «$2» · $3'],
  ['alert', /^❓ (.+?) задаёт вопрос в (.+?): ([\s\S]+)$/u, '❓ $1: вопрос к вам · кабинет «$2»: $3'],
  ['alert', /^🔐 (.+?) запрашивает разрешение в (.+?): ([\s\S]+)$/u, '🔐 $1: нужно ваше разрешение · кабинет «$2»: $3'],
  ['success', /^📦 (.+?) передал (.+) для (.+)$/u, '📦 $1: результат передан · $2 (получатель: $3)'],
] satisfies readonly (readonly [NoticeLevel, RegExp, string])[];

export function normalizeLegacyNotice(notice: Notice): Notice {
  if (!notice.agentId || !notice.roomId || typeof notice.text !== 'string') return notice;
  for (const [level, pattern, replacement] of legacy) {
    if (notice.level !== level || !pattern.test(notice.text)) continue;
    return { ...notice, text: notice.text.replace(pattern, replacement) };
  }
  return notice;
}
