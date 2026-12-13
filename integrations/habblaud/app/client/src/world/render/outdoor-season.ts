import { mulberry32 } from '../../../../shared/hash';
import { PixelBuf } from '../../art/core/pixbuf';
import { renderSeasonalProp } from '../../art/seasonal';
import type { Season } from '../api';
import { BUILDING_H, TILE } from '../constants';
import type { TileRect } from '../layout/types';

const GROUND: Record<Season, readonly [string, string, string, string]> = {
  winter: ['#ccdfe8', '#b9d1e0', '#edf6f7', '#a5c1d3'],
  spring: ['#8cb271', '#789c67', '#b1cc83', '#e6b2bc'],
  summer: ['#75a25e', '#669254', '#99ba69', '#e6cc75'],
  autumn: ['#aa965f', '#928052', '#c6aa71', '#cb704a'],
};

export function paintSeasonGround(ctx: CanvasRenderingContext2D, season: Season, bounds: TileRect): void {
  const tile = document.createElement('canvas');
  tile.width = tile.height = 144;
  const grain = tile.getContext('2d')!;
  const [base, shade, light, accent] = GROUND[season];
  const rng = mulberry32(416);
  grain.fillStyle = base;
  grain.fillRect(0, 0, tile.width, tile.height);
  for (let i = 0; i < 280; i++) {
    const x = Math.floor(rng() * tile.width);
    const y = Math.floor(rng() * tile.height);
    grain.fillStyle = i < 18 ? accent : i % 2 ? light : shade;
    grain.fillRect(x, y, i < 18 ? 3 : 1 + Math.floor(rng() * 5), i % 3 ? 1 : 2);
    if (i < 18) grain.fillRect(x + 1, y - 1, 1, 3);
  }
  ctx.save();
  ctx.translate(bounds.x * TILE, bounds.y * TILE);
  ctx.fillStyle = ctx.createPattern(tile, 'repeat') ?? base;
  ctx.fillRect(0, 0, bounds.w * TILE, bounds.h * TILE);
  ctx.restore();
}

type YardProp = 'snowman' | 'frost' | 'postbox' | 'tree' | 'gift' | 'blossoms' | 'sunflowers' | 'harvest';
export type YardDecoration = { kind: YardProp; x: number; y: number };

export function yardDecorations(season: Season): YardDecoration[] {
  // Три небольших композиции на газоне у западного входа и вдоль южной стены.
  const front = BUILDING_H * TILE + 28;
  const corner = (BUILDING_H - 3) * TILE;
  const garden = 9 * TILE;
  const at = (kind: YardProp, x: number, y: number): YardDecoration => ({ kind, x, y });
  switch (season) {
    case 'winter': return [
      at('snowman', -73, corner), at('frost', 40, front), at('gift', 65, front + 1), at('postbox', 89, front + 3),
      at('tree', 119, front), at('snowman', 152, front), at('gift', 193, front + 1),
    ];
    case 'spring': return [at('blossoms', -70, corner), at('blossoms', 47, front), at('blossoms', garden, front)];
    case 'summer': return [at('sunflowers', -70, corner), at('sunflowers', 47, front), at('sunflowers', garden, front)];
    case 'autumn': return [at('harvest', -70, corner), at('harvest', 47, front), at('harvest', garden, front)];
  }
}

const sprites = new Map<YardProp, HTMLCanvasElement>();

export function drawYardArt(kind: Exclude<YardProp, 'tree' | 'gift'>): PixelBuf {
  const b = new PixelBuf(40, 64);
  const rect = (x: number, y: number, w: number, h: number, color: string) => b.rect(x, y, w, h, color);
  b.shadow(20, 60, 17, 3, '#283749', 0.28);
  switch (kind) {
    case 'snowman':
      rect(9, 47, 22, 11, '#a8c9da');
      rect(12, 44, 16, 16, '#dcebf4');
      rect(10, 48, 17, 7, '#f2f8f9');
      rect(12, 34, 16, 12, '#dcebf4');
      rect(14, 34, 11, 7, '#f8faf8');
      b.line(11, 46, 4, 39, '#6d5244', 2);
      b.line(28, 46, 34, 40, '#6d5244', 2);
      rect(11, 32, 18, 3, '#33425e');
      rect(15, 25, 11, 7, '#3f5470');
      rect(15, 30, 11, 2, '#df6575');
      rect(12, 43, 16, 4, '#b74059');
      rect(23, 46, 4, 6, '#d75a64');
      rect(16, 37, 2, 2, '#364662');
      b.set(23, 37, '#364662');
      rect(20, 39, 8, 2, '#e48e52');
      for (const y of [49, 53, 56]) b.set(19, y, '#40526b');
      break;
    case 'frost':
      // Дед Мороз: длинная красная шуба с морозным узором и звезда на посохе.
      rect(11, 57, 7, 3, '#34405b');
      rect(22, 57, 7, 3, '#34405b');
      rect(11, 38, 17, 19, '#8d1635');
      rect(13, 39, 10, 17, '#d84451');
      rect(8, 40, 7, 10, '#b32844');
      rect(26, 40, 7, 9, '#b32844');
      rect(8, 48, 6, 3, '#ddeef0');
      rect(29, 47, 5, 3, '#ddeef0');
      rect(19, 43, 3, 11, '#f3edf3');
      b.line(13, 49, 17, 53, '#f18b83');
      b.line(17, 49, 13, 53, '#f18b83');
      b.line(23, 49, 26, 52, '#f18b83');
      b.line(26, 49, 23, 52, '#f18b83');
      rect(10, 54, 19, 4, '#edf4f1');
      rect(16, 28, 11, 9, '#edb391');
      rect(14, 35, 14, 6, '#f1f6fa');
      rect(17, 41, 8, 4, '#d0e1ed');
      rect(19, 44, 4, 2, '#f1f6fa');
      rect(14, 23, 14, 6, '#b6243e');
      rect(16, 21, 10, 3, '#e95759');
      rect(13, 27, 16, 3, '#edf4f1');
      b.set(17, 32, '#3e4a5e');
      b.set(24, 32, '#3e4a5e');
      rect(33, 32, 2, 28, '#bd9261');
      b.vline(34, 24, 34, '#f4d986');
      b.hline(30, 38, 29, '#f4d986');
      rect(33, 28, 3, 3, '#fff5be');
      break;
    case 'postbox':
      // Сугроб у синего ящика, жестяная крыша, щель и конверт с печатью.
      rect(10, 57, 21, 4, '#dcebf4');
      rect(17, 49, 6, 10, '#364769');
      rect(9, 36, 22, 16, '#285b79');
      rect(11, 37, 17, 13, '#397a9b');
      rect(8, 34, 24, 4, '#ecf5f8');
      rect(12, 39, 14, 3, '#192e49');
      rect(14, 42, 11, 7, '#fff3d0');
      b.line(14, 42, 19, 46, '#bba789');
      b.line(24, 42, 19, 46, '#bba789');
      b.set(19, 46, '#be3246');
      rect(27, 30, 3, 6, '#efb965');
      b.set(28, 31, '#fff0ab');
      break;
    case 'blossoms':
    case 'sunflowers': {
      const spring = kind === 'blossoms';
      const petals = spring ? ['#e480a5', '#fad9dd', '#b9a0ed'] : ['#ffc44b', '#f5a536', '#ffdf70'];
      const stalks = [[7, 49], [13, 44], [19, 48], [23, 37], [31, 43], [34, 50]];
      for (const [i, [x, y]] of stalks.entries()) {
        const top = spring ? y + 6 : y;
        b.line(x, top, 11 + i * 4, 58, i % 2 ? '#4e854e' : '#68a25d', 2);
        rect(x - 3, top - 1, 7, 4, petals[i % petals.length]);
        rect(x - 1, top - 3, 3, 8, petals[i % petals.length]);
        rect(x, top, 2, 2, spring ? '#fff1ab' : '#774631');
      }
      rect(5, 57, 32, 3, spring ? '#8f6176' : '#947045');
      break;
    }
    case 'harvest':
      for (const [x, y, color] of [[8, 54, '#d27a42'], [19, 49, '#e4974e'], [30, 54, '#b85e41']] as const) {
        rect(x - 5, y, 11, 8, color);
        rect(x - 6, y + 2, 13, 4, color);
        rect(x - 2, y, 3, 7, '#f5ad62');
        rect(x, y - 3, 2, 3, '#596342');
      }
      rect(3, 59, 33, 2, '#816141');
      break;
  }
  b.outline();
  return b;
}

export function drawYardDecoration(ctx: CanvasRenderingContext2D, { kind, x, y }: YardDecoration): void {
  let sprite = sprites.get(kind);
  if (!sprite) {
    const buf = kind === 'tree' || kind === 'gift' ? renderSeasonalProp(kind).buf : drawYardArt(kind);
    sprite = document.createElement('canvas');
    sprite.width = buf.w;
    sprite.height = buf.h;
    sprite.getContext('2d')!.putImageData(new ImageData(buf.data, buf.w, buf.h), 0, 0);
    sprites.set(kind, sprite);
  }
  ctx.drawImage(sprite, x - 20, y - 60);
}

type View = { x0: number; y0: number; x1: number; y1: number };
const WEATHER = {
  winter: { color: '#f1f8ff', speed: 0.018, drift: 0.009, count: 12 },
  spring: { color: '#f8b9cd', speed: 0.011, drift: 0.014, count: 6 },
  summer: { color: '#ffe59b', speed: -0.005, drift: 0.005, count: 3 },
  autumn: { color: '#f4b063', speed: 0.013, drift: 0.023, count: 8 },
} satisfies Record<Season, { color: string; speed: number; drift: number; count: number }>;

const weatherSeeds = (() => {
  const rng = mulberry32(391);
  return Array.from({ length: 12 }, () => [rng(), rng(), 0.65 + rng() * 0.7] as const);
})();

export function drawYardWeather(
  ctx: CanvasRenderingContext2D, season: Season, view: View, buildingWidth: number, now: number, night: number,
): void {
  const size = 104;
  const weather = WEATHER[season];
  if (season === 'summer' && night <= 0) return;
  const wrap = (n: number) => ((n % size) + size) % size;
  ctx.save();
  ctx.fillStyle = weather.color;
  for (let cy = Math.floor(view.y0 / size); cy * size < view.y1; cy++) {
    for (let cx = Math.floor(view.x0 / size); cx * size < view.x1; cx++) {
      // В интерьерах эффект не рисуется. Фазы зависят от координаты, камера не сдвигает частицы.
      const phase = cx * 47 + cy * 29;
      for (let i = 0; i < weather.count; i++) {
        const [sx, sy, speed] = weatherSeeds[i];
        const x = Math.floor(cx * size + wrap(sx * size + phase + now * weather.drift * speed + 4 * Math.sin(now / 760 + i + phase)));
        const y = Math.floor(cy * size + wrap(sy * size - phase + now * weather.speed * speed));
        if (x >= -2 && x < buildingWidth + 2 && y >= -5 && y < BUILDING_H * TILE + 2) continue;
        ctx.globalAlpha = season === 'summer' ? night * (0.45 + 0.3 * Math.sin(now / 550 + i + phase)) : i % 3 ? 0.55 : 0.8;
        ctx.fillRect(x, y, i % 3 ? 2 : 1, season === 'autumn' ? 2 : 1);
        if (season === 'winter' && i % 6 === 1) ctx.fillRect(x + 1, y - 1, 1, 3);
      }
    }
  }
  ctx.restore();
}
