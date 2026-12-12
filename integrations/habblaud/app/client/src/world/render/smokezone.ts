// Курилка у входа (united): то, что движется, — дым сигарет и пепельницы, гирлянда, голуби и мотыльки
// у фонаря. Логика — world/smoke/fx.ts; здесь только рисование.
import type { Pose } from '../../art/api';
import { mulberry32 } from '../../../../shared/hash';
import type { Character } from '../sim/character';
import type { Sim } from '../sim/sim';
import { ASHTRAY_AT, LANTERN_HEAD, SMOKE_TILES } from '../smoke/zone';
import { garlandPoints, garlandWire, mothAt, Pigeons, SmokePuffs } from '../smoke/fx';
import { glowSprite } from './props';

const BULBS = ['#ffd75e', '#ff8a5c', '#7fe3ff', '#a6f08a'] as const;
/** Гирлянда: фонарь → стенд → стена здания. */
const WIRE: readonly [readonly [{ x: number; y: number }, { x: number; y: number }], readonly [{ x: number; y: number }, { x: number; y: number }]] = [
  [LANTERN_HEAD, { x: -42, y: 164 }],
  [{ x: -42, y: 164 }, { x: -3, y: 178 }],
];
const SMOKE_TONES = ['rgba(236,239,246,0.85)', 'rgba(222,227,237,0.6)', 'rgba(206,212,225,0.38)', 'rgba(190,197,212,0.18)'] as const;

/** Кончик сигареты: у рта в затяжке, иначе в опущенной руке. */
export function cigaretteTip(ch: { x: number; y: number; dir: string; pose: Pose; seated: boolean }): { x: number; y: number } {
  const side = ch.dir === 'left' || ch.dir === 'right';
  const drop = ch.seated ? 4 : 0;
  if (ch.pose === 'smoke') {
    if (side) return { x: ch.x + (ch.dir === 'left' ? -8 : 8), y: ch.y - 19 + drop };
    return { x: ch.x + (ch.dir === 'up' ? 4 : 0), y: ch.y - 19 + drop };
  }
  if (ch.dir === 'up') return { x: ch.x + 6, y: ch.y - 11 + drop };
  return side ? { x: ch.x + (ch.dir === 'left' ? -6 : 6), y: ch.y - 12 + drop } : { x: ch.x + 5, y: ch.y - 12 + drop };
}

/** Рот персонажа (отсюда выдох). */
function mouthOf(ch: Character): { x: number; y: number } {
  const dx = ch.dir === 'left' ? -4 : ch.dir === 'right' ? 4 : 0;
  return { x: ch.x + dx, y: ch.y - 18 + (ch.seated ? 4 : 0) };
}

interface Tracked {
  pose: Pose;
  /** Следующая струйка с кончика (мс). */
  puffAt: number;
}

export class SmokeZoneFx {
  private readonly puffs = new SmokePuffs(180);
  private readonly pigeons = new Pigeons(3, 11, { x0: (SMOKE_TILES.x0 + 1) * 16, y0: 14 * 16, x1: (SMOKE_TILES.x1 - 1) * 16, y1: 17 * 16 + 8 });
  private readonly seen = new Map<string, Tracked>();
  /** Выдохи: клубы по одному каждые ~110 мс. */
  private readonly exhales: { id: string; at: number; left: number }[] = [];
  private ashAt = 0;
  private rng = mulberry32(0xc1a6);
  private frames: HTMLCanvasElement[] | null = null;

  update(sim: Sim, now: number, dt: number, on: boolean): void {
    if (!on) {
      this.puffs.clear();
      this.exhales.length = 0;
      this.seen.clear();
      return;
    }
    const people: { x: number; y: number }[] = [];
    for (const ch of sim.chars.values()) {
      if (ch.gone || ch.inside) continue;
      if (ch.x > 0) {
        this.seen.delete(ch.id);
        continue;
      }
      people.push(ch);
      const t = this.seen.get(ch.id);
      const smoking = ch.held === 'cigarette';
      if (!smoking) {
        if (t && t.pose === 'smoke') this.seen.delete(ch.id);
        else if (t) t.pose = ch.pose;
        continue;
      }
      if (t && t.pose === 'smoke' && ch.pose !== 'smoke') this.exhales.push({ id: ch.id, at: now + 260, left: 5 });
      const cur = t ?? { pose: ch.pose, puffAt: now + 600 };
      cur.pose = ch.pose;
      if (ch.pose !== 'smoke' && now >= cur.puffAt) {
        const tip = cigaretteTip(ch);
        this.puffs.puff(tip.x, tip.y, false, this.rng);
        cur.puffAt = now + 900 + this.rng() * 900;
      }
      this.seen.set(ch.id, cur);
    }
    let n = 0;
    for (const e of this.exhales) {
      if (now < e.at) {
        this.exhales[n++] = e;
        continue;
      }
      const ch = sim.chars.get(e.id);
      if (!ch || ch.gone || ch.held !== 'cigarette') continue;
      const m = mouthOf(ch);
      this.puffs.puff(m.x, m.y, true, this.rng);
      e.left--;
      e.at = now + 110;
      if (e.left > 0) this.exhales[n++] = e;
    }
    this.exhales.length = n;
    // пепельница тлеет всегда
    if (now >= this.ashAt) {
      this.puffs.puff(ASHTRAY_AT.x, ASHTRAY_AT.y - 11, false, this.rng);
      this.ashAt = now + 650;
    }
    this.puffs.update(dt, 5);
    this.pigeons.update(now, dt, people, true);
  }

  /** Над персонажами и реквизитом: проволока с лампочками, голуби, дым. */
  drawOver(ctx: CanvasRenderingContext2D, now: number): void {
    const sway = Math.sin(now / 1300) * 0.9;
    ctx.strokeStyle = '#2e3648';
    ctx.lineWidth = 1;
    for (const [a, b] of WIRE) {
      const wire = garlandWire(a, b, 7, sway);
      ctx.beginPath();
      ctx.moveTo(wire[0].x, wire[0].y);
      for (let i = 1; i < wire.length; i++) ctx.lineTo(wire[i].x, wire[i].y);
      ctx.stroke();
    }
    let i = 0;
    for (const [a, b] of WIRE) {
      for (const p of garlandPoints(a, b, 7, 7, sway)) {
        ctx.globalAlpha = 0.7 + 0.3 * Math.sin(now / 700 + i * 1.3);
        ctx.fillStyle = BULBS[i % BULBS.length];
        ctx.fillRect(Math.round(p.x), Math.round(p.y) + 1, 2, 2);
        i++;
      }
    }
    ctx.globalAlpha = 1;
    this.drawPigeons(ctx);
    for (let k = 0; k < this.puffs.count; k++) {
      const p = this.puffs.at(k);
      const size = 1 + Math.floor(p.k * p.grow);
      ctx.fillStyle = SMOKE_TONES[Math.min(SMOKE_TONES.length - 1, Math.floor(p.k * SMOKE_TONES.length))];
      ctx.globalAlpha = 1 - 0.55 * p.k;
      ctx.fillRect(Math.round(p.x) - (size >> 1), Math.round(p.y) - (size >> 1), size, size);
    }
    ctx.globalAlpha = 1;
  }

  /** После затемнения: свечение лампочек, мотыльки и угольки сигарет. */
  drawGlow(ctx: CanvasRenderingContext2D, sim: Sim, now: number, night: number): void {
    const k = Math.max(0, Math.min(1, (night - 0.1) / 0.6));
    const sway = Math.sin(now / 1300) * 0.9;
    let i = 0;
    for (const [a, b] of WIRE) {
      for (const p of garlandPoints(a, b, 7, 7, sway)) {
        const img = glowSprite(BULBS[i % BULBS.length], 16);
        ctx.globalAlpha = (0.35 + 0.65 * k) * (0.7 + 0.3 * Math.sin(now / 700 + i * 1.3));
        ctx.drawImage(img, Math.round(p.x) - 8, Math.round(p.y) - 7);
        i++;
      }
    }
    ctx.globalAlpha = 1;
    if (k > 0) {
      // стекло фонаря горит и мотыльки вьются вокруг
      const t = now / 1000;
      ctx.globalAlpha = 0.85 * k;
      ctx.drawImage(glowSprite('#ffe9a8', 32), LANTERN_HEAD.x - 16, LANTERN_HEAD.y - 16);
      ctx.fillStyle = '#fff3c4';
      for (let m = 0; m < 3; m++) {
        const p = mothAt(t, m);
        if (!p.visible) continue;
        ctx.globalAlpha = k;
        ctx.fillRect(Math.round(LANTERN_HEAD.x + p.x), Math.round(LANTERN_HEAD.y + p.y), 1, 1);
      }
      ctx.globalAlpha = 1;
    }
    for (const ch of sim.chars.values()) {
      if (ch.gone || ch.inside || ch.x > 0 || ch.held !== 'cigarette') continue;
      const tip = cigaretteTip(ch);
      const lit = ch.pose === 'smoke' ? 1 : 0.55;
      ctx.globalAlpha = (0.25 + 0.75 * k) * lit * (0.75 + 0.25 * Math.sin(now / 90 + ch.info.seed));
      ctx.drawImage(glowSprite('#ff9a3a', 16), Math.round(tip.x) - 8, Math.round(tip.y) - 8);
      ctx.fillStyle = '#ffb347';
      ctx.globalAlpha = 0.6 + 0.4 * lit;
      ctx.fillRect(Math.round(tip.x), Math.round(tip.y), 1, 1);
    }
    ctx.globalAlpha = 1;
  }

  /** Голуби: четыре кадра 8x6. */
  private pigeonFrames(): HTMLCanvasElement[] {
    if (this.frames) return this.frames;
    const pal = { g: '#6b7385', h: '#8d96a3', w: '#9aa3b5', f: '#e0708a', k: '#f2a33a' };
    const rows = [
      ['.....hk.', '.ggggghh', '.gwwgg..', '..ggg...', '..f..f..'], // стоит
      ['........', '.gggggh.', '.gwwgg.h', '..gggggk', '..f.....'], // клюёт
      ['.w......', '.ww.gg..', '..wggghk', '...ggg..', '........'], // крылья вверх
      ['........', '...ggghk', '..wggg..', '.ww.....', '.w......'], // крылья вниз
    ];
    this.frames = rows.map((frame) => {
      const c = document.createElement('canvas');
      c.width = 8;
      c.height = 6;
      const cx = c.getContext('2d')!;
      frame.forEach((row, y) => {
        for (let x = 0; x < row.length; x++) {
          const ch = row[x] as keyof typeof pal | '.';
          if (ch === '.') continue;
          cx.fillStyle = pal[ch];
          cx.fillRect(x, y, 1, 1);
        }
      });
      return c;
    });
    return this.frames;
  }

  private drawPigeons(ctx: CanvasRenderingContext2D): void {
    const frames = this.pigeonFrames();
    for (const b of this.pigeons.all()) {
      if (b.state === 'away') continue;
      const i = b.state === 'fly' ? (Math.floor(b.y / 4) % 2 === 0 ? 2 : 3) : b.phase === 'peck' ? 1 : b.phase === 'hop' ? 2 : 0;
      const x = Math.round(b.x);
      const y = Math.round(b.y) + (b.phase === 'hop' ? -2 : 0);
      ctx.save();
      ctx.translate(x, y);
      if (b.dir < 0) ctx.scale(-1, 1);
      ctx.drawImage(frames[i], -4, -5);
      ctx.restore();
    }
  }
}
