import { describe, expect, it } from 'vitest';
import { OFFICE_TOUR, OFFICE_TOUR_SECONDS, tourProgress, tourStep } from './office-tour-scenes';

describe('демонстрация ИИ-офиса', () => {
  it('укладывает полный сценарий в 78 секунд и показывает три рабочие зоны', () => {
    expect(OFFICE_TOUR_SECONDS).toBe(78);
    expect(OFFICE_TOUR).toHaveLength(8);
    expect(OFFICE_TOUR.map(s => s.target)).toEqual(['overview', 'conductor', 'work', 'work', 'auditor', 'directors', 'overview', 'overview']);
  });
  it('плавно считает общий прогресс и ограничивает время сцен', () => {
    expect(tourProgress(0, -10)).toBe(0);
    expect(tourProgress(0, 4_000)).toBeCloseTo(4 / 78);
    expect(tourProgress(0, 99_000)).toBeCloseTo(8 / 78);
    expect(tourProgress(1, 0)).toBeCloseTo(8 / 78);
    expect(tourProgress(7, 9_000)).toBe(1);
  });
  it('не подставляет рабочие данные и объясняет человеческое согласование', () => {
    const text = OFFICE_TOUR.map(s => s.caption).join(' ');
    expect(text).toContain('После его согласия обновление выкладывают');
    expect(text).toContain('тарифами и лимитами');
    expect(OFFICE_TOUR[7].caption).toContain('где ждут вашего решения');
    expect(text).not.toMatch(/T-\d{4}|%|\b\d{4}-\d\d-\d\d\b/);
  });
  it('возвращает в офис по завершении финальной сцены только при воспроизведении', () => {
    expect(tourStep(0, 8_000, true)).toBe('next');
    expect(tourStep(7, 8_999, true)).toBe('hold');
    expect(tourStep(7, 9_000, false)).toBe('hold');
    expect(tourStep(7, 9_000, true)).toBe('finish');
  });
  it('объясняет пример разработки портала без настоящих показателей', () => {
    expect(OFFICE_TOUR[3].caption).toContain('Документы можно выгрузить в Excel');
    expect(OFFICE_TOUR[7].points).toHaveLength(1);
    expect(OFFICE_TOUR[3]).toMatchObject({ title: 'Что получилось', points: [] });
  });
});
