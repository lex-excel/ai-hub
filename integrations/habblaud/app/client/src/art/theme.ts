// Temas de sala (puros): paletas claras e bem distintas. Sementes consecutivas (slots vizinhos)
// recebem temas diferentes; a ordem da lista alterna famílias de cor de propósito.
import type { RoomTheme } from './api';

// united: палитра AI-Hub — холодные светлые ковры, белые стены, акценты фирменный синий (#0474bc),
// тёмная сталь и сигнальный жёлтый; соседние слоты получают разные акценты.
const THEMES: readonly RoomTheme[] = [
  { carpet: '#cfd8e2', carpet2: '#c3cdd9', wall: { base: '#f3f6f9', trim: '#9fb0c4', pattern: 'plain' }, accent: '#0474bc', deskVariant: 'white', chairVariant: 'blue' },
  { carpet: '#dbe3ea', carpet2: '#d0dae3', wall: { base: '#f7f9fb', trim: '#7f96ab', pattern: 'stripes' }, accent: '#3d4754', deskVariant: 'wood', chairVariant: 'black' },
  { carpet: '#c9d6e2', carpet2: '#bdcbda', wall: { base: '#eef4f9', trim: '#6f93b3', pattern: 'wood_panel' }, accent: '#ffc200', deskVariant: 'white', chairVariant: 'black' },
  { carpet: '#d5dde5', carpet2: '#c9d3dd', wall: { base: '#f4f7fa', trim: '#8d9aa8', pattern: 'plain' }, accent: '#0474bc', deskVariant: 'white', chairVariant: 'gray' },
  { carpet: '#e3e9ee', carpet2: '#d8e0e7', wall: { base: '#fbfcfd', trim: '#a9b6c3', pattern: 'tiles' }, accent: '#0f5288', deskVariant: 'dark', chairVariant: 'black' },
  { carpet: '#c3d3e3', carpet2: '#b7c9db', wall: { base: '#f1f6fa', trim: '#5f8db5', pattern: 'stripes' }, accent: '#2f8ad0', deskVariant: 'white', chairVariant: 'blue' },
  { carpet: '#c5cdd6', carpet2: '#b9c2cc', wall: { base: '#e9edf1', trim: '#7d8b9c', pattern: 'brick' }, accent: '#ffc200', deskVariant: 'dark', chairVariant: 'gray' },
  { carpet: '#d0dbe6', carpet2: '#c4d1de', wall: { base: '#f5f8fb', trim: '#86a3c0', pattern: 'stripes' }, accent: '#0474bc', deskVariant: 'wood', chairVariant: 'blue' },
  { carpet: '#dde4ea', carpet2: '#d2dae2', wall: { base: '#f0f4f7', trim: '#98a8b8', pattern: 'wood_panel' }, accent: '#3d4754', deskVariant: 'white', chairVariant: 'gray' },
  { carpet: '#c8d5e1', carpet2: '#bccbd9', wall: { base: '#f6f9fb', trim: '#6f93b3', pattern: 'plain' }, accent: '#1b6db0', deskVariant: 'dark', chairVariant: 'blue' },
];

export const THEME_COUNT = THEMES.length;

export function roomTheme(seed: number): RoomTheme {
  const n = THEMES.length;
  const t = THEMES[((Math.floor(seed) % n) + n) % n];
  return { ...t, wall: { ...t.wall } };
}
