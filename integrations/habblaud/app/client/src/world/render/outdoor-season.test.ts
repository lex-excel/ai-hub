import { describe, expect, it } from 'vitest';
import { BUILDING_H, TILE } from '../constants';
import { drawYardArt, yardDecorations } from './outdoor-season';

describe('winter courtyard', () => {
  it('puts one figure and one mailbox on the lawn only in winter', () => {
    const group = yardDecorations('winter').filter(d => d.kind === 'frost' || d.kind === 'postbox');
    expect(group.map(d => d.kind)).toEqual(['frost', 'postbox']);
    expect(group.every(d => d.y > BUILDING_H * TILE)).toBe(true);
    expect(group[1].x - group[0].x).toBeGreaterThanOrEqual(40);
    for (const season of ['spring', 'summer', 'autumn'] as const) {
      expect(yardDecorations(season).some(d => d.kind === 'frost' || d.kind === 'postbox')).toBe(false);
    }
  });

  it('renders a red coat, white trim, and a pale envelope with red seal', () => {
    const pixel = (art: ReturnType<typeof drawYardArt>, x: number, y: number) =>
      [...art.data.slice((y * art.w + x) * 4, (y * art.w + x) * 4 + 4)];
    const frost = drawYardArt('frost');
    expect(pixel(frost, 16, 45)).toEqual([216, 68, 81, 255]);
    expect(pixel(frost, 17, 55)).toEqual([237, 244, 241, 255]);
    const mailbox = drawYardArt('postbox');
    expect(pixel(mailbox, 20, 48)).toEqual([255, 243, 208, 255]);
    expect(pixel(mailbox, 19, 46)).toEqual([190, 50, 70, 255]);
  });
});
