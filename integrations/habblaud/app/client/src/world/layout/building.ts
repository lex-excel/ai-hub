// Montagem do prédio: núcleo + corredor + salas de projeto -> grade de caminhabilidade e spots.
import { FURNITURE } from '../../art/api';
import { BRAND_MARK } from '../../ui/brand';
import { BUILDING_H, COL_W } from '../constants';
import { BLOCKED, FREE, SEAT, WalkGrid } from '../path/grid';
import { furnitureBlocks, furnitureIsSeat } from './builder';
import { layoutCafe, layoutLounge, layoutReception } from './core';
import { layoutCorridor } from './corridor';
import { layoutDirectors, PARKING, WEST_ENTRANCE } from './executive';
import { buildingRect } from './geometry';
import type { AreaLayout, SpotDef, TileRect } from './types';
import { SMOKE_GRID_W, smokePaint, smokeSpots } from '../smoke/zone';

export interface BuildingLayout {
  cols: number;
  rect: TileRect;
  core: AreaLayout[];
  corridor: AreaLayout;
  rooms: AreaLayout[];
  grid: WalkGrid;
  spots: SpotDef[];
}

const coreCache = new Map<boolean, AreaLayout[]>();

/** Áreas fixas do núcleo (calculadas uma vez). */
export function coreAreas(workLobby = BRAND_MARK === 'metiz'): AreaLayout[] {
  let core = coreCache.get(workLobby);
  if (!core) {
    core = [layoutReception(workLobby), layoutDirectors(), layoutCafe(), layoutLounge()];
    coreCache.set(workLobby, core);
  }
  return core;
}

/** Marca na grade as células caminháveis de uma área, os bloqueios e os assentos. */
export function paintArea(grid: WalkGrid, area: AreaLayout): void {
  for (const r of area.walkable) grid.fill(r.x, r.y, r.w, r.h, FREE);
  for (const r of area.blocked ?? []) grid.fill(r.x, r.y, r.w, r.h, BLOCKED);
  for (const f of area.furniture) {
    const def = FURNITURE[f.kind];
    if (def.mount !== 'floor') continue;
    const { w, h } = def.footprint;
    if (furnitureBlocks(f.kind)) grid.fill(f.tx, f.ty, w, h, BLOCKED);
    else if (furnitureIsSeat(f.kind)) {
      for (let y = f.ty; y < f.ty + h; y++) for (let x = f.tx; x < f.tx + w; x++) if (grid.get(x, y) === FREE) grid.set(x, y, SEAT);
    }
  }
}

export function buildWalkGrid(cols: number, areas: readonly AreaLayout[], version = 0, smoke = false): WalkGrid {
  const west = Math.max(smoke ? SMOKE_GRID_W : 0, -PARKING.x);
  const grid = new WalkGrid(cols * COL_W + west, BUILDING_H, version, -west);
  for (const a of areas) paintArea(grid, a);
  if (smoke) smokePaint((x, y, v) => grid.set(x, y, v), FREE, BLOCKED);
  grid.fill(-4, PARKING.y, 3, PARKING.h, FREE);
  grid.fill(PARKING.via.x, PARKING.y, 1, PARKING.via.y - PARKING.y + 1, FREE);
  grid.set(WEST_ENTRANCE.x, WEST_ENTRANCE.y, FREE);
  return grid;
}

export function assembleBuilding(cols: number, rooms: readonly AreaLayout[], version = 0, smoke = false, workLobby = BRAND_MARK === 'metiz'): BuildingLayout {
  const core = coreAreas(workLobby);
  const corridor = layoutCorridor(cols, true);
  const all = [...core, corridor, ...rooms];
  const grid = buildWalkGrid(cols, all, version, smoke);
  const spots: SpotDef[] = [];
  for (const a of all) spots.push(...a.spots);
  if (smoke) spots.push(...smokeSpots());
  return { cols, rect: buildingRect(cols), core, corridor, rooms: [...rooms], grid, spots };
}
