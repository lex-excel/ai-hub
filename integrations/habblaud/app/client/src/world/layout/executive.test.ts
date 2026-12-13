import { expect, it } from 'vitest';
import { CORE_COLS, SOUTH_Y, TILE } from '../constants';
import { assembleBuilding } from './building';
import { RECEPTION_ID } from './core';
import { DIRECTORS_ID, OFFICE_DOOR, RECEPTION_GUEST, WEST_ENTRANCE } from './executive';

it('shares one continuous directors’ room between both doorways, desks and guest seats', () => {
  const { core, grid } = assembleBuilding(CORE_COLS, []);
  const room = core.find((area) => area.id === DIRECTORS_ID)!;
  expect(core.map((area) => area.id)).not.toContain('core:meeting');
  expect(room.rect.w).toBe(16);
  expect(room.floors).toHaveLength(1);
  expect(room.floors[0].w).toBe(16 * TILE);
  expect(room.walls.filter((wall) => wall.kind === 'cap')).toHaveLength(2);
  expect(room.extraDoors).toHaveLength(1);
  const seats = room.spots.filter((spot) => /^(director:|briefing$|meeting$)/.test(spot.group ?? ''));
  expect(seats).toHaveLength(12);
  const connected = grid.reachableFrom(OFFICE_DOOR.x, OFFICE_DOOR.y);
  for (const point of [...seats.map(({ tx, ty }) => ({ x: tx, y: ty })), { x: 10, y: SOUTH_Y }]) {
    expect(connected[grid.index(point.x, point.y)], `unreachable: ${JSON.stringify(point)}`).toBe(1);
  }
});

it('keeps the receptionist, elevator and guest approach reachable from the west entrance', () => {
  const { core, grid } = assembleBuilding(CORE_COLS, []);
  const reception = core.find((area) => area.id === RECEPTION_ID)!;
  const spots = reception.spots.filter((spot) => spot.kind === 'elevator' || spot.group === 'reception');
  expect(spots).toHaveLength(3);
  const routes = grid.reachableFrom(WEST_ENTRANCE.x, WEST_ENTRANCE.y);
  for (const point of [...spots.map(({ tx, ty }) => ({ x: tx, y: ty })), ...RECEPTION_GUEST]) {
    expect(routes[grid.index(point.x, point.y)], `unreachable: ${JSON.stringify(point)}`).toBe(1);
  }
});
