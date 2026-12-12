// Знаки бренда в пиксельной технике (united). Имя и знак экземпляра приходят из
// <hub>/config/branding.json через server/branding.ts (window.__AI_HUB_BRAND__ / __AI_HUB_MARK__),
// поэтому клиент не хардкодит корпоративные токены: бренд меняется в трёх местах офиса (логотип
// в шапке, надпись на грузовиках, вывеска в приёмной и стенд у входа) без правки кода.
import { pixelIcon } from './icons';
import { BRAND_MARK } from './brand';

export interface BrandWordmark {
  /** Растр надписи: '#' — пиксель, остальное — прозрачный фон. */
  rows: readonly string[];
  /** Цвет надписи. */
  color: string;
}

/** Логотип AI-Hub: 32×8 px, глифы 5×7. */
const AIHUB_ROWS = [
  '.###..###......#...#.#...#.####.',
  '#...#..#.......#...#.#...#.#...#',
  '#...#..#.......#...#.#...#.#...#',
  '#####..#..####.#####.#...#.####.',
  '#...#..#.......#...#.#...#.#...#',
  '#...#..#.......#...#.#...#.#...#',
  '#...#.###......#...#..###..####.',
  '................................',
] as const;

/** Логотип metiz: 53×8 px, глифы 5×7, у «Й» бревис в верхней строке. */
const METIZ_ROWS = [
  '.........................#.#...............................',
  '.###..#####.####...###...###..#...#.#####.#####.#...#..###.',
  '#...#...#...#...#.#...#.#...#.##.##.#.......#...#...#.#...#',
  '#.......#...#...#.#...#.#...#.#.#.#.#.......#...#..##.....#',
  '#.......#...####..#...#.#...#.#.#.#.####....#...#.#.#...##.',
  '#.......#...#.....#...#.#...#.#...#.#.......#...##..#.....#',
  '#...#...#...#.....#...#.#...#.#...#.#.......#...#...#.#...#',
  '.###....#...#......###...###..#...#.#####...#...#...#..###.',
] as const;

/** Известные растровые знаки по имени `mark` из config/branding.json. */
export const WORDMARKS: Readonly<Record<string, BrandWordmark>> = {
  aihub: { rows: AIHUB_ROWS, color: '#0474bc' },
  metiz: { rows: METIZ_ROWS, color: '#0474bc' },
};

/** Знак бренда — гайка 16×16 (тот же растр, что assets/brand/logo-mark.png). */
export const BRAND_MARK_ROWS = [
  '.......##.......',
  '.....######.....',
  '....########....',
  '..############..',
  '.######..######.',
  '.####......####.',
  '.###........###.',
  '.###........###.',
  '.###........###.',
  '.###........###.',
  '.####......####.',
  '.######..######.',
  '..############..',
  '....########....',
  '.....######.....',
  '.......##.......',
] as const;

/** Знак бренда в SVG: шапка и сплэш, где растровый logo-mark недоступен. */
export const BRAND_MARK_ICON = pixelIcon(BRAND_MARK_ROWS, { '#': '#0474bc' }, 'ui-px-icon ui-mark');

/** Растровая надпись бренда или undefined, если экземпляр задал незнакомый `mark`. */
export function brandWordmark(mark: string = BRAND_MARK): BrandWordmark | undefined {
  return Object.prototype.hasOwnProperty.call(WORDMARKS, mark) ? WORDMARKS[mark] : undefined;
}

/** SVG-логотип для интерфейса; undefined — знака нет, офис покажет название текстом. */
export function brandWordmarkSvg(cls = 'ui-wordmark', mark: string = BRAND_MARK): string | undefined {
  const art = brandWordmark(mark);
  return art ? pixelIcon(art.rows, { '#': art.color }, cls) : undefined;
}

/** Размер растра надписи в пикселях: width × height. */
export function brandWordmarkSize(mark: string = BRAND_MARK): { w: number; h: number } | undefined {
  const art = brandWordmark(mark);
  return art ? { w: Math.max(...art.rows.map((row) => row.length)), h: art.rows.length } : undefined;
}
