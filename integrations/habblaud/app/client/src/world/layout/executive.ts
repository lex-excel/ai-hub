import type { WallStyle } from '../../art/api';
import { CORRIDOR_Y, ROOM_H, SOUTH_Y } from '../constants';
import { SMOKE_DOOR } from '../smoke/zone';
import { AreaBuilder } from './builder';
import type { AreaLayout } from './types';

export const DIRECTORS_ID = 'core:directors';
export const RECEPTION_WORK = { x: 9, y: 5 };
export const WORK_RECEPTION_WORK = { x: 10, y: 3 };
export const WORK_RECEPTION_GUEST = { x: 10, y: 5 };
export const RECEPTION_GUEST = [{ x: 9, y: 7 }, { x: 10, y: 7 }] as const;
export const OFFICE_DOOR = { x: 4, y: CORRIDOR_Y + 4 };
export const WEST_ENTRANCE = SMOKE_DOOR;
export const PARKING = {
  x: -11, y: 3, w: 10, h: 8,
  via: { x: -1, y: CORRIDOR_Y + 2 },
  bays: [{ x: -6, y: 5 }, { x: -6, y: 7 }, { x: -6, y: 9 }],
  roadX: -19,
} as const;

const WOOD: WallStyle = { base: '#d8cbb7', trim: '#426b61', pattern: 'wood_panel' };
const GALLERY: WallStyle = { base: '#c3dbcf', trim: '#365b53', pattern: 'plain' };

export function layoutDirectors(): AreaLayout {
  const b = new AreaBuilder(DIRECTORS_ID, 'directors', { x: 0, y: SOUTH_Y, w: 16, h: ROOM_H });
  b.floor('wood', 0, 0, 16, 12, 204, '#a67b55');
  b.rug(0.8, 3.65, 5.2, 6.6, '#873d4d', 206);
  b.rug(7.15, 4.5, 7.7, 4.75, '#28756d', 208);
  b.face(0.5, 6.5, WOOD, [{ lx: 3, w: 2 }]);
  b.face(7, 8.5, GALLERY, [{ lx: 9, w: 2 }]);
  b.wall('door_frame', 4);
  b.wall('door_frame', 10);
  b.wall('sign', 1.75);
  b.wall('painting', 6);
  b.wall('tv', 12.35);
  b.wall('poster', 14.7, 'rocket');
  b.south(0.5, 15, 11, { ...WOOD, exterior: true });
  b.cap(0, 0, 0.5, 12, WOOD);
  b.cap(15.5, 0, 0.5, 12, GALLERY);
  b.walk(1, 2, 14, 9);
  b.walk(3, 0, 2, 2);
  b.walk(9, 0, 2, 2);
  b.area.door = { x: 3, y: SOUTH_Y, w: 2, h: 2 };
  b.area.extraDoors = [{ x: 9, y: SOUTH_Y, w: 2, h: 2 }];

  // Two workstations, one continuous room: the open gallery connects the desks and guest table.
  for (const [i, [x, y]] of [[1, 5], [3, 8]].entries()) {
    b.furn('desk_back', x, y, 'dark');
    b.seat('executive', 'office_chair_front', x, y - 1, 'down', i ? 'red' : 'green', { group: 'director:' + i, dx: 3 });
  }
  b.furn('bookshelf', 1, 2);
  b.furn('floor_lamp', 5, 3);
  b.furn('plant_tall', 1, 9, 'ficus');
  b.furn('plant_small', 5, 10, 'succulent');
  b.spot('executive', 1, 8, 'up', { group: 'briefing' });
  b.spot('executive', 2, 8, 'up', { group: 'briefing' });

  b.furn('conference_table', 8, 6);
  for (const x of [8, 9, 11, 12]) {
    b.seat('executive', 'stool', x, 5, 'down', undefined, { group: 'meeting' });
    b.seat('executive', 'stool', x, 8, 'up', undefined, { group: 'meeting' });
  }
  b.furn('plant_tall', 14, 2, 'monstera');
  b.furn('floor_lamp', 14, 6);
  b.furn('plant_tall', 14, 9, 'bonsai');
  b.seat('armchair', 'armchair', 8, 10, 'right', 'right', { order: 0.6 });
  b.furn('coffee_table', 9, 10);
  b.seat('armchair', 'armchair', 10, 10, 'left', 'left', { order: 0.61 });
  return b.build();
}
