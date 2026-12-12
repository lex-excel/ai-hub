// Sprites procedurais da área externa (árvores, arbustos, postes, carros...) e utilitários
// visuais do mundo (sombra, brilhos). Mesma direção de arte do módulo de arte: contorno
// cinza-azulado escuro, 3–4 tons por material, luz vinda de cima/esquerda.
import { mulberry32 } from '../../../../shared/hash';
import { shade } from '../../art/core/color';
import { BRAND, BRAND_MARK } from '../../ui/brand';
import { BRAND_MARK_ROWS, brandWordmark, brandWordmarkSize } from '../../ui/brand-art';
import type { Season } from '../api';
import type { ExteriorProp } from '../layout/types';

export interface PropSprite {
  canvas: HTMLCanvasElement;
  ax: number;
  ay: number;
}

const cache = new Map<string, PropSprite>();
/** Реквизит курилки (united): у каждого вида один спрайт, без вариаций по seed. */
const SINGLE: ReadonlySet<string> = new Set(['lantern', 'parkbench', 'ashtray', 'bin', 'smokesign']);

function makeCanvas(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const ctx = c.getContext('2d')!;
  ctx.imageSmoothingEnabled = false;
  return [c, ctx];
}

function hex(c: string): [number, number, number] {
  const n = parseInt(c.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** Pintor por pixel (ImageData) para formas orgânicas. */
class Painter {
  readonly data: ImageData;
  constructor(
    readonly ctx: CanvasRenderingContext2D,
    readonly w: number,
    readonly h: number,
  ) {
    // parte do conteúdo já desenhado (ex.: sombra) para não apagá-lo no putImageData
    this.data = ctx.getImageData(0, 0, w, h);
  }
  set(x: number, y: number, color: string, a = 255): void {
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return;
    const [r, g, b] = hex(color);
    const i = (y * this.w + x) * 4;
    this.data.data[i] = r;
    this.data.data[i + 1] = g;
    this.data.data[i + 2] = b;
    this.data.data[i + 3] = a;
  }
  alpha(x: number, y: number): number {
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return 0;
    return this.data.data[(y * this.w + x) * 4 + 3];
  }
  flush(): void {
    this.ctx.putImageData(this.data, 0, 0);
  }
}

function shadowEllipse(ctx: CanvasRenderingContext2D, cx: number, cy: number, rx: number, ry: number, a = 0.22): void {
  ctx.fillStyle = `rgba(28,36,52,${a})`;
  for (let y = -ry; y <= ry; y++) {
    const half = Math.round(rx * Math.sqrt(Math.max(0, 1 - (y * y) / (ry * ry))));
    ctx.fillRect(cx - half, cy + y, half * 2, 1);
  }
}

/** Copa arredondada: união de círculos com sombreamento por luz superior-esquerda. */
function canopy(p: Painter, rng: () => number, cx: number, cy: number, r: number, tones: string[], outline: string): void {
  const blobs: [number, number, number][] = [[cx, cy, r]];
  for (let i = 0; i < 4; i++) {
    const a = rng() * Math.PI * 2;
    const d = r * (0.35 + rng() * 0.35);
    blobs.push([cx + Math.cos(a) * d, cy + Math.sin(a) * d * 0.8, r * (0.55 + rng() * 0.25)]);
  }
  const inside = (x: number, y: number) => blobs.some(([bx, by, br]) => (x - bx) ** 2 + (y - by) ** 2 <= br * br);
  const x0 = Math.floor(cx - r * 1.8);
  const x1 = Math.ceil(cx + r * 1.8);
  const y0 = Math.floor(cy - r * 1.6);
  const y1 = Math.ceil(cy + r * 1.6);
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) {
      if (!inside(x + 0.5, y + 0.5)) continue;
      const edge = !inside(x - 0.5, y + 0.5) || !inside(x + 1.5, y + 0.5) || !inside(x + 0.5, y - 0.5) || !inside(x + 0.5, y + 1.5);
      if (edge) {
        p.set(x, y, outline);
        continue;
      }
      // luz: topo-esquerda mais claro; ruído para "folhas"
      const nx = (x - cx) / r;
      const ny = (y - cy) / r;
      const light = -nx * 0.45 - ny * 0.75 + (rng() - 0.5) * 0.55;
      const k = light > 0.55 ? 3 : light > 0.05 ? 2 : light > -0.5 ? 1 : 0;
      p.set(x, y, tones[k]);
    }
  }
}

const deciduousColors: Record<Exclude<Season, 'summer'>, string[][]> = {
  winter: [
    ['#547b8b', '#819fae', '#b8ceda', '#e8eff0'],
    ['#58717f', '#8ca6b5', '#cadce4', '#f2f7f5'],
  ],
  spring: [
    ['#996b86', '#c182a1', '#e8a9bd', '#f5d2ce'],
    ['#5e8756', '#7aac66', '#a1c779', '#ccdd9a'],
  ],
  autumn: [
    ['#964e41', '#b76445', '#dd8547', '#f2b765'],
    ['#8e6939', '#bf8743', '#dda448', '#f5ca72'],
    ['#814d48', '#ac5a50', '#ca7656', '#e7a768'],
  ],
};

function treeSprite(seed: number, season: Season): PropSprite {
  const rng = mulberry32(seed);
  const [c, ctx] = makeCanvas(36, 48);
  shadowEllipse(ctx, 18, 45, 12, 3, 0.25);
  const p = new Painter(ctx, 36, 48);
  // tronco
  for (let y = 30; y < 46; y++) {
    for (let x = 16; x < 21; x++) {
      const col = x === 16 ? '#8a6243' : x === 20 ? '#4a3222' : '#6b4a32';
      p.set(x, y, col);
    }
  }
  p.set(15, 45, '#4a3222');
  p.set(21, 45, '#4a3222');
  const variants = [
    ['#2f6a43', '#3f8550', '#5aa45d', '#86c873'],
    ['#356b3c', '#4b8a45', '#6aa956', '#9fcf74'],
    ['#2c6250', '#3a7e5f', '#53a071', '#82c489'],
  ];
  const colors = season === 'summer' ? variants : deciduousColors[season];
  const outline = season === 'winter' ? '#43596d' : season === 'autumn' ? '#68483b' : '#455d47';
  canopy(p, rng, 18, 18, 11 + Math.floor(rng() * 3), colors[Math.floor(rng() * colors.length)], outline);
  p.flush();
  return { canvas: c, ax: 18, ay: 45 };
}

function pineSprite(seed: number, season: Season): PropSprite {
  const rng = mulberry32(seed);
  const [c, ctx] = makeCanvas(28, 48);
  shadowEllipse(ctx, 14, 45, 9, 3, 0.25);
  const p = new Painter(ctx, 28, 48);
  for (let y = 38; y < 46; y++) for (let x = 12; x < 16; x++) p.set(x, y, x === 12 ? '#8a6243' : x === 15 ? '#4a3222' : '#6b4a32');
  const tones = ['#24533f', '#2f6b4f', '#3f8a5f', '#62ab79'];
  const layers = 4;
  for (let l = 0; l < layers; l++) {
    const top = 4 + l * 8;
    const bottom = top + 14;
    for (let y = top; y < bottom; y++) {
      const half = Math.round(((y - top) / (bottom - top)) * (5 + l * 2.2));
      for (let x = 14 - half; x <= 14 + half; x++) {
        const edge = x === 14 - half || x === 14 + half || y === bottom - 1;
        const light = (14 - x) / (half + 1) - (y - top) / (bottom - top) + (rng() - 0.5) * 0.5;
        const green = edge ? '#1d3f33' : tones[light > 0.5 ? 3 : light > -0.1 ? 2 : light > -0.6 ? 1 : 0];
        const snowLine = top + 5 + Math.floor((x - 14) / 3) + (l % 2);
        p.set(x, y, season === 'winter' && y <= snowLine + 1
          ? (y >= snowLine ? '#9cbac8' : '#e3edf2')
          : green);
      }
    }
  }
  p.flush();
  return { canvas: c, ax: 14, ay: 45 };
}

function bushSprite(seed: number, season: Season): PropSprite {
  const rng = mulberry32(seed);
  const [c, ctx] = makeCanvas(22, 16);
  shadowEllipse(ctx, 11, 14, 9, 2, 0.22);
  const p = new Painter(ctx, 22, 16);
  const colors = season === 'summer' ? ['#34663f', '#47864c', '#62a45a', '#8cc66f']
    : deciduousColors[season][seed % deciduousColors[season].length];
  canopy(p, rng, 11, 9, 6, colors, season === 'winter' ? '#5e7a8b' : '#615d42');
  // florzinhas
  if ((season === 'spring' || season === 'summer') && rng() < 0.6) {
    const col = ['#f2d14b', '#f28aa5', '#ffffff'][Math.floor(rng() * 3)];
    for (let i = 0; i < 4; i++) p.set(6 + Math.floor(rng() * 10), 5 + Math.floor(rng() * 6), col);
  }
  p.flush();
  return { canvas: c, ax: 11, ay: 14 };
}

function flowersSprite(seed: number, season: Season): PropSprite {
  const rng = mulberry32(seed);
  const [c, ctx] = makeCanvas(30, 14);
  const p = new Painter(ctx, 30, 14);
  // canteiro: borda de pedra + terra
  for (let y = 4; y < 13; y++) {
    for (let x = 1; x < 29; x++) {
      const border = y === 4 || y === 12 || x === 1 || x === 28;
      p.set(x, y, border ? (y === 12 ? '#8d8a82' : '#b9b5aa') : '#6a4b35');
    }
  }
  const cols = season === 'winter' ? ['#d6e6ed', '#edf5f5', '#b0cddc']
    : season === 'autumn' ? ['#b86947', '#d79253', '#dfaf60']
    : ['#e8574a', '#f2c94c', '#f08bb0', '#ffffff', '#9b7be0'];
  for (let i = 0; i < 26; i++) {
    const x = 3 + Math.floor(rng() * 24);
    const y = 2 + Math.floor(rng() * 9);
    if (season === 'winter') {
      p.set(x, Math.max(5, y), cols[Math.floor(rng() * cols.length)]);
      continue;
    }
    p.set(x, y + 1, season === 'autumn' ? '#806a4d' : '#3f8550');
    p.set(x, y, rng() < 0.75 ? cols[Math.floor(rng() * cols.length)] : '#5aa45d');
  }
  p.flush();
  return { canvas: c, ax: 15, ay: 13 };
}

function hedgeSprite(seed: number, season: Season): PropSprite {
  const rng = mulberry32(seed);
  const [c, ctx] = makeCanvas(34, 16);
  shadowEllipse(ctx, 17, 14, 15, 2, 0.2);
  const shades = season === 'winter' ? ['#6b8794', '#9ab5c2', '#d6e6eb', '#edf4f5']
    : season === 'autumn' ? ['#66523c', '#94704b', '#b08952', '#c99a58']
    : ['#264a36', '#356b3c', '#4b8a45', '#6aa956'];
  const p = new Painter(ctx, 34, 16);
  for (let y = 3; y < 14; y++) {
    for (let x = 1; x < 33; x++) {
      const r = y === 3 ? 2 : y === 4 ? 1 : 0;
      if (x < 1 + r || x > 32 - r) continue;
      const edge = y === 3 || y === 13 || x === 1 + r || x === 32 - r;
      const light = -(y - 3) / 10 + (rng() - 0.5) * 0.6;
      p.set(x, y, shades[edge ? 0 : light > 0 ? 3 : light > -0.4 ? 2 : 1]);
    }
  }
  p.flush();
  return { canvas: c, ax: 17, ay: 14 };
}

function lampSprite(): PropSprite {
  const [c, ctx] = makeCanvas(10, 36);
  shadowEllipse(ctx, 5, 34, 4, 1, 0.25);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(4, 6, 2, 28);
  ctx.fillStyle = '#4a5468';
  ctx.fillRect(4, 6, 1, 28);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(1, 2, 8, 5);
  ctx.fillStyle = '#ffe9a8';
  ctx.fillRect(2, 4, 6, 2);
  ctx.fillStyle = '#fff6d6';
  ctx.fillRect(3, 4, 2, 1);
  ctx.fillStyle = '#3a4152';
  ctx.fillRect(3, 32, 4, 2);
  return { canvas: c, ax: 5, ay: 34 };
}

function benchSprite(): PropSprite {
  const [c, ctx] = makeCanvas(26, 14);
  shadowEllipse(ctx, 13, 12, 11, 2, 0.22);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(3, 8, 2, 4);
  ctx.fillRect(21, 8, 2, 4);
  // encosto e assento em ripas
  ctx.fillStyle = '#7a5232';
  ctx.fillRect(1, 1, 24, 3);
  ctx.fillRect(1, 6, 24, 3);
  ctx.fillStyle = '#a0703f';
  ctx.fillRect(1, 1, 24, 1);
  ctx.fillRect(1, 6, 24, 1);
  ctx.fillStyle = '#5b3c25';
  ctx.fillRect(1, 8, 24, 1);
  ctx.fillRect(1, 3, 24, 1);
  return { canvas: c, ax: 13, ay: 12 };
}

function rockSprite(seed: number): PropSprite {
  const rng = mulberry32(seed);
  const [c, ctx] = makeCanvas(16, 12);
  const p = new Painter(ctx, 16, 12);
  canopy(p, rng, 8, 7, 4, ['#7d8590', '#959da8', '#b3bac4', '#d3d8de'], '#4d5562');
  p.flush();
  return { canvas: c, ax: 8, ay: 11 };
}

/** Mesa de jardim com guarda-sol listrado (vista de cima, 3/4) e duas cadeirinhas. */
function parasolSprite(seed: number): PropSprite {
  const [c, ctx] = makeCanvas(32, 34);
  const palettes: [string, string, string][] = [
    ['#e8574a', '#f6efe2', '#a83a33'],
    ['#2fb3a3', '#f6efe2', '#1f8579'],
    ['#f2b33d', '#fbf4e4', '#c88a1f'],
  ];
  const [a, b, dk] = palettes[seed % palettes.length];
  // sombra do guarda-sol no chão
  shadowEllipse(ctx, 16, 29, 12, 3, 0.24);
  // cadeirinhas (laterais) e mesa
  ctx.fillStyle = '#5b3c25';
  ctx.fillRect(2, 24, 6, 5);
  ctx.fillRect(24, 24, 6, 5);
  ctx.fillStyle = '#a0703f';
  ctx.fillRect(2, 24, 6, 2);
  ctx.fillRect(24, 24, 6, 2);
  ctx.fillStyle = '#d8dde3';
  ctx.fillRect(10, 24, 12, 5);
  ctx.fillStyle = '#f4f6f8';
  ctx.fillRect(10, 24, 12, 2);
  ctx.fillStyle = '#8d96a3';
  ctx.fillRect(10, 28, 12, 1);
  // haste
  ctx.fillStyle = '#4a5468';
  ctx.fillRect(15, 11, 2, 14);
  // lona: octógono achatado com gomos alternados e borda escura
  const p = new Painter(ctx, 32, 34);
  const cx = 15.5;
  const cy = 8;
  for (let y = 0; y <= 15; y++) {
    for (let x = 0; x < 32; x++) {
      const dx = (x - cx) / 14.5;
      const dy = (y - cy) / 7.5;
      const d = Math.abs(dx) + Math.abs(dy) * 0.55 + Math.hypot(dx, dy) * 0.45;
      if (d > 1) continue;
      const ang = Math.atan2(y - cy, x - cx);
      const gomo = Math.floor(((ang + Math.PI) / (Math.PI * 2)) * 8) % 2;
      const edge = d > 0.86;
      const lit = y < cy - 1;
      p.set(x, y, edge ? dk : gomo ? (lit ? '#ffffff' : b) : lit ? a : dk);
    }
  }
  p.set(15, 8, '#2e3648');
  p.set(16, 8, '#2e3648');
  p.flush();
  return { canvas: c, ax: 16, ay: 29 };
}

/** Растр знака пикселями: '#' — пиксель. Общий для стенда у входа и вывески приёмной. */
function drawPixelRows(ctx: CanvasRenderingContext2D, rows: readonly string[], ox: number, oy: number, color: string): void {
  ctx.fillStyle = color;
  rows.forEach((row, y) => {
    let x = 0;
    while (x < row.length) {
      if (row[x] !== '#') {
        x++;
        continue;
      }
      let run = 1;
      while (row[x + run] === '#') run++;
      ctx.fillRect(ox + x, oy + y, run, 1);
      x += run;
    }
  });
}

/** Стенд у входа (united): белый щит со знаком бренда из config/branding.json. */
function totemSprite(): PropSprite {
  const [c, ctx] = makeCanvas(26, 48);
  shadowEllipse(ctx, 13, 46, 8, 1.5, 0.25);
  ctx.fillStyle = '#141b30';
  ctx.fillRect(3, 2, 20, 42);
  ctx.fillStyle = '#2a355a';
  ctx.fillRect(3, 2, 1, 42);
  // оранжевая шапка и белый щит
  ctx.fillStyle = '#f2a33a';
  ctx.fillRect(4, 3, 18, 2);
  ctx.fillStyle = '#f6f2e8';
  ctx.fillRect(5, 6, 16, 25);
  ctx.fillStyle = '#e2ddcf';
  ctx.fillRect(5, 30, 16, 1);
  if (BRAND_MARK === 'metiz') {
    // знак рабочего экземпляра: «СМ» пикселями, фирменный синий
    const S = ['..###..', '.#...#.', '.#.....', '#......', '#......', '#......', '#......', '.#...#.', '..###..'];
    const M = ['#.....#', '##...##', '###.###', '##.#.##', '#..#..#', '#.....#', '#.....#', '#.....#', '#.....#'];
    for (const [glyph, ox] of [[S, 5], [M, 12]] as const) drawPixelRows(ctx, glyph, ox, 9, '#0474bc');
    ctx.fillStyle = '#0474bc';
    ctx.fillRect(8, 22, 10, 1);
  } else {
    // знак AI-Hub: гайка 16×16 в том же растре, что и логотип в шапке
    drawPixelRows(ctx, BRAND_MARK_ROWS, 5, 10, '#0474bc');
  }
  // низ: синяя плашка на тёмном корпусе, база
  ctx.fillStyle = '#1c2541';
  ctx.fillRect(4, 32, 18, 11);
  ctx.fillStyle = '#0474bc';
  ctx.fillRect(4, 35, 18, 2);
  ctx.fillStyle = '#8d96a3';
  ctx.fillRect(1, 44, 24, 2);
  return { canvas: c, ax: 13, ay: 46 };
}

/** Фонарь-столб курилки (united): высокий, с тёплым стеклянным фонарём наверху. */
function lanternSprite(): PropSprite {
  const [c, ctx] = makeCanvas(14, 48);
  shadowEllipse(ctx, 7, 46, 5, 1.5, 0.25);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(4, 43, 6, 3);
  ctx.fillRect(6, 14, 2, 30);
  ctx.fillStyle = '#4a5468';
  ctx.fillRect(6, 14, 1, 30);
  ctx.fillRect(5, 30, 4, 1);
  // фонарь: корпус, стекло, перекладины, шпиль
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(2, 2, 10, 13);
  ctx.fillRect(4, 0, 6, 2);
  ctx.fillStyle = '#ffe9a8';
  ctx.fillRect(4, 4, 6, 9);
  ctx.fillStyle = '#fff6d6';
  ctx.fillRect(5, 5, 3, 5);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(7, 4, 1, 9);
  ctx.fillRect(4, 8, 6, 1);
  return { canvas: c, ax: 7, ay: 47 };
}

/** Скамья курилки (united): синие рейки на тёмном каркасе, с подлокотниками. */
function parkbenchSprite(): PropSprite {
  const [c, ctx] = makeCanvas(32, 18);
  shadowEllipse(ctx, 16, 16, 14, 2, 0.22);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(2, 6, 2, 10);
  ctx.fillRect(28, 6, 2, 10);
  // encosto
  ctx.fillStyle = '#0474bc';
  ctx.fillRect(3, 1, 26, 2);
  ctx.fillRect(3, 4, 26, 2);
  ctx.fillStyle = '#3a93cf';
  ctx.fillRect(3, 1, 26, 1);
  ctx.fillRect(3, 4, 26, 1);
  ctx.fillStyle = '#035a94';
  ctx.fillRect(3, 2, 26, 1);
  ctx.fillRect(3, 5, 26, 1);
  // assento
  ctx.fillStyle = '#3a93cf';
  ctx.fillRect(3, 8, 26, 1);
  ctx.fillStyle = '#0474bc';
  ctx.fillRect(3, 9, 26, 1);
  ctx.fillStyle = '#035a94';
  ctx.fillRect(3, 10, 26, 1);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(3, 11, 26, 1);
  // подлокотники
  ctx.fillStyle = '#4a5468';
  ctx.fillRect(1, 6, 4, 1);
  ctx.fillRect(27, 6, 4, 1);
  return { canvas: c, ax: 16, ay: 17 };
}

/** Пепельница-столбик (united): тёмный ящик с песком и окурками на тонкой ножке. */
function ashtraySprite(): PropSprite {
  const [c, ctx] = makeCanvas(12, 18);
  shadowEllipse(ctx, 6, 16, 5, 1.5, 0.25);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(2, 14, 8, 2);
  ctx.fillRect(5, 7, 2, 8);
  ctx.fillRect(1, 1, 10, 7);
  ctx.fillStyle = '#4a5468';
  ctx.fillRect(2, 2, 8, 5);
  ctx.fillStyle = '#cfc8b8';
  ctx.fillRect(2, 2, 8, 2);
  ctx.fillStyle = '#f6f2e8';
  ctx.fillRect(3, 2, 2, 1);
  ctx.fillRect(7, 3, 2, 1);
  ctx.fillStyle = '#ff7a2a';
  ctx.fillRect(6, 2, 1, 1);
  return { canvas: c, ax: 6, ay: 17 };
}

/** Урна (united): тёмный бак с синей плашкой. */
function binSprite(): PropSprite {
  const [c, ctx] = makeCanvas(12, 16);
  shadowEllipse(ctx, 6, 14, 5, 1.5, 0.25);
  ctx.fillStyle = '#3a4152';
  ctx.fillRect(1, 4, 10, 10);
  ctx.fillStyle = '#4f586b';
  ctx.fillRect(2, 5, 2, 8);
  ctx.fillStyle = '#0474bc';
  ctx.fillRect(4, 10, 6, 2);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(0, 2, 12, 3);
  ctx.fillRect(5, 1, 2, 1);
  return { canvas: c, ax: 6, ay: 15 };
}

/** Вывеска «КУРИЛКА» (united): белый щит с оранжевой кромкой и синим текстом на столбике. */
function smokeSignSprite(): PropSprite {
  const [c, ctx] = makeCanvas(46, 26);
  shadowEllipse(ctx, 23, 24, 5, 1.5, 0.25);
  ctx.fillStyle = '#4a5468';
  ctx.fillRect(22, 10, 2, 14);
  ctx.fillStyle = '#2e3648';
  ctx.fillRect(1, 1, 44, 12);
  ctx.fillStyle = '#f6f2e8';
  ctx.fillRect(2, 2, 42, 10);
  ctx.fillStyle = '#f2a33a';
  ctx.fillRect(2, 2, 42, 1);
  ctx.fillStyle = '#0474bc';
  ctx.font = 'bold 8px "Segoe UI", sans-serif';
  ctx.textBaseline = 'middle';
  const label = 'КУРИЛКА';
  const w = ctx.measureText(label).width;
  ctx.fillText(label, Math.round((46 - w) / 2), 8);
  return { canvas: c, ax: 23, ay: 25 };
}

const VEGETATION = new Set(['tree', 'pine', 'bush', 'flowers', 'hedge']);

export function propSprite(prop: ExteriorProp, season: Season = 'summer'): PropSprite {
  const variant = prop.kind === 'lamp' || prop.kind === 'bench' || prop.kind === 'totem' || SINGLE.has(prop.kind)
    ? prop.kind : `${prop.kind}:${prop.seed % 7}`;
  const key = VEGETATION.has(prop.kind) ? `${variant}:${season}` : variant;
  let s = cache.get(key);
  if (s) return s;
  switch (prop.kind) {
    case 'tree':
      s = treeSprite(prop.seed % 7, season);
      break;
    case 'pine':
      s = pineSprite(prop.seed % 7, season);
      break;
    case 'bush':
      s = bushSprite(prop.seed % 7, season);
      break;
    case 'flowers':
      s = flowersSprite(prop.seed % 7, season);
      break;
    case 'hedge':
      s = hedgeSprite(prop.seed % 7, season);
      break;
    case 'lamp':
      s = lampSprite();
      break;
    case 'bench':
      s = benchSprite();
      break;
    case 'rock':
      s = rockSprite(prop.seed % 7);
      break;
    case 'parasol':
      s = parasolSprite(prop.seed % 7);
      break;
    case 'totem':
      s = totemSprite();
      break;
    // united: реквизит курилки
    case 'lantern':
      s = lanternSprite();
      break;
    case 'parkbench':
      s = parkbenchSprite();
      break;
    case 'ashtray':
      s = ashtraySprite();
      break;
    case 'bin':
      s = binSprite();
      break;
    case 'smokesign':
      s = smokeSignSprite();
      break;
    default:
      // 'paving' e outros tipos desenhados pelo próprio renderer
      s = { canvas: makeCanvas(1, 1)[0], ax: 0, ay: 0 };
  }
  cache.set(key, s);
  return s;
}

const CAR_COLORS: [string, string, string][] = [
  ['#d9534a', '#a83a33', '#f08a80'],
  ['#3f7fd8', '#2c5ea6', '#7fb0f0'],
  ['#f2f2ee', '#c4c6c8', '#ffffff'],
  ['#f2b33d', '#c88a1f', '#ffd889'],
  ['#2fb3a3', '#1f8579', '#79dccf'],
  ['#4a5468', '#323a4a', '#76819a'],
];

/** Carro visto de lado (3/4), virado para a direita; `flip` desenha para a esquerda. */
export function carSprite(variant: number, flip: boolean): PropSprite {
  return passengerCarSprite(CAR_COLORS[variant % CAR_COLORS.length], flip);
}

export function parkingCarSprite(color: string, flip: boolean, suv: boolean, doorOpen: boolean): PropSprite {
  return passengerCarSprite([color, shade(color, -0.09), shade(color, 0.18)], flip, suv, doorOpen);
}

function passengerCarSprite(
  [body, dark, light]: readonly [string, string, string], flip: boolean, suv = false, doorOpen = false,
): PropSprite {
  const key = `car:${body}:${dark}:${light}:${+flip}:${+suv}:${+doorOpen}`;
  const hit = cache.get(key);
  if (hit) return hit;
  const extra = suv ? 6 : 0;
  const length = 36 + extra;
  const [c, ctx] = makeCanvas(length, 20);
  if (flip) {
    ctx.translate(length, 0);
    ctx.scale(-1, 1);
  }
  shadowEllipse(ctx, length / 2, 17, length / 2 - 2, 2, 0.3);
  const outline = '#2e3648';
  const roofX = suv ? 5 : 8;
  const roofY = suv ? 1 : 3;
  const roofLength = suv ? 25 : 18;
  ctx.fillStyle = outline;
  ctx.fillRect(2, 8, 32 + extra, 8);
  ctx.fillRect(roofX, roofY, roofLength, 9 - roofY);
  ctx.fillStyle = body;
  ctx.fillRect(3, 9, 30 + extra, 6);
  ctx.fillRect(roofX + 1, roofY + 1, roofLength - 2, 8 - roofY);
  ctx.fillStyle = light;
  ctx.fillRect(3, 9, 30 + extra, 1);
  ctx.fillRect(roofX + 1, roofY + 1, roofLength - 2, 1);
  ctx.fillStyle = dark;
  ctx.fillRect(3, 13, 30 + extra, 2);

  const glassY = roofY + 2;
  const windowWidth = suv ? 9 : 6;
  for (const wx of [roofX + 2, roofX + windowWidth + 4]) {
    ctx.fillStyle = '#3a5f86';
    ctx.fillRect(wx, glassY, windowWidth, 8 - glassY);
    ctx.fillStyle = '#9cc7ec';
    ctx.fillRect(wx, glassY, 2, 1);
  }
  if (suv) {
    // Запасное колесо на задней двери видно в профиль.
    ctx.fillStyle = '#121823';
    ctx.fillRect(0, 5, 5, 10);
    ctx.fillStyle = '#4b5462';
    ctx.fillRect(1, 6, 2, 7);
  }
  ctx.fillStyle = '#fff3c4';
  ctx.fillRect(32 + extra, 10, 2, 2);
  ctx.fillStyle = '#e04a3a';
  ctx.fillRect(suv ? 4 : 2, 10, 1, 2);

  if (doorOpen) {
    ctx.fillStyle = outline;
    ctx.fillRect(17, 9, 8, 8);
    ctx.fillStyle = dark;
    ctx.fillRect(18, 10, 6, 6);
    ctx.fillStyle = light;
    ctx.fillRect(18, 10, 1, 6);
  }
  for (const wx of [7, 25 + extra]) {
    ctx.fillStyle = outline;
    ctx.fillRect(wx, 13, 5, 5);
    ctx.fillStyle = '#6b7385';
    ctx.fillRect(wx + 1, 14, 3, 3);
    ctx.fillStyle = '#9aa3b5';
    ctx.fillRect(wx + 2, 15, 1, 1);
  }
  const s = { canvas: c, ax: length / 2, ay: 17 };
  cache.set(key, s);
  return s;
}

const TRUCK_CABS: [string, string, string][] = [
  ['#d9534a', '#a83a33', '#f08a80'],
  ['#3f7fd8', '#2c5ea6', '#7fb0f0'],
  ['#f2b33d', '#c88a1f', '#ffd889'],
  ['#2fb3a3', '#1f8579', '#79dccf'],
];

/** Caminhão com reboque visto de lado (3/4), virado para a direita; `flip` desenha para a esquerda.
 * No lado do reboque, faixa branca com a marca do ecossistema (config/branding.json) — o texto nunca é espelhado. */
export function truckSprite(variant: number, flip: boolean): PropSprite {
  // united: надпись на борту — имя бренда экземпляра; кэш учитывает его, чтобы смена бренда не оставила старую фуру
  const label = BRAND.toUpperCase();
  const key = `truck:${variant % TRUCK_CABS.length}:${flip ? 1 : 0}:${label}`;
  const hit = cache.get(key);
  if (hit) return hit;
  const [body, dark, light] = TRUCK_CABS[variant % TRUCK_CABS.length];
  const [c, ctx] = makeCanvas(106, 34);
  // геометрия (кабина, прицеп, колёса): может зеркалиться
  ctx.save();
  if (flip) {
    ctx.translate(106, 0);
    ctx.scale(-1, 1);
  }
  shadowEllipse(ctx, 53, 30, 48, 2.5, 0.3);
  const o = '#2e3648';
  // прицеп (фургон с бортом и оранжевой полосой) — x=30..96
  ctx.fillStyle = o;
  ctx.fillRect(30, 5, 66, 19);
  ctx.fillStyle = '#f6f2e8';
  ctx.fillRect(31, 6, 64, 17);
  ctx.fillStyle = '#e2ddcf';
  ctx.fillRect(31, 20, 64, 3);
  ctx.fillStyle = '#f2a33a';
  ctx.fillRect(31, 6, 64, 3);
  // шасси прицепа
  ctx.fillStyle = '#4a5468';
  ctx.fillRect(34, 24, 58, 3);
  // кабина (спереди, справа) — не перекрывает борт прицепа
  ctx.fillStyle = o;
  ctx.fillRect(94, 11, 10, 13);
  ctx.fillStyle = body;
  ctx.fillRect(95, 12, 8, 11);
  ctx.fillStyle = light;
  ctx.fillRect(95, 12, 8, 1);
  ctx.fillStyle = '#3a5f86';
  ctx.fillRect(97, 14, 4, 4);
  ctx.fillStyle = '#9cc7ec';
  ctx.fillRect(97, 14, 2, 1);
  // фара и фонарь
  ctx.fillStyle = '#fff3c4';
  ctx.fillRect(103, 18, 1, 3);
  ctx.fillStyle = '#e04a3a';
  ctx.fillRect(30, 18, 1, 3);
  ctx.restore();
  // надпись бренда синим (#0474bc — цвет логотипа) на белом борту, без зеркала
  ctx.fillStyle = '#0474bc';
  ctx.font = 'bold 10px "Segoe UI", sans-serif';
  ctx.textBaseline = 'middle';
  const tw = ctx.measureText(label).width;
  const size = Math.min(10, (10 * 58) / tw); // ужать, если не влезает в борт
  ctx.font = `bold ${size.toFixed(1)}px "Segoe UI", sans-serif`;
  const w = ctx.measureText(label).width;
  // борт прицепа: справа x=32..94 (едет вправо), после зеркала слева x=106-94..106-32=12..74
  const side: [number, number] = flip ? [12, 74] : [32, 94];
  const tx = Math.round((side[0] + side[1] - w) / 2);
  ctx.fillText(label, tx, 17);
  // колёса
  ctx.save();
  if (flip) {
    ctx.translate(106, 0);
    ctx.scale(-1, 1);
  }
  for (const wx of [40, 72, 96]) {
    ctx.fillStyle = o;
    ctx.fillRect(wx, 26, 6, 6);
    ctx.fillStyle = '#6b7385';
    ctx.fillRect(wx + 1, 27, 4, 4);
    ctx.fillStyle = '#9aa3b5';
    ctx.fillRect(wx + 2, 28, 2, 1);
  }
  ctx.restore();
  const s = { canvas: c, ax: 53, ay: 30 };
  cache.set(key, s);
  return s;
}

/** Вывеска приёмной (united): панель в фирменных синих тонах с надписью бренда из config/branding.json. */
export interface BrandSign {
  canvas: HTMLCanvasElement;
  w: number;
  h: number;
}

const signs = new Map<string, BrandSign>();

/**
 * Вывеска приёмной по бренду экземпляра: панель 16 px высотой, внутри — растровая надпись
 * (ui/brand-art.ts). Для незнакомого `mark` возвращает null: тогда остаётся процедурная вывеска
 * с названием бренда текстом (world/render/overlay.ts).
 */
export function brandSignSprite(): BrandSign | null {
  const key = `sign:${BRAND_MARK}`;
  const hit = signs.get(key);
  if (hit) return hit;
  const art = brandWordmark();
  const size = brandWordmarkSize();
  if (!art || !size) return null;
  const w = size.w + 12;
  const h = 16;
  const [c, ctx] = makeCanvas(w, h);
  // три фирменных синих полосы: тёмная рама, основной фон, светлая кромка сверху
  ctx.fillStyle = '#035a8c';
  ctx.fillRect(0, 0, w, h);
  ctx.fillStyle = '#0474bc';
  ctx.fillRect(1, 1, w - 2, h - 2);
  ctx.fillStyle = '#2f93d6';
  ctx.fillRect(1, 1, w - 2, 1);
  drawPixelRows(ctx, art.rows, Math.round((w - size.w) / 2), Math.round((h - size.h) / 2), '#ffffff');
  const s = { canvas: c, w, h };
  signs.set(key, s);
  return s;
}

/** Sombra de contato sob os personagens. */
export function shadowSprite(): PropSprite {
  const hit = cache.get('shadow');
  if (hit) return hit;
  const [c, ctx] = makeCanvas(14, 6);
  shadowEllipse(ctx, 7, 3, 6, 2, 0.28);
  const s = { canvas: c, ax: 7, ay: 3 };
  cache.set('shadow', s);
  return s;
}

/** Brilho radial (desenhado com composição aditiva). */
export function glowSprite(color: string, size = 64): HTMLCanvasElement {
  const key = `glow:${color}:${size}`;
  const hit = cache.get(key);
  if (hit) return hit.canvas;
  const [c, ctx] = makeCanvas(size, size);
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  const [r, gg, b] = hex(color);
  g.addColorStop(0, `rgba(${r},${gg},${b},0.9)`);
  g.addColorStop(0.4, `rgba(${r},${gg},${b},0.35)`);
  g.addColorStop(1, `rgba(${r},${gg},${b},0)`);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  cache.set(key, { canvas: c, ax: size / 2, ay: size / 2 });
  return c;
}
