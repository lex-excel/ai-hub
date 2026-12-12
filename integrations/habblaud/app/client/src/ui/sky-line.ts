// Подписи к состоянию неба для настроек (чистый текст, без DOM): «Сейчас: ночь · восход 09:59,
// закат 15:53 · световой день 5 ч 54 мин» и «Сезон: зима · по календарю». Разделитель « · »
// одинаков для всех языков, поэтому склеиваем готовые переведённые фрагменты.
// tr вызывается с литералом в каждой ветке: i18n-check находит тексты только так.
import { tr } from '../../../shared/i18n';
import type { DaylightMode, Season } from '../world/api';
import type { SkyPhase, SkyStatus } from '../world/render/sky';
import { formatClock } from './format';

/** "14:05" для дробного часа 0–24 (не зависит от часового пояса: это подпись, а не момент времени). */
export function clockText(hour: number): string {
  const total = Math.max(0, Math.round(hour * 60)) % 1440;
  return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
}

export function skyPhaseText(phase: SkyPhase): string {
  switch (phase) {
    case 'dawn':
      return tr('Amanhecer');
    case 'day':
      return tr('Dia');
    case 'dusk':
      return tr('Crepúsculo');
    default:
      return tr('Noite');
  }
}

export function seasonText(season: Season): string {
  switch (season) {
    case 'winter':
      return tr('Inverno');
    case 'spring':
      return tr('Primavera');
    case 'summer':
      return tr('Verão');
    default:
      return tr('Outono');
  }
}

/** Строка под переключателем «День и ночь». */
export function skyLine(st: SkyStatus, mode: DaylightMode): string {
  const parts: string[] = [];
  if (st.forced) {
    parts.push(tr('Agora {0} (hora da ligação)', [clockText(st.hour)]));
    parts.push(skyPhaseText(st.phase));
  } else {
    parts.push(tr('Agora: {0}', [skyPhaseText(st.phase)]));
  }

  if (st.sunrise !== null && st.sunset !== null) {
    parts.push(tr('nascer {0}, pôr {1}', [formatClock(st.sunrise, false), formatClock(st.sunset, false)]));
  } else {
    parts.push(tr('sem nascer nem pôr do sol nesta data'));
  }

  if (st.dayLength !== null) {
    const minutes = Math.round(st.dayLength / 60_000);
    parts.push(minutes < 60 ? tr('dia claro de {0} min', [minutes]) : tr('dia claro de {0} h {1} min', [Math.floor(minutes / 60), minutes % 60]));
  }

  if (st.phase === 'night' && st.whiteNight) parts.push(tr('noite branca'));
  if (mode === 'clock') parts.push(tr('pelo relógio do computador'));
  if (mode === 'day' || mode === 'night') parts.push(tr('modo fixo'));

  return parts.join(' · ');
}

/** Строка под переключателем «Сезон». */
export function seasonLine(st: SkyStatus): string {
  const name = seasonText(st.season);
  return `${tr('Estação: {0}', [name])} · ${st.seasonManual ? tr('escolhida manualmente') : tr('pelo calendário')}`;
}
