import { TILE } from '../constants';
import { PARKING } from '../layout/executive';
import { movingCarX, type ExecutiveOffice } from '../sim/executive';
import { parkingCarSprite, type PropSprite } from './props';

export interface ParkingCar {
  x: number;
  y: number;
  dir: 1 | -1;
  moving: boolean;
  lightOffset: number;
  sprite: PropSprite;
}

export function parkingCars(office: ExecutiveOffice | null, now: number): ParkingCar[] {
  const cars: ParkingCar[] = [];
  if (!office) return cars;
  for (const vehicle of office.vehicles) {
    if (vehicle.state === 'away') continue;
    const moving = vehicle.state !== 'parked';
    const dir = vehicle.state === 'out' ? -1 : 1;
    const sprite = parkingCarSprite(vehicle.color, dir < 0, vehicle.suv, !moving && now - vehicle.since < 650);
    cars.push({
      x: movingCarX(vehicle, now),
      y: PARKING.bays[vehicle.bay].y * TILE + 6,
      dir, moving, sprite,
      lightOffset: sprite.ax - 2,
    });
  }
  return cars;
}

export function drawParkingMarks(ctx: CanvasRenderingContext2D): void {
  ctx.save();
  ctx.fillStyle = '#a8b3ba';
  const x = PARKING.x * TILE;
  const y = PARKING.y * TILE;
  ctx.fillRect(x, y + 2, 2, (PARKING.h - 1) * TILE);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.font = 'bold 8px system-ui, sans-serif';
  ctx.fillStyle = '#e8eef3';
  ctx.fillText('ПАРКОВКА', x + 14, y + 9);
  for (const [i, bay] of PARKING.bays.entries()) {
    const by = bay.y * TILE;
    ctx.strokeStyle = '#bbc1bc';
    ctx.lineWidth = 1;
    const left = bay.x * TILE - 26;
    const right = bay.x * TILE + 26;
    ctx.beginPath();
    ctx.moveTo(left, by - 9);
    ctx.lineTo(right, by - 9);
    ctx.lineTo(right, by + 10);
    ctx.lineTo(left, by + 10);
    ctx.stroke();
    ctx.fillStyle = '#e3e8ed';
    ctx.fillText(i === 2 ? 'ГОСТИ' : '0' + (i + 1), bay.x * TILE - 58, by);
  }
  ctx.restore();
}

export function drawExecutiveScreen(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, report: ExecutiveOffice['report']): void {
  ctx.fillStyle = '#111c28';
  ctx.fillRect(x, y, w, h);
  if (!report) return;
  const heights = report === 'delivery' ? [0.5, 0.74, 0.42] : report === 'prototype' ? [0.27, 0.55, 0.82] : [0.75, 0.48, 0.64];
  ctx.fillStyle = '#697e92';
  ctx.fillRect(x + 2, y + h - 2, w - 4, 1);
  ctx.fillRect(x + 2, y + 2, w - 4, 1);
  heights.forEach((scale, i) => {
    const bar = Math.max(1, Math.round((h - 4) * scale));
    ctx.fillStyle = ['#82aee9', '#cdbc72', '#80cbb0'][i];
    ctx.fillRect(x + 3 + i * (w - 5) / 3, y + h - 3 - bar, Math.max(2, (w - 9) / 5), bar);
  });
}
