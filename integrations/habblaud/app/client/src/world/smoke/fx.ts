// Анимация курилки (united) — чистая логика без DOM: дым, голуби, гирлянда, мотыльки.
// Рисование — world/render/smokezone.ts.
import { mulberry32 } from '../../../../shared/hash';

/** Дым: пул фиксированный, без аллокаций в кадре. */
export class SmokePuffs {
  readonly cap: number;
  private n = 0;
  private readonly x: Float32Array;
  private readonly y: Float32Array;
  private readonly vx: Float32Array;
  private readonly vy: Float32Array;
  private readonly age: Float32Array;
  private readonly life: Float32Array;
  private readonly grow: Float32Array;

  constructor(cap = 160) {
    this.cap = cap;
    this.x = new Float32Array(cap);
    this.y = new Float32Array(cap);
    this.vx = new Float32Array(cap);
    this.vy = new Float32Array(cap);
    this.age = new Float32Array(cap);
    this.life = new Float32Array(cap);
    this.grow = new Float32Array(cap);
  }

  get count(): number {
    return this.n;
  }

  /** Клуб: `big` — выдох изо рта, иначе тонкая струйка с кончика сигареты. */
  puff(x: number, y: number, big: boolean, rng: () => number = Math.random): void {
    if (this.n >= this.cap) return;
    const i = this.n++;
    this.x[i] = x + (rng() - 0.5) * (big ? 3 : 1);
    this.y[i] = y;
    this.vx[i] = (rng() - 0.5) * (big ? 9 : 3);
    this.vy[i] = big ? -(9 + rng() * 7) : -(14 + rng() * 7);
    this.age[i] = 0;
    this.life[i] = big ? 2.4 + rng() * 1.2 : 0.9 + rng() * 0.5;
    this.grow[i] = big ? 4 : 1.6;
  }

  /** `windX` — боковой ветер (px/с). */
  update(dt: number, windX: number): void {
    let i = 0;
    while (i < this.n) {
      this.age[i] += dt;
      if (this.age[i] >= this.life[i]) {
        const last = --this.n;
        this.x[i] = this.x[last];
        this.y[i] = this.y[last];
        this.vx[i] = this.vx[last];
        this.vy[i] = this.vy[last];
        this.age[i] = this.age[last];
        this.life[i] = this.life[last];
        this.grow[i] = this.grow[last];
        continue;
      }
      this.x[i] += (this.vx[i] + windX) * dt;
      this.y[i] += this.vy[i] * dt;
      this.vx[i] *= 1 - 1.2 * dt;
      this.vy[i] += 2.2 * dt; // подъём замедляется
      i++;
    }
  }

  /** Параметры клуба `i` для рисования: положение, доля жизни 0..1 и конечный размер (px). */
  at(i: number): { x: number; y: number; k: number; grow: number } {
    return { x: this.x[i], y: this.y[i], k: this.age[i] / this.life[i], grow: this.grow[i] };
  }

  clear(): void {
    this.n = 0;
  }
}

export interface Pigeon {
  x: number;
  y: number;
  state: 'ground' | 'fly' | 'away';
  /** До какого момента (мс) держится текущая фаза. */
  until: number;
  phase: 'walk' | 'peck' | 'hop';
  dir: 1 | -1;
  vx: number;
  vy: number;
}

/** Голуби курилки: клюют, перепархивают — и срываются, когда кто-то подходит близко. */
export class Pigeons {
  private readonly birds: Pigeon[] = [];
  private readonly rng: () => number;

  constructor(
    count = 3,
    seed = 11,
    /** Зона выгула (px мира). */
    private readonly area: { x0: number; y0: number; x1: number; y1: number },
  ) {
    this.rng = mulberry32(seed);
    for (let i = 0; i < count; i++) this.birds.push(this.ground(0));
  }

  all(): readonly Pigeon[] {
    return this.birds;
  }

  private between(a: number, b: number): number {
    return a + this.rng() * (b - a);
  }

  private place(): { x: number; y: number } {
    const a = this.area;
    return { x: Math.round(this.between(a.x0, a.x1)), y: Math.round(this.between(a.y0, a.y1)) };
  }

  /** Голубь на земле в случайной точке зоны. */
  private ground(until: number): Pigeon {
    const p = this.place();
    return { x: p.x, y: p.y, state: 'ground', until, phase: this.rng() < 0.5 ? 'walk' : 'peck', dir: this.rng() < 0.5 ? 1 : -1, vx: 0, vy: 0 };
  }

  /**
   * Шаг логики. `people` — кого голуби боятся (px), `on` — курилка включена (выключенную зону они покидают).
   */
  update(now: number, dt: number, people: readonly { x: number; y: number }[], on = true): void {
    for (let i = 0; i < this.birds.length; i++) {
      const b = this.birds[i];
      if (b.state === 'away') {
        if (now >= b.until && on) {
          // возвращается только в спокойный момент
          if (!this.near(b, people, 70)) this.birds[i] = this.ground(now + this.between(600, 2200));
        }
        continue;
      }
      if (b.state === 'ground') {
        if (!on) {
          this.takeOff(b, 0, now);
          continue;
        }
        const near = this.near(b, people, 24);
        if (near) {
          this.takeOff(b, Math.sign(b.x - near.x) || 1, now);
          continue;
        }
        if (now >= b.until) {
          const r = this.rng();
          b.phase = r < 0.45 ? 'peck' : r < 0.85 ? 'walk' : 'hop';
          b.until = now + this.between(500, 1900);
          if (b.phase === 'hop') {
            // короткий перелёт: 8–18 px в сторону, с направлением
            const dx = this.between(8, 18) * (this.rng() < 0.5 ? -1 : 1);
            const dy = this.between(-6, 6);
            const a = this.area;
            b.x = Math.max(a.x0, Math.min(a.x1, Math.round(b.x + dx)));
            b.y = Math.max(a.y0, Math.min(a.y1, Math.round(b.y + dy)));
            b.dir = dx >= 0 ? 1 : -1;
            b.until = now + 420;
          } else if (b.phase === 'walk') {
            b.dir = this.rng() < 0.5 ? 1 : -1;
          }
        }
        continue;
      }
      // полёт: вверх и в сторону от людей, потом «за кадр»
      b.x += b.vx * dt;
      b.y += b.vy * dt;
      if (now >= b.until) {
        b.state = 'away';
        b.until = now + this.between(14_000, 38_000);
      }
    }
  }

  private near(b: Pigeon, people: readonly { x: number; y: number }[], r: number): { x: number; y: number } | null {
    let best: { x: number; y: number } | null = null;
    let bestD = r * r;
    for (const p of people) {
      const d = (p.x - b.x) ** 2 + (p.y - b.y) ** 2;
      if (d < bestD) {
        bestD = d;
        best = p;
      }
    }
    return best;
  }

  private takeOff(b: Pigeon, side: number, now: number): void {
    b.state = 'fly';
    b.phase = 'walk';
    b.dir = side >= 0 ? 1 : -1;
    b.vx = side * this.between(38, 62);
    b.vy = -this.between(46, 66);
    b.until = now + 2600;
  }
}

/** Провис гирлянды между двумя точками: `count` лампочек по квадратичной кривой с провисом `sag`. */
export function garlandPoints(a: { x: number; y: number }, b: { x: number; y: number }, sag: number, count: number, sway = 0): { x: number; y: number }[] {
  const out: { x: number; y: number }[] = [];
  const cx = (a.x + b.x) / 2;
  const cy = (a.y + b.y) / 2 + sag * 2;
  for (let i = 0; i < count; i++) {
    const t = (i + 0.5) / count;
    const mt = 1 - t;
    out.push({ x: mt * mt * a.x + 2 * mt * t * cx + t * t * b.x, y: mt * mt * a.y + 2 * mt * t * cy + t * t * b.y + Math.sin(t * Math.PI) * sway });
  }
  return out;
}

/** Точки самой проволоки: от `a` до `b` через провис. */
export function garlandWire(a: { x: number; y: number }, b: { x: number; y: number }, sag: number, sway = 0): { x: number; y: number }[] {
  return [a, ...garlandPoints(a, b, sag, 14, sway), b];
}

/** Положение мотылька `i` вокруг фонаря в момент `t` (сек). */
export function mothAt(t: number, i: number): { x: number; y: number; visible: boolean } {
  const p = i * 2.4;
  const a = t * (1.3 + i * 0.4) + p;
  const b = t * (2.1 + i * 0.3) + p * 1.7;
  return { x: Math.cos(a) * (5 + i * 2), y: Math.sin(b) * 3.6 - 2 + Math.cos(a * 0.7) * 1.5, visible: Math.sin(t * 9 + p) > -0.55 };
}
