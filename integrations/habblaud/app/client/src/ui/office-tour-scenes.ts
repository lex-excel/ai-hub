import type { TourTarget } from '../world/api';

export const OFFICE_TOUR: readonly { seconds: number; target: TourTarget; label: string; title: string; caption: string; points: readonly string[] }[] = [
  { seconds: 8, target: 'overview', label: 'Общий вид', title: 'Перед встречей с поставщиком', caption: 'Руководителю закупок нужно быстро посмотреть, сколько товара заказали у поставщика и сколько он уже привёз.', points: [] },
  { seconds: 10, target: 'conductor', label: 'Управление · Координатор', title: 'Что поручили ИИ', caption: 'Решили сделать портал с историей заказов и поступлений за 36 месяцев. Координатор ведёт задачу, Аналитик разбирается, откуда брать цифры.', points: [] },
  { seconds: 10, target: 'work', label: 'Работа · Исполнение', title: 'Собираем портал', caption: 'Разработчик пишет программу, Техник настраивает её запуск на сервере, Дизайнер помогает сделать страницу удобной.', points: [] },
  { seconds: 10, target: 'work', label: 'Работа · Портал закупок', title: 'Что получилось', caption: 'Выбираем поставщика, раздел или категорию. Суммы в разных валютах показаны отдельно, вес — в килограммах. Документы можно выгрузить в Excel.', points: [] },
  { seconds: 11, target: 'auditor', label: 'Контроль · Аудитор', title: 'Перед запуском', caption: 'Аудитор сверяет цифры с исходными данными и проверяет доступы. Бэкапы следят за резервными копиями, чтобы при сбое данные можно было восстановить.', points: [] },
  { seconds: 10, target: 'directors', label: 'Кабинет директоров', title: 'Кто разрешает выпуск', caption: 'В тестовой версии сотрудник сам проверяет, удобно ли ему работать. После его согласия обновление выкладывают. Директора на карте — часть оформления.', points: [] },
  { seconds: 10, target: 'overview', label: 'Общий вид · Расходы', title: 'Сколько это экономит', caption: 'Сравниваем время на подготовку отчёта до и после запуска, учитываем затраты на ИИ. Агент «ИИ-модели» следит за тарифами и лимитами.', points: [] },
  { seconds: 9, target: 'overview', label: 'Общий вид · Итог', title: 'Что видно в офисе', caption: 'На карте видно, кто работает над задачей, кто проверяет результат и где ждут вашего решения.', points: ['Роль показывает, за что отвечает агент. Активная сессия — над чем он сейчас работает.'] },
];

export const OFFICE_TOUR_SECONDS = OFFICE_TOUR.reduce((total, scene) => total + scene.seconds, 0);

export function tourProgress(index: number, elapsedMs: number): number {
  const before = OFFICE_TOUR.slice(0, index).reduce((total, scene) => total + scene.seconds, 0);
  const duration = OFFICE_TOUR[index]?.seconds ?? 0;
  return Math.min(1, Math.max(0, (before + Math.min(duration, Math.max(0, elapsedMs) / 1000)) / OFFICE_TOUR_SECONDS));
}

export function tourStep(index: number, elapsedMs: number, playing: boolean): 'hold' | 'next' | 'finish' {
  if (!playing || elapsedMs < OFFICE_TOUR[index].seconds * 1000) return 'hold';
  return index + 1 < OFFICE_TOUR.length ? 'next' : 'finish';
}
