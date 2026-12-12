// united: реквизит темы «Бренд» (брендинг AI-Hub) в той же пиксельной технике, что и сезонные
// украшения: стеллаж склада, поддон с коробками, ящик с болтами, бочка и табличка-гайка.
import type { PixelBuf } from './core/pixbuf';
import type { BrandProp } from './seasonal';

// Палитра AI-Hub: фирменный синий, сталь, сигнальный жёлтый, картон и дерево поддонов.
const SM = {
  blue: '#0474bc',
  blueLt: '#3a9bd9',
  blueDk: '#035a8c',
  steel: '#c9d3dd',
  steelDk: '#8d9aa8',
  steelDd: '#4a5666',
  frame: '#5d6b7c',
  frameLt: '#8796a6',
  card: '#c99668',
  cardLt: '#dcb084',
  cardDk: '#a8774a',
  wood: '#b98a5c',
  woodLt: '#d1a06f',
  woodDk: '#7a5436',
  tape: '#efe3c8',
  yellow: '#ffc200',
  ink: '#141d27',
  white: '#f4f8fb',
} as const;

type Rect = (x: number, y: number, w: number, h: number, c: string) => void;

/** Стеллаж склада: синяя перекладина с плашкой, три полки с коробками и россыпью крепежа. */
function paintRack(b: PixelBuf, rect: Rect): void {
  b.shadow(20, 59, 16, 3, '#252c39', 0.22);
  for (const x of [6, 32]) {
    rect(x, 12, 3, 47, SM.frame);
    b.vline(x, 15, 58, SM.frameLt);
  }
  rect(6, 12, 29, 3, SM.blue);
  b.hline(7, 33, 12, SM.blueLt);
  rect(16, 13, 9, 2, SM.white);
  b.set(19, 13, SM.blueDk);
  b.set(20, 13, SM.blueDk);
  for (const y of [25, 38, 51]) {
    rect(6, y, 29, 2, SM.frame);
    b.hline(8, 32, y, SM.frameLt);
    b.hline(8, 32, y + 1, SM.steelDd);
  }
  // полка 1: коробка с болтами и лоток с гайками
  rect(9, 16, 11, 9, SM.card);
  rect(9, 16, 11, 2, SM.cardLt);
  rect(9, 23, 11, 1, SM.cardDk);
  rect(12, 18, 5, 3, SM.blue);
  b.set(13, 19, SM.white);
  b.set(15, 19, SM.white);
  rect(23, 19, 10, 6, SM.steel);
  b.hline(23, 32, 19, SM.white);
  b.hline(23, 32, 24, SM.steelDd);
  for (const x of [25, 28, 31]) {
    rect(x, 17, 2, 2, SM.steel);
    b.set(x, 17, SM.white);
    b.set(x + 1, 18, SM.steelDk);
  }
  // полка 2: длинная коробка и стальной профиль
  rect(9, 30, 16, 8, SM.cardLt);
  rect(9, 30, 16, 1, SM.tape);
  rect(9, 37, 16, 1, SM.cardDk);
  rect(11, 32, 6, 2, SM.blue);
  rect(27, 28, 6, 10, SM.steelDd);
  b.vline(27, 28, 37, SM.steel);
  b.vline(32, 28, 37, SM.steel);
  for (const y of [29, 33, 36]) b.hline(27, 32, y, SM.steel);
  // полка 3: лоток с крепежом, малая бочка и коробка с жёлтой меткой
  rect(9, 43, 8, 8, SM.steel);
  b.hline(9, 16, 43, SM.white);
  b.hline(9, 16, 50, SM.steelDd);
  for (const x of [11, 14]) rect(x, 41, 2, 2, SM.ink);
  rect(20, 41, 5, 10, SM.blue);
  b.vline(20, 41, 50, SM.blueLt);
  b.vline(24, 41, 50, SM.blueDk);
  rect(28, 45, 5, 6, SM.card);
  b.hline(28, 32, 45, SM.cardLt);
  b.hline(30, 31, 48, SM.yellow);
}

/** Поддон с двумя коробками: нижняя с лентой, верхняя с синей этикеткой. */
function paintPallet(b: PixelBuf, rect: Rect): void {
  b.shadow(20, 59, 13, 3, '#252c39', 0.22);
  rect(8, 55, 25, 2, SM.woodLt);
  rect(8, 57, 25, 2, SM.wood);
  for (const x of [9, 19, 29]) rect(x, 57, 3, 2, SM.woodDk);
  rect(9, 40, 23, 15, SM.card);
  rect(9, 40, 23, 2, SM.cardLt);
  b.vline(9, 42, 54, SM.cardLt);
  b.vline(31, 42, 54, SM.cardDk);
  rect(9, 53, 23, 2, SM.cardDk);
  rect(19, 42, 2, 11, SM.tape);
  rect(12, 45, 5, 4, SM.blue);
  b.set(13, 46, SM.white);
  b.set(14, 47, SM.white);
  b.set(15, 46, SM.white);
  rect(23, 45, 6, 2, SM.tape);
  rect(23, 48, 6, 1, SM.tape);
  rect(12, 29, 17, 11, SM.cardLt);
  rect(12, 29, 17, 2, SM.tape);
  b.vline(12, 31, 39, SM.card);
  b.vline(28, 31, 39, SM.cardDk);
  rect(12, 38, 17, 2, SM.cardDk);
  rect(15, 32, 6, 3, SM.blue);
  b.hline(17, 18, 33, SM.yellow);
  rect(23, 32, 4, 3, SM.white);
  b.set(24, 33, SM.steelDd);
}

/** Открытый деревянный ящик с болтами и гайками. */
function paintCrate(b: PixelBuf, rect: Rect): void {
  b.shadow(20, 59, 9, 2, '#252c39', 0.2);
  rect(11, 48, 18, 11, SM.wood);
  b.hline(11, 28, 48, SM.woodLt);
  rect(11, 50, 18, 1, SM.woodDk);
  rect(11, 56, 18, 1, SM.woodDk);
  b.vline(11, 48, 58, SM.woodDk);
  b.vline(28, 48, 58, SM.woodDk);
  rect(13, 52, 3, 3, SM.blue);
  rect(13, 46, 14, 2, SM.woodDk);
  for (const [x, y] of [
    [14, 43],
    [18, 42],
    [22, 44],
    [25, 43],
  ]) {
    rect(x, y, 2, 3, SM.steel);
    b.set(x, y, SM.white);
    b.set(x + 1, y + 2, SM.steelDd);
  }
  for (const [x, y] of [
    [16, 46],
    [24, 46],
  ]) {
    rect(x, y, 2, 2, SM.steelDd);
    b.set(x, y, SM.steel);
  }
}

/** Стальная бочка в фирменный синий с белой этикеткой. */
function paintDrum(b: PixelBuf, rect: Rect): void {
  b.shadow(20, 59, 10, 2, '#252c39', 0.2);
  rect(12, 40, 17, 19, SM.blue);
  b.vline(12, 40, 58, SM.blueLt);
  b.vline(13, 40, 58, SM.blueLt);
  b.vline(28, 40, 58, SM.blueDk);
  b.hline(12, 28, 58, SM.blueDk);
  rect(13, 37, 15, 3, SM.blueLt);
  b.hline(13, 27, 37, SM.blueDk);
  for (const y of [45, 54]) {
    b.hline(12, 28, y, SM.blueLt);
    b.hline(12, 28, y + 1, SM.blueDk);
  }
  rect(17, 42, 7, 5, SM.white);
  rect(19, 43, 3, 3, SM.blue);
  rect(25, 38, 2, 2, SM.yellow);
}

/** Табличка-гайка: шестиугольник в фирменный синий с тёмным резьбовым отверстием. */
function paintNut(b: PixelBuf, rect: Rect): void {
  // шестиугольник гранью вниз, 23×13 px: ширина строк 9, 17, 21, 23 × 5, 21, 17, 9
  const widths = [9, 17, 21, 23, 23, 23, 23, 23, 21, 17, 9];
  const top = 44;
  widths.forEach((w, i) => rect(20 - (w >> 1), top + i, w, 1, SM.blue));
  // объём: верхняя и левая грани светлее, нижняя и правая темнее
  b.hline(17, 22, top, SM.blueLt);
  b.hline(13, 26, top + 1, SM.blueLt);
  b.hline(12, 28, top + 2, SM.blueLt);
  b.vline(9, top + 3, top + 7, SM.blueLt);
  b.vline(30, top + 3, top + 7, SM.blueDk);
  b.hline(12, 28, top + 8, SM.blueDk);
  b.hline(13, 26, top + 9, SM.blueDk);
  b.hline(17, 22, top + 10, SM.blueDk);
  // резьбовое отверстие с нитями резьбы
  rect(17, top + 3, 7, 5, SM.ink);
  b.hline(18, 22, top + 4, '#3a4a59');
  b.hline(18, 22, top + 6, '#3a4a59');
  rect(12, top + 1, 2, 1, SM.white);
}

const PAINTERS: Record<BrandProp, (b: PixelBuf, rect: Rect) => void> = {
  rack: paintRack,
  pallet: paintPallet,
  crate: paintCrate,
  drum: paintDrum,
  nut: paintNut,
};

export function isBrandProp(kind: unknown): kind is BrandProp {
  return typeof kind === 'string' && kind in PAINTERS;
}

/** Рисует реквизит темы «Бренд» в буфер 40×64 (основание на y = 59). */
export function paintBrandProp(b: PixelBuf, kind: BrandProp): void {
  const rect: Rect = (x, y, w, h, c) => b.rect(x, y, w, h, c);
  PAINTERS[kind](b, rect);
}
