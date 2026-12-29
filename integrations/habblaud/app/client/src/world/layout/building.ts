// Montagem do prédio: núcleo + corredor + salas de projeto -> grade de caminhabilidade e spots.
import { FURNITURE } from '../../art/api';
import { BRAND_MARK } from '../../ui/brand';
import { BUILDING_H, COL_W, CORRIDOR_Y, EXT_WEST, EXT_EAST, EXT_NORTH, TILE, DEFERRED_GROUNDS } from '../constants';
import { BLOCKED, FREE, SEAT, OUTDOOR, WalkGrid } from '../path/grid';
import { furnitureBlocks, furnitureIsSeat } from './builder';
import { layoutCafe, layoutLounge, layoutReception } from './core';
import { layoutCorridor } from './corridor';
import { layoutDirectors, PARKING, WEST_ENTRANCE } from './executive';
import { buildingRect } from './geometry';
import { layoutExterior } from './exterior';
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
  deferredGrounds: {x:number;y:number}[][];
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
  const west = Math.max(EXT_WEST, smoke ? SMOKE_GRID_W : 0, -PARKING.x);
  const width=cols*COL_W;
  const grid = new WalkGrid(width + west + EXT_EAST, BUILDING_H + 4 + EXT_NORTH, version, -west, -EXT_NORTH, BUILDING_H+DEFERRED_GROUNDS.south);
  for (const a of areas) paintArea(grid, a);
  if (smoke) smokePaint((x, y, v) => grid.set(x, y, v), FREE, BLOCKED);
  grid.fill(-4, PARKING.y, 3, PARKING.h, FREE);
  grid.fill(PARKING.via.x, PARKING.y, 1, PARKING.via.y - PARKING.y + 1, FREE);
  grid.set(WEST_ENTRANCE.x, WEST_ENTRANCE.y, FREE);
  grid.fill(-3, CORRIDOR_Y + 2, 3, 1, FREE);
  grid.fill(-3, CORRIDOR_Y + 3, 2, BUILDING_H + 3 - (CORRIDOR_Y + 3), FREE);
  grid.fill(-3, BUILDING_H + 2, cols * COL_W + 3, 2, FREE);
  // Preserve the existing path network. Add only the landscaped envelope on this side of traffic.
  // Keep a one-tile buffer at every outer wall; the existing west entrance stays the sole connection.
  const ext=layoutExterior(cols,smoke);
  const occupied=new Set<number>();
  for(const p of ext.props){
    if(!['tree','pine','bush','hedge','lamp','bench','totem','rock','parkbench','lantern','bin','ashtray','smokesign'].includes(p.kind))continue;
    const x=Math.floor(p.x/TILE),y=Math.floor((p.y-1)/TILE);
    if(grid.inside(x,y))occupied.add(grid.index(x,y));
  }
  for(let y=grid.oy+1;y<BUILDING_H+4;y++)for(let x=grid.ox+1;x<width+EXT_EAST-1;x++){
    if(!deferredGroundZone(x,y,width)||occupied.has(grid.index(x,y)))continue;
    if(!grid.walkable(x,y))grid.set(x,y,OUTDOOR);
  }
  return grid;
}

// 1 north forest; 2 west woodland; 3 east woodland; 4 southern garden/sidewalk.
// Far-side forest is separated by a vehicle road with no pedestrian crossing in the art.
export function deferredGroundZone(x:number,y:number,width:number):number {
  const g=DEFERRED_GROUNDS;
  if(x < -g.west || x >= width+g.east || y < -g.north || y > BUILDING_H+g.south)return 0;
  if(y<=-2)return 1;
  if(y>=BUILDING_H)return 4;
  if(x<=-2){
    // The driveway is asphalt, not a playground. Existing entrance walkway is retained separately.
    if(y>=PARKING.y&&y<PARKING.y+PARKING.h&&x>=PARKING.roadX&&x<=-4)return 0;
    if(y>=CORRIDOR_Y&&y<=CORRIDOR_Y+5&&x>=-8)return 0;
    return 2;
  }
  if(x>=width)return 3;
  return 0;
}

export function assembleBuilding(cols: number, rooms: readonly AreaLayout[], version = 0, smoke = false, workLobby = BRAND_MARK === 'metiz'): BuildingLayout {
  const core = coreAreas(workLobby);
  const corridor = layoutCorridor(cols, true);
  const all = [...core, corridor, ...rooms];
  const grid = buildWalkGrid(cols, all, version, smoke);
  const spots: SpotDef[] = [];
  for (const a of all) spots.push(...a.spots);
  if (smoke) spots.push(...smokeSpots());
  const reached=grid.reachableFrom(WEST_ENTRANCE.x,WEST_ENTRANCE.y,grid.outdoorMaxY);
  const deferredGrounds:{x:number;y:number}[][]=[[],[],[],[]];
  for(let y=grid.oy+1;y<grid.oy+grid.h;y++)for(let x=grid.ox+1;x<grid.ox+grid.w-1;x++){
    const zone=deferredGroundZone(x,y,cols*COL_W);
    if(zone&&grid.get(x,y)===OUTDOOR&&reached[grid.index(x,y)])deferredGrounds[zone-1]!.push({x,y});
  }
  return { deferredGrounds, cols, rect: buildingRect(cols), core, corridor, rooms: [...rooms], grid, spots };
}
