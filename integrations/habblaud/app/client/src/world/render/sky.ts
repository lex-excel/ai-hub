// Состояние неба для интерфейса (чистая функция, без DOM и сети): какая сейчас фаза, когда встаёт и
// садится солнце, сколько длится световой день и какой сейчас сезон. Считает по тем же модулям, что и
// рендер (solar.ts — реальное солнце Петербурга, daylight.ts — режимы и арт-кривая), чтобы подпись в
// настройках не расходилась с картинкой на экране.
import { seasonFor, type DaylightMode, type Season, type SeasonMode } from '../api';
import { FIXED_DAY_HOUR, FIXED_NIGHT_HOUR, phaseOf, wrapHour } from './daylight';
import { nightDepth, SAINT_PETERSBURG, solarDay, solarState, type GeoPoint } from './solar';

/** Фаза неба в том же смысле, что и у солнца: от гражданского рассвета до конца сумерек. */
export type SkyPhase = 'dawn' | 'day' | 'dusk' | 'night';

export interface SkyStatus {
  /** Час, который сейчас используется сценой (0–24): местные часы или принудительный из ссылки. */
  hour: number;
  phase: SkyPhase;
  /** Час задан ссылкой (`?hora=`): подпись не выдаёт его за реальное небо. */
  forced: boolean;
  /** Ночь светлая (белые ночи): солнце уходит под горизонт неглубоко. */
  whiteNight: boolean;
  /** Восход и закат текущего солнечного дня (UTC, мс) или null, если их нет. */
  sunrise: number | null;
  sunset: number | null;
  /** Длина светового дня (мс) или null. */
  dayLength: number | null;
  season: Season;
  /** Сезон выбран вручную, а не взят из календаря. */
  seasonManual: boolean;
}

/** Порог «белой ночи» по глубине ночи: в июне ≈0.25, в декабре 1. */
export const WHITE_NIGHT_DEPTH = 0.5;

/** Фаза арт-кривой (daylight.ts) в терминах неба. */
function scenePhase(hour: number): SkyPhase {
  switch (phaseOf(hour)) {
    case 'amanhecer':
      return 'dawn';
    case 'dia':
      return 'day';
    case 'entardecer':
      return 'dusk';
    default:
      return 'night';
  }
}

const localHour = (date: Date): number => date.getHours() + date.getMinutes() / 60 + date.getSeconds() / 3600;

/**
 * Статус неба на момент `date` для режима дня/ночи и режима сезона.
 *
 * `override` — час из ссылки (`?hora=`): он выше режима, как и в рендере. Восход и закат всегда
 * настоящие для текущей даты: подменённый час меняет только то, что показывает сцена.
 */
export function skyStatus(
  date: Date,
  mode: DaylightMode,
  override: number | null,
  seasonMode: SeasonMode | undefined,
  p: GeoPoint = SAINT_PETERSBURG,
): SkyStatus {
  const now = date.getTime();
  const day = solarDay(now, p);
  const depth = nightDepth(now, p);

  let hour: number;
  let phase: SkyPhase;
  let forced = false;
  if (override !== null && Number.isFinite(override)) {
    hour = wrapHour(override);
    phase = scenePhase(hour);
    forced = true;
  } else if (mode === 'auto') {
    hour = localHour(date);
    phase = solarState(now, p)?.phase ?? scenePhase(hour);
  } else if (mode === 'day' || mode === 'night') {
    hour = mode === 'day' ? FIXED_DAY_HOUR : FIXED_NIGHT_HOUR;
    phase = mode === 'day' ? 'day' : 'night';
  } else {
    hour = localHour(date);
    phase = scenePhase(hour);
  }

  return {
    hour,
    phase,
    forced,
    whiteNight: depth < WHITE_NIGHT_DEPTH,
    sunrise: day ? day.sunrise : null,
    sunset: day ? day.sunset : null,
    dayLength: day ? Math.max(0, day.sunset - day.sunrise) : null,
    season: seasonFor(seasonMode, date),
    seasonManual: seasonMode !== undefined && seasonMode !== 'auto',
  };
}
