import type { WallStyle } from '../../art/api';
import { CORRIDOR_Y, ROOM_H, SOUTH_Y } from '../constants';
import { SMOKE_DOOR } from '../smoke/zone';
import { AreaBuilder } from './builder';
import type { AreaLayout } from './types';

export const DIRECTORS_ID = 'core:directors';
export const MEETING_ID = 'core:meeting';
export const RECEPTION_WORK = { x: 9, y: 5 };
export const RECEPTION_GUEST = [{ x: 9, y: 7 }, { x: 10, y: 7 }] as const;
export const OFFICE_DOOR = { x: 4, y: CORRIDOR_Y + 4 };
export const WEST_ENTRANCE = SMOKE_DOOR;
export const PARKING = {
  x: -11, y: 3, w: 10, h: 8,
  via: { x: -1, y: CORRIDOR_Y + 2 },
  bays: [{ x: -6, y: 5 }, { x: -6, y: 7 }, { x: -6, y: 9 }],
  roadX: -19,
} as const;

const WOOD: WallStyle = { base: '#ded3c4', trim: '#8e7258', pattern: 'wood_panel' };
const MEETING: WallStyle = { base: '#dce5e7', trim: '#758f96', pattern: 'plain' };

export function layoutDirectors(): AreaLayout {
  const b = new AreaBuilder(DIRECTORS_ID, 'directors', { x: 0, y: SOUTH_Y, w: 6, h: ROOM_H });
  b.floor('wood', 0, 0, 6, 12, 204);
  b.rug(1, 5.2, 4, 4.2, '#754859', 206);
  b.face(0.5, 5, WOOD, [{ lx: 3, w: 2 }]);
  b.wall('door_frame', 4);
  b.wall('sign', 1.8);
  b.south(0.5, 5, 11, { ...WOOD, exterior: true });
  b.cap(0, 0, 0.5, 12, WOOD);
  b.cap(5.5, 0, 0.5, 12, WOOD);
  b.walk(1, 2, 4, 9);
  b.walk(3, 0, 2, 2);
  b.area.door = { x: 3, y: SOUTH_Y, w: 2, h: 2 };
  for (const [i, [x, y]] of [[1, 5], [3, 8]].entries()) {
    b.furn('desk_back', x, y, 'dark');
    b.seat('executive', 'office_chair_front', x, y - 1, 'down', 'black', { group: 'director:' + i, dx: 3 });
  }
  b.furn('binder_shelf', 1, 3);
  b.furn('plant_tall', 1, 9, 'ficus');
  b.spot('executive', 1, 8, 'up', { group: 'briefing' });
  b.spot('executive', 2, 8, 'up', { group: 'briefing' });
  return b.build();
}

export function layoutMeeting(): AreaLayout {
  const b = new AreaBuilder(MEETING_ID, 'meeting', { x: 6, y: SOUTH_Y, w: 10, h: ROOM_H });
  b.floor('wood', 0, 0, 10, 12, 207);
  b.rug(1.5, 4.25, 7.2, 5.35, '#4e6c73', 208);
  b.face(0.5, 9, MEETING, [{ lx: 3, w: 2 }]);
  b.wall('door_frame', 4);
  b.wall('tv', 8);
  b.wall('sign', 1.65);
  b.south(0.5, 9, 11, { ...MEETING, exterior: true });
  b.cap(0, 0, 0.5, 12, MEETING);
  b.cap(9.5, 0, 0.5, 12, MEETING);
  b.walk(1, 2, 8, 9);
  b.walk(3, 0, 2, 2);
  b.area.door = { x: 9, y: SOUTH_Y, w: 2, h: 2 };
  b.furn('conference_table', 2, 6);
  for (const x of [2, 3, 5, 6]) {
    b.seat('executive', 'stool', x, 5, 'down', undefined, { group: 'meeting' });
    b.seat('executive', 'stool', x, 8, 'up', undefined, { group: 'meeting' });
  }
  b.furn('plant_tall', 8, 9, 'monstera');
  return b.build();
}
