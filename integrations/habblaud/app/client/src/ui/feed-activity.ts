import { getLocale } from '../../../shared/i18n';
import type { FeedItem } from '../../../shared/types';
import { describeWorkActivity } from '../activity-label';

const journalActions = new Map([
  ['Начата', 'Задача в работе'],
  ['Завершена', 'Задача выполнена'],
  ['Ошибка', 'Ошибка при выполнении задачи'],
]);

export function describeFeedActivity(item: FeedItem): string {
  const { activity } = item;
  if (getLocale() !== 'ru' || item.id.startsWith('social:')) return activity.text;
  if (item.journaled) {
    const separator = activity.text.indexOf(' · ');
    const status = journalActions.get(activity.text.slice(0, separator));
    return separator > 0 && status ? status + ' — ' + activity.text.slice(separator + 3) : activity.text;
  }
  return describeWorkActivity(activity);
}
