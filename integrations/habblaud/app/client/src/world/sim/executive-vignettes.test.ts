import { describe, expect, it } from 'vitest';
import { CORE_COLS, CORRIDOR_Y, TILE } from '../constants';
import { layoutExterior } from '../layout/exterior';
import { officeEpisodes, pickOfficeEpisode } from './executive-episodes';

describe('decorative office scenes', () => {
  it('rotates distinct short conversations among the decorative cast and loops', () => {
    const scenes = officeEpisodes.map((_, i) => pickOfficeEpisode(i));
    expect(new Set(scenes.map(x => x.title)).size).toBe(5);
    expect(pickOfficeEpisode(scenes.length)).toBe(scenes[0]);
    expect(new Set(scenes.map(x => x.location)).size).toBe(2);
    expect(new Set(scenes.flatMap(scene => scene.beats.map(([who]) => who))).size).toBe(3);
    for (const { beats, location } of scenes) {
      expect(beats).toHaveLength(4);
      expect(new Set(beats.map(([who]) => who)).size).toBe(2);
      expect(beats.some(([who]) => who === 'reception')).toBe(location === 'reception');
      expect(beats.every(([, text]) => text.trim().length > 0 && text.length <= 86 && !text.startsWith('Сценка'))).toBe(true);
      expect(new Set(beats.map(([, , pose]) => pose)).size).toBeGreaterThanOrEqual(3);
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
