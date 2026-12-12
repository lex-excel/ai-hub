// Курилка у западного входа (united): мощёный карман левее дорожки — скамьи, фонарь, пепельница,
// урна, вывеска и стенд «СМ». Чистые данные (без DOM): полы, реквизит, места, клетки сетки и кто курит.
import { mulberry32 } from '../../../../shared/hash';
import { CORRIDOR_Y, TILE } from '../constants';
import type { ExteriorProp, FloorPatch, SpotDef, TileRect } from '../layout/types';

export const SMOKE_ID = 'ext:smoke';
/** Карман в тайлах (включительно). Ряд y0 — декоративная кромка, ходят по рядам ниже. */
export const SMOKE_TILES = { x0: -8, x1: -1, y0: CORRIDOR_Y, y1: CORRIDOR_Y + 5 } as const;
/** Проём в стеклянной стене коридора (выходит прямо на карман). */
export const SMOKE_DOOR = { x: 0, y: CORRIDOR_Y + 2 } as const;
/** Насколько тайлов сетка начинается левее здания. */
export const SMOKE_GRID_W = 8;
/** Фирменный синий AI-Hub — тот же, что у надписи на фурах. */
export const SM_BLUE = '#0474bc';

const T = (n: number) => n * TILE;
const cx = -5.5 * TILE;
const cy = 15 * TILE;

/** Пол мощёного кармана: плитка поверх газона, с тёмным кантом по периметру. */
export function smokeFloors(): FloorPatch[] {
  const { x0, x1, y0, y1 } = SMOKE_TILES;
  return [
    { kind: 'concrete', x: T(x0), y: T(y0), w: T(x1 - x0 + 1), h: T(y1 - y0 + 1), seed: 771 },
    { kind: 'sidewalk', x: T(x0) + 3, y: T(y0) + 3, w: T(x1 - x0 + 1) - 6, h: T(y1 - y0 + 1) - 6, seed: 772 },
  ];
}

/** Реквизит кармана. Кусты генератора наружного сада, попавшие сюда, убирает smokeFree(). */
export function smokeProps(): ExteriorProp[] {
  return [
    { kind: 'lantern', x: T(-8) + 6, y: T(16) + 12, seed: 1 },
    { kind: 'parkbench', x: cx, y: T(13) + 6, seed: 2 },
    { kind: 'parkbench', x: cx, y: T(17) + 10, seed: 3 },
    { kind: 'ashtray', x: T(-3) - 4, y: T(16) + 14, seed: 4 },
    { kind: 'bin', x: T(-8) + 24, y: T(16) + 14, seed: 5 },
    { kind: 'smokesign', x: T(-8) + 6, y: T(13) + 9, seed: 6 },
    { kind: 'flowers', x: T(-6.5), y: T(12) + 14, seed: 71 },
    { kind: 'flowers', x: T(-4.5), y: T(12) + 14, seed: 72 },
  ];
}

/** Клетки кармана: свободные ряды, кромка и фонарь — блокированы. */
export function smokePaint(paint: (x: number, y: number, v: number) => void, free: number, blocked: number): void {
  const { x0, x1, y0, y1 } = SMOKE_TILES;
  for (let y = y0 + 1; y <= y1; y++) for (let x = x0; x <= x1; x++) paint(x, y, free);
  for (let x = x0; x <= x1; x++) paint(x, y0, blocked);
  paint(-8, 16, blocked); // фонарь
  paint(SMOKE_DOOR.x, SMOKE_DOOR.y, free);
}

/** Кусты/деревья наружного сада, которые оказались внутри кармана или его кромки. */
export function insideSmoke(x: number, y: number, pad = 0): boolean {
  const { x0, x1, y0, y1 } = SMOKE_TILES;
  return x >= T(x0) - pad && x <= T(x1 + 1) + pad && y >= T(y0) - pad && y <= T(y1 + 1) + pad;
}

const seat = (n: number, tx: number, ty: number, x: number, y: number, dir: SpotDef['dir'], sortY: number): SpotDef => ({
  id: `${SMOKE_ID}:seat${n}`,
  kind: 'smoke_seat',
  areaId: SMOKE_ID,
  tx,
  ty,
  x,
  y,
  dir,
  seated: true,
  sortY,
});

const stand = (n: number, tx: number, ty: number, x: number, y: number, dir: SpotDef['dir']): SpotDef => ({
  id: `${SMOKE_ID}:spot${n}`,
  kind: 'smoke',
  areaId: SMOKE_ID,
  tx,
  ty,
  x,
  y,
  dir,
});

/** Места курилки: по кругу, каждое лицом к центру (скамьи — лицом друг к другу). */
export function smokeSpots(): SpotDef[] {
  const top = T(13) + 6;
  const bot = T(17) + 10;
  const d = (tx: number, ty: number) => (Math.abs(tx - cx) >= Math.abs(ty - cy) ? (tx > cx ? 'right' : 'left') : ty > cy ? 'down' : 'up');
  const at = (n: number, tx: number, ty: number): SpotDef => stand(n, tx, ty, T(tx) + TILE / 2, T(ty) + 11, d(T(tx) + 8, T(ty) + 11));
  return [
    seat(1, -6, 13, cx - 8, top - 4, 'down', top + 1),
    at(1, -4, 14),
    seat(2, -6, 17, cx - 8, bot - 9, 'up', bot + 1),
    at(2, -7, 14),
    seat(3, -5, 13, cx + 8, top - 4, 'down', top + 1),
    at(3, -3, 15),
    seat(4, -5, 17, cx + 8, bot - 9, 'up', bot + 1),
    at(4, -3, 13),
    stand(5, -4, 15, T(-4) + 11, T(15) + 11, 'down'), // у пепельницы
  ];
}

/** Дым от окурков в пепельнице. */
export const ASHTRAY_AT = { x: T(-3) - 4, y: T(16) + 14 } as const;
/** Верх фонаря: сюда слетаются мотыльки и от сюда идёт гирлянда. */
export const LANTERN_HEAD = { x: T(-8) + 6, y: T(16) + 12 - 35 } as const;

/** Кто курит: неизменно для агента (по его seed) — примерно половина. */
export function isSmoker(seed: number): boolean {
  return mulberry32((seed ^ 0x5a0c3) >>> 0)() < 0.45;
}

/** Клетки кармана в мировых тайлах (для тестов и отладки). */
export function smokeRect(): TileRect {
  const { x0, x1, y0, y1 } = SMOKE_TILES;
  return { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 };
}
