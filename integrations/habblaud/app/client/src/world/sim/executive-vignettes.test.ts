import { describe, expect, it } from 'vitest';
import { CORE_COLS, CORRIDOR_Y, TILE } from '../constants';
import { layoutExterior } from '../layout/exterior';
import { officeVignette } from './executive';

describe('decorative office scenes', () => {
  it('rotates distinct short conversations among the decorative cast and loops', () => {
    const scenes = [0, 1, 2, 3, 4].map(officeVignette);
    expect(new Set(scenes).size).toBe(5);
    expect(officeVignette(5)).toBe(scenes[0]);
    expect(new Set(scenes.flatMap(scene => scene.map(([who]) => who))).size).toBe(3);
    for (const lines of scenes) {
      expect(lines).toHaveLength(2);
      expect(lines[0][0]).not.toBe(lines[1][0]);
      expect(lines.every(([, text]) => text.trim().length > 0 && text.length <= 80)).toBe(true);
    }
  });

  it('keeps the west flowerbed out of the entrance even when the exterior rest area is on', () => {
    for (const smoke of [false, true]) {
      const flowerbed = layoutExterior(CORE_COLS, smoke).props.filter(prop => prop.seed === 801 || prop.seed === 802);
      expect(flowerbed).toHaveLength(2);
      expect(flowerbed.every(prop => prop.kind === 'flowers' && prop.y < CORRIDOR_Y * TILE)).toBe(true);
    }
  });
});
