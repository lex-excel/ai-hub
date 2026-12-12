// Возврат к общему виду после бездействия: на втором мониторе офис живёт как живой экран.
// Если мышью, колесом, касанием или клавиатурой не пользуются заданное время, камера сама
// плавно встаёт на общий вид по центру (в городе — в центр на своём персонаже).
//
// Отсчёт времени идёт от последнего действия, поэтому любое движение сбрасывает таймер.
// Значение настройки — в минутах, 'off' выключает возврат. Смена настройки приходит событием
// `habblaud:idle-overview`: таймер пересчитывается сразу, не дожидаясь следующего движения.
// Логика без DOM: цель событий и таймеры внедряются, поэтому поведение проверяется тестом.

export type IdleOverviewMode = 'off' | '1' | '2' | '5' | '10';

/** Порог бездействия по режиму настройки; 0 — выключено. */
export const IDLE_OVERVIEW_MS: Record<IdleOverviewMode, number> = {
  off: 0,
  '1': 60_000,
  '2': 120_000,
  '5': 300_000,
  '10': 600_000,
};

/** Событие смены настройки: таймер бездействия пересчитывается сразу. */
export const IDLE_OVERVIEW_EVENT = 'habblaud:idle-overview';

/** Действия, которые считаются активностью пользователя. */
export const IDLE_OVERVIEW_ACTIVITY = ['pointermove', 'pointerdown', 'wheel', 'keydown', 'touchstart'] as const;

/** Порог в миллисекундах по выбранному режиму. */
export function idleOverviewMs(mode: IdleOverviewMode): number {
  return IDLE_OVERVIEW_MS[mode] ?? 0;
}

/** Цель событий: настоящий `window` в браузере или `EventTarget` в тесте. */
export type EventTargetLike = Pick<EventTarget, 'addEventListener' | 'removeEventListener'>;

export interface IdleOverviewOptions {
  /** Где слушать движения и событие смены настройки. */
  target: EventTargetLike;
  /** Текущий порог бездействия, мс; 0 — выключено. Читается перед каждым взводом таймера. */
  timeout: () => number;
  /** Можно ли сейчас возвращать камеру (не таймлапс, вкладка видна). */
  ready: () => boolean;
  /** Вернуть общий вид по центру. */
  reset: () => void;
}

/**
 * Сторож бездействия. `attach()` вешает слушатели и взводит таймер; `arm()` перезапускает
 * отсчёт (после смены настройки); `dispose()` снимает слушатели и таймер.
 */
export class IdleOverview {
  private timer: ReturnType<typeof setTimeout> | null = null;
  private attached = false;

  constructor(private readonly opts: IdleOverviewOptions) {}

  attach(): void {
    if (this.attached) return;
    this.attached = true;
    for (const type of IDLE_OVERVIEW_ACTIVITY) {
      this.opts.target.addEventListener(type, this.onActivity, { passive: true, capture: true });
    }
    this.opts.target.addEventListener(IDLE_OVERVIEW_EVENT, this.onSettingChanged);
    this.arm();
  }

  dispose(): void {
    if (!this.attached) return;
    this.attached = false;
    for (const type of IDLE_OVERVIEW_ACTIVITY) {
      this.opts.target.removeEventListener(type, this.onActivity, { capture: true });
    }
    this.opts.target.removeEventListener(IDLE_OVERVIEW_EVENT, this.onSettingChanged);
    this.stop();
  }

  /** Перезапустить отсчёт: используется и при смене настройки, и после каждого движения. */
  arm(): void {
    this.stop();
    if (!this.attached) return;
    const ms = this.opts.timeout();
    if (!(ms > 0)) return;
    this.timer = setTimeout(this.fire, ms);
  }

  private stop(): void {
    if (this.timer === null) return;
    clearTimeout(this.timer);
    this.timer = null;
  }

  private readonly onActivity = (): void => this.arm();

  private readonly onSettingChanged = (): void => this.arm();

  private readonly fire = (): void => {
    this.timer = null;
    // Настройку могли выключить, пока шёл отсчёт.
    if (!(this.opts.timeout() > 0)) return;
    if (!this.opts.ready()) {
      // Нечего сбрасывать сейчас (таймлапс, скрытая вкладка): ждём следующий порог.
      this.arm();
      return;
    }
    this.opts.reset();
  };
}
