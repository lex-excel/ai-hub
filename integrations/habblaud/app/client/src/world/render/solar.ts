// Солнце над Санкт-Петербургом (чистая математика, без сети): высота, восход, закат и гражданские
// сумерки по алгоритму NOAA. Все моменты считаются в UTC (мс), поэтому результат не зависит от
// часового пояса машины: офис всегда живёт по небу Петербурга.
//
// Широта 60° — отдельная забота: в июне солнце заходит всего на ~6.6° под горизонт (белые ночи), и
// ночь не может быть такой же тёмной, как в декабре. Поэтому наружу отдаётся ещё и «глубина ночи».

export interface GeoPoint {
  lat: number;
  lon: number;
}

/** Координаты офиса: Санкт-Петербург, Дворцовая площадь. */
export const SAINT_PETERSBURG: GeoPoint = { lat: 59.9343, lon: 30.3351 };

const RAD = Math.PI / 180;
const DEG = 180 / Math.PI;
const DAY_MS = 86_400_000;
/** Стандартная рефракция: восход/закат по верхнему краю диска. */
const SUNRISE_ZENITH = 90.833;
/** Гражданские сумерки: солнце на 6° под горизонтом. */
const CIVIL_ZENITH = 96;

const sin = (d: number): number => Math.sin(d * RAD);
const cos = (d: number): number => Math.cos(d * RAD);
const clamp = (v: number, a: number, b: number): number => (v < a ? a : v > b ? b : v);

/** Склонение солнца (градусы) и уравнение времени (минуты) для момента `utcMs`. */
function solarTerms(utcMs: number): { decl: number; eqtime: number } {
  const d = new Date(utcMs);
  const dayStart = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  const minutes = (utcMs - dayStart) / 60_000;
  const gamma = (2 * Math.PI / 365) * ((dayStart - Date.UTC(d.getUTCFullYear(), 0, 1)) / DAY_MS + (minutes - 720) / 1440);
  const g = gamma;
  const decl =
    0.006918 -
    0.399912 * Math.cos(g) +
    0.070257 * Math.sin(g) -
    0.006758 * Math.cos(2 * g) +
    0.000907 * Math.sin(2 * g) -
    0.002697 * Math.cos(3 * g) +
    0.00148 * Math.sin(3 * g);
  const eqtime =
    229.18 *
    (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g) - 0.014615 * Math.cos(2 * g) - 0.040849 * Math.sin(2 * g));
  return { decl: decl * DEG, eqtime };
}

/** Высота солнца над горизонтом в градусах (отрицательная — под горизонтом). */
export function sunAltitude(utcMs: number, p: GeoPoint = SAINT_PETERSBURG): number {
  const d = new Date(utcMs);
  const dayStart = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  const minutes = (utcMs - dayStart) / 60_000;
  const { decl, eqtime } = solarTerms(utcMs);
  // истинное солнечное время в минутах; угол часа в градусах
  const tst = minutes + eqtime + 4 * p.lon;
  const ha = (tst / 4 - 180) % 360;
  const cosZenith = sin(p.lat) * sin(decl) + cos(p.lat) * cos(decl) * cos(ha);
  return 90 - Math.acos(clamp(cosZenith, -1, 1)) * DEG;
}

/** Моменты солнечного дня (UTC, мс) для дня, содержащего `utcMs`. */
export interface SolarDay {
  /** Гражданский рассвет (солнце −6°). */
  dawn: number;
  sunrise: number;
  sunset: number;
  /** Конец гражданских сумерек (солнце −6°). */
  dusk: number;
  /** Солнечный полдень. */
  noon: number;
}

/**
 * События солнечного дня. Возвращает null, если для этой широты и даты восхода/заката нет (полярный
 * день или ночь) — Петербурга это не касается, но пусть не падает.
 */
export function solarDay(utcMs: number, p: GeoPoint = SAINT_PETERSBURG): SolarDay | null {
  const d = new Date(utcMs);
  const dayStart = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  const { decl, eqtime } = solarTerms(dayStart + 12 * 3_600_000);
  const noon = dayStart + (720 - 4 * p.lon - eqtime) * 60_000;
  const half = (zenith: number): number | null => {
    const c = (cos(zenith) - sin(p.lat) * sin(decl)) / (cos(p.lat) * cos(decl));
    if (!Number.isFinite(c) || c < -1 || c > 1) return null;
    return Math.acos(c) * DEG / 15; // часы
  };
  const dayHalf = half(SUNRISE_ZENITH);
  const civilHalf = half(CIVIL_ZENITH);
  if (dayHalf === null) return null;
  const sunrise = noon - dayHalf * 3_600_000;
  const sunset = noon + dayHalf * 3_600_000;
  // Гражданские сумерки: если их нет (около солнцестояния на 60°), растягиваем на 45 минут.
  const civil = civilHalf === null ? 0.75 : civilHalf;
  return { dawn: noon - civil * 3_600_000, sunrise, sunset, dusk: noon + civil * 3_600_000, noon };
}

/**
 * Ближайшая солнечная полночь к моменту `utcMs` (UTC, мс). По высоте солнца в ней определяется,
 * насколько тёмной выдастся ночь: в белые ночи солнце уходит под горизонт лишь на ~6.6°.
 */
export function nearestSolarMidnight(utcMs: number, p: GeoPoint = SAINT_PETERSBURG): number {
  const day = solarDay(utcMs, p);
  if (!day) return utcMs;
  const before = day.noon - 12 * 3_600_000;
  const after = day.noon + 12 * 3_600_000;
  return Math.abs(utcMs - before) <= Math.abs(utcMs - after) ? before : after;
}

/**
 * «Глубина ночи» 0..1: насколько тёмной может быть ночь. В декабре — 1 (солнце уходит на −53°), в
 * белые ночи в июне — около 0.25: небо остаётся светлым. Меняется плавно от ночи к ночи.
 */
export function nightDepth(utcMs: number, p: GeoPoint = SAINT_PETERSBURG): number {
  const midnight = nearestSolarMidnight(utcMs, p);
  const alt = sunAltitude(midnight, p);
  return clamp(-alt / 26, 0.2, 1);
}

/** Событие солнечного дня, в котором находится `utcMs`. */
export type SolarPhase = 'night' | 'dawn' | 'day' | 'dusk';

export interface SolarState {
  phase: SolarPhase;
  /** Отрезок [начало, конец) события и астрономические рамки дня. */
  from: number;
  to: number;
  day: SolarDay;
  /** Полночь, по которой меряется глубина ночи. */
  midnight: number;
}

/**
 * Где на солнечном дне находится момент `utcMs` (стыки: ночь → рассвет → день → сумерки → ночь).
 * Берётся один из трёх соседних солнечных дней, чтобы ночь после полуночи тоже нашлась.
 */
export function solarState(utcMs: number, p: GeoPoint = SAINT_PETERSBURG): SolarState | null {
  const days: SolarDay[] = [];
  for (let k = -1; k <= 1; k++) {
    const day = solarDay(utcMs + k * DAY_MS, p);
    if (day) days.push(day);
  }
  if (!days.length) return null;
  days.sort((a, b) => a.noon - b.noon);
  for (let i = 0; i < days.length; i++) {
    const d = days[i];
    const next = days[i + 1];
    if (utcMs >= d.dawn && utcMs < d.sunrise) return { phase: 'dawn', from: d.dawn, to: d.sunrise, day: d, midnight: d.noon + 12 * 3_600_000 };
    if (utcMs >= d.sunrise && utcMs < d.sunset) return { phase: 'day', from: d.sunrise, to: d.sunset, day: d, midnight: d.noon + 12 * 3_600_000 };
    if (utcMs >= d.sunset && utcMs < d.dusk) return { phase: 'dusk', from: d.sunset, to: d.dusk, day: d, midnight: d.noon + 12 * 3_600_000 };
    // ночь: от вечерних сумерек этого дня до рассвета следующего
    const end = next ? next.dawn : d.dawn + DAY_MS;
    if (utcMs >= d.dusk && utcMs < end) {
      return { phase: 'night', from: d.dusk, to: end, day: d, midnight: d.noon + 12 * 3_600_000 };
    }
  }
  return null;
}
