import { OFFICE_TOUR, OFFICE_TOUR_SECONDS, tourProgress, tourStep } from './office-tour-scenes';
import type { TourView, WorldApi } from '../world/api';
import './office-tour.css';

function element<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text = ''): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  el.className = className;
  if (text) el.textContent = text;
  return el;
}

export function officeTourButton(root: HTMLElement, world: WorldApi, available: () => boolean): HTMLButtonElement {
  const trigger = element('button', 'ui-btn office-tour-trigger', 'Демонстрация');
  trigger.type = 'button';
  trigger.setAttribute('aria-haspopup', 'dialog');
  trigger.title = 'Экскурсия по ИИ-офису: 1 мин 18 с';
  trigger.addEventListener('click', () => {
    if (!available() || !world.startTour || document.querySelector('.office-tour[open]')) return;
    show(root, world, trigger);
  });
  return trigger;
}

function show(root: HTMLElement, world: WorldApi, trigger: HTMLButtonElement): void {
  const dialog = element('dialog', 'office-tour');
  dialog.setAttribute('aria-labelledby', 'office-tour-title');
  dialog.setAttribute('aria-describedby', 'office-tour-caption');
  const brand = element('header', 'office-tour__header');
  const heading = element('span', 'office-tour__kicker', 'AI-HUB / ДЕМОНСТРАЦИЯ');
  const flag = element('span', 'office-tour__flag', 'Учебный пример');
  const counter = element('span', 'office-tour__counter');
  brand.append(heading, flag, counter);
  const highlight = element('div', 'office-tour__highlight');
  const marker = element('span', 'office-tour__marker');
  highlight.setAttribute('aria-hidden', 'true');
  const card = element('section', 'office-tour__card');
  const narrative = element('div', 'office-tour__narrative');
  narrative.setAttribute('aria-live', 'polite');
  const label = element('span', 'office-tour__label');
  const title = element('h2', 'office-tour__title'); title.id = 'office-tour-title';
  const caption = element('p', 'office-tour__caption'); caption.id = 'office-tour-caption';
  const points = element('ul', 'office-tour__points');
  narrative.append(label, title, caption, points);
  const controls = element('div', 'office-tour__controls');
  const buttons = element('div', 'office-tour__buttons');
  const progress = element('progress', 'office-tour__progress');
  progress.max = 1;
  progress.setAttribute('aria-label', 'Ход демонстрации');
  const duration = element('span', 'office-tour__duration');
  const prev = button('Назад', () => go(index - 1));
  const play = button('Пауза', toggle);
  const next = button('Далее', () => go(index + 1));
  const close = button('Выйти', () => dialog.close());
  const timeline = element('div', 'office-tour__timeline');
  timeline.append(progress, duration);
  buttons.append(prev, play, next, close);
  controls.append(timeline, buttons);
  card.append(narrative, controls);
  dialog.append(brand, highlight, marker, card);
  document.body.append(dialog);
  let view: TourView | undefined;
  let index = 0, elapsed = 0, last = 0, raf = 0;
  let paused = false;
  let resize: ResizeObserver | undefined;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  function button(text: string, action: () => void): HTMLButtonElement {
    const b = element('button', 'office-tour__button', text);
    b.type = 'button';
    b.addEventListener('click', action);
    return b;
  }
  const clock = (secs: number) => Math.floor(secs / 60) + ':' + String(Math.floor(secs % 60)).padStart(2, '0');

  function focusScene(): void {
    const bounds = card.getBoundingClientRect();
    view?.focus(OFFICE_TOUR[index].target, { top: Math.ceil(brand.getBoundingClientRect().bottom + 36), bottom: Math.ceil(window.innerHeight - bounds.top + 18) }, reduced.matches);
  }
  function go(request: number): void {
    index = Math.max(0, Math.min(OFFICE_TOUR.length - 1, request));
    elapsed = 0;
    last = 0;
    const scene = OFFICE_TOUR[index];
    counter.textContent = String(index + 1).padStart(2, '0') + ' / ' + String(OFFICE_TOUR.length).padStart(2, '0');
    label.textContent = scene.label;
    title.textContent = scene.title;
    caption.textContent = scene.caption;
    points.hidden = scene.points.length === 0;
    points.replaceChildren(...scene.points.map(point => element('li', 'office-tour__point', point)));
    marker.textContent = scene.label;
    prev.disabled = index === 0;
    next.disabled = index === OFFICE_TOUR.length - 1;
    play.textContent = paused ? 'Продолжить' : 'Пауза';
    close.textContent = 'Выйти';
    focusScene();
  }
  function toggle(): void {
    paused = !paused;
    last = 0;
    play.textContent = paused ? 'Продолжить' : 'Пауза';
  }
  function draw(now: number): void {
    const dt = last ? Math.min(100, now - last) : 0;
    last = now;
    if (!dialog.open) return;
    const playing = !document.hidden && !paused;
    if (playing) elapsed += dt;
    const step = tourStep(index, elapsed, playing);
    if (step === 'finish') { dialog.close(); return; }
    if (step === 'next') go(index + 1);
    const ratio = tourProgress(index, elapsed);
    progress.value = ratio;
    duration.textContent = clock(Math.round(ratio * OFFICE_TOUR_SECONDS)) + ' / ' + clock(OFFICE_TOUR_SECONDS);
    const rect = view?.bounds();
    const capTop = card.getBoundingClientRect().top;
    const left = rect ? Math.max(8, rect.x) : 0;
    const right = rect ? Math.min(window.innerWidth - 8, rect.x + rect.w) : 0;
    const top = rect ? Math.max(brand.getBoundingClientRect().bottom + 30, rect.y) : 0;
    const bottom = rect ? Math.min(capTop - 10, rect.y + rect.h) : 0;
    const visible = right - left > 16 && bottom - top > 16;
    highlight.hidden = marker.hidden = !visible;
    if (visible) {
      highlight.style.left = left + 'px'; highlight.style.top = top + 'px';
      highlight.style.width = right - left + 'px'; highlight.style.height = bottom - top + 'px';
      marker.style.left = Math.min(left, window.innerWidth - marker.offsetWidth - 12) + 'px';
      marker.style.top = top - 28 + 'px';
    }
    raf = requestAnimationFrame(draw);
  }
  const onKey = (e: KeyboardEvent) => {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    // Оставляем браузеру Tab и активацию кнопок, но не пропускаем клавиши к офису.
    e.stopImmediatePropagation();
    if (e.key === 'Escape' || e.key === 'ArrowLeft' || e.key === 'ArrowRight' || (e.code === 'Space' && !(e.target instanceof HTMLButtonElement))) {
      e.preventDefault();
      if (e.key === 'Escape') dialog.close();
      else if (e.key === 'ArrowLeft') go(index - 1);
      else if (e.key === 'ArrowRight') go(index + 1);
      else toggle();
    }
  };
  const resetClock = () => { last = 0; };
  dialog.addEventListener('close', () => {
    cancelAnimationFrame(raf);
    resize?.disconnect();
    reduced.removeEventListener('change', focusScene);
    document.removeEventListener('visibilitychange', resetClock);
    window.removeEventListener('keydown', onKey, true);
    window.removeEventListener('resize', focusScene);
    view?.restore();
    root.classList.remove('office-tour-obscured');
    dialog.remove();
    trigger.focus({ preventScroll: true });
  }, { once: true });
  try {
    dialog.showModal();
    view = world.startTour?.();
    if (!view) { dialog.close(); return; }
    root.classList.add('office-tour-obscured');
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('resize', focusScene);
    document.addEventListener('visibilitychange', resetClock);
    reduced.addEventListener('change', focusScene);
    if (typeof ResizeObserver !== 'undefined') { resize = new ResizeObserver(focusScene); resize.observe(card); }
    go(0);
    close.focus({ preventScroll: true });
    raf = requestAnimationFrame(draw);
  } catch (error) {
    if (dialog.open) dialog.close();
    else dialog.remove();
    console.error('Не удалось открыть демонстрацию ИИ-офиса', error);
  }
}
