// Mundo do escritório: liga a simulação (sim/), o desenho (render/), a câmera e a entrada,
// e implementa o contrato WorldApi consumido pela UI.
import * as artModule from '../art';
import { TILE, type ArtModule } from '../art/api';
import type { OfficeStore } from '../net/store';
import { DEFAULT_WORLD_OPTIONS, seasonFor, seasonalThemeFor, type Selection, type SocialEvent, type SoundCue, type TourTarget, type TourView, type WorldApi, type WorldOptions, type WorldPlayback } from './api';
import { loadWorldAssets, type WorldAssets } from './assets';
import { Camera, overviewFrame, type Bounds } from './camera';
import { createDebug, type WorldDebug } from './debug';
import { BUILDING_H, COL_W } from './constants';
import { RECEPTION_ID } from './layout/core';
import { inRect } from './layout/geometry';
import { attachInput, type Hit } from './input';
import type { AgentInfo } from '../../../shared/types';
import { tr } from '../../../shared/i18n';
import { rebaseSnapshot } from './playback';
import { Overlay } from './render/overlay';
import { Renderer } from './render/renderer';
import { Sim, type VisitLight } from './sim/sim';
import { NO_INTENT, VISITOR_ID, visitorInfo, type VisitorIntent } from './sim/visitor';
import { SoundCues } from './sound-cues';
import { SMOKE_TILES } from './smoke/zone';
import { DIRECTORS_ID, PARKING } from './layout/executive';
import { isHubTaskCharacter } from './sim/behavior';
import { KINDS } from './social/gathering';

export * from './api';
export type { WorldDebug } from './debug';

const art: ArtModule = artModule;

/** O que a cena Visita usa do mundo dela (createWorld com `visit: true`). */
export interface VisitWorld {
  /** O meu personagem entra pelo elevador (null tira). */
  setVisitor(me: { name: string; look: 'f' | 'm'; parts?: AgentInfo['parts'] } | null): void;
  /** O teclado: para onde o visitante anda. */
  setIntent(intent: VisitorIntent): void;
  /** Luzes do prédio (apagado, discreto, ao vivo). */
  setLight(mode: VisitLight): void;
  /** Perto de um elevador, livre para sair? */
  atExit(): boolean;
  /** Anda até o elevador mais perto, entra e some; `done` quando a porta fecha. */
  exit(done: () => void): boolean;
  /** Posição do visitante na tela (px CSS), para a dica "Sair (E)"; null fora da tela ou sem visitante. */
  visitorScreen(): { x: number; y: number } | null;
  /** O quadro da parede da recepção na tela (px CSS): o lugar do quadro de carimbos da portaria; null fora da tela. */
  boardScreen(): { x: number; y: number; w: number; h: number } | null;
}

export interface CreateWorldOptions {
  /**
   * Visita a um prédio do mundo (cena Visita): `Sim` sem nada que dependa do tempo do status (SimMode.visit), o
   * visitante andando com o teclado e o clique (a câmera o segue) e as carteiras da vida social na chave `world:`.
   */
  visit?: boolean;
}

export function createWorld(canvas: HTMLCanvasElement, store: OfficeStore, o: CreateWorldOptions = {}): WorldApi & { debug: WorldDebug; visit: VisitWorld } {
  let options: WorldOptions = { ...DEFAULT_WORLD_OPTIONS };
  const visitMode = !!o.visit;
  const camera = new Camera();
  // Simulação e desenho são recriados quando o timelapse entra, pula ou sai (rebuild).
  let sim = new Sim(art, () => options, undefined, { visit: visitMode, display: !visitMode, executive: !visitMode });
  let renderer = new Renderer(canvas, art, sim, camera);
  let overlay = new Overlay(renderer.ctx, sim, renderer, camera);
  let assets: WorldAssets | null = null;
  /** Timelapse ligado: relógio próprio do mundo (`worldNow`), acelerado pelo fator de animação. */
  let playback: WorldPlayback | null = null;
  let worldNow = 0;
  const selectCbs = new Set<(s: Selection) => void>();
  const hoverCbs = new Set<(id: string | null) => void>();
  const socialCbs = new Set<(e: SocialEvent) => void>();
  const soundCbs = new Set<(c: SoundCue) => void>();
  let openHubPlans: (() => void) | undefined;
  const roomMenuCbs = new Set<(roomId: string, at: { x: number; y: number }) => void>();
  let cues = new SoundCues(sim, camera);
  let selection: Selection = null;
  let hover: string | null = null;
  let mouse: { x: number; y: number } | null = null;
  let raf = 0;
  let lastTs = 0;
  let hiddenAt = 0;
  /** Escritório fora da tela (cidade aberta): sem laço de desenho nem teclado da câmera. */
  let suspended = false;
  let suspendedAt = 0;
  let overviewActive = true;
  let tourActive = false;
  let normalTourInsets: typeof camera.insets | null = null;
  let framed = false;
  let lastCols = -1;
  const abort = new AbortController();

  // ------------------------------------------------------------------ tamanho/DPR

  let sized = false;
  const resize = () => {
    const dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (!w || !h || (w === camera.viewW && h === camera.viewH && dpr === camera.dpr && sized)) return;
    sized = true;
    const pw = Math.floor(w * dpr);
    const ph = Math.floor(h * dpr);
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    camera.setView(w, h, dpr);
    refreshFrame(false);
  };

  const buildingRect = () => ({ x: 0, y: 0, w: sim.building.cols * COL_W * TILE, h: BUILDING_H * TILE });

  const overviewRect = () => {
    const b = buildingRect();
    const x = sim.executive ? Math.min(b.x, PARKING.x * TILE)
      : options.smokeArea ? Math.min(b.x, SMOKE_TILES.x0 * TILE) : b.x;
    return { ...b, x, w: b.w + b.x - x };
  };

  const updateBounds = () => {
    const b = buildingRect();
    // Граница обзора включает курилку, когда она включена.
    camera.bounds = { x: b.x - 9 * TILE, y: b.y - 6 * TILE, w: b.w + 16 * TILE, h: b.h + 18 * TILE };
    const fit = overviewFrame(overviewRect(), camera.viewW, camera.viewH, camera.insets).zoom;
    camera.minZoom = Math.min(1, fit);
  };

  const overviewTarget = () => {
    // При включённой курилке оставляем у её левого края треть прежнего отступа, если ширина позволяет.
    const f = overviewFrame(overviewRect(), camera.viewW, camera.viewH, camera.insets, sim.executive || options.smokeArea ? 1 / 3 : 1);
    const c = camera.centerFor(f.cx, f.cy, f.zoom);
    return { x: c.x - f.dx / f.zoom, y: c.y - f.dy / f.zoom, zoom: f.zoom };
  };

  const overview = (animate = true) => {
    overviewActive = true;
    camera.follow = null;
    camera.stop();
    const o = overviewTarget();
    if (animate) camera.animateTo(o.x, o.y, o.zoom, Date.now(), 420);
    else {
      camera.x = o.x;
      camera.y = o.y;
      camera.zoom = o.zoom;
    }
  };

  const refreshFrame = (animate: boolean) => {
    updateBounds();
    if (overviewActive) overview(animate);
    else camera.clamp();
  };

  // ------------------------------------------------------------------ seleção e foco

  const emitSelect = () => selectCbs.forEach((cb) => cb(selection));

  const sameSelection = (a: Selection, b: Selection) => a === b || (!!a && !!b && a.type === b.type && a.id === b.id);

  const setSelection = (sel: Selection, focus = false) => {
    const same = sameSelection(sel, selection);
    selection = sel;
    // com "seguir selecionado" ligado, a câmera acompanha o agente escolhido (ou para de seguir)
    if (options.followSelected) {
      camera.follow = sel?.type === 'agent' ? sel.id : null;
      if (camera.follow) overviewActive = false;
    }
    if (focus && sel) {
      if (sel.type === 'agent') focusAgent(sel.id, { follow: options.followSelected });
      else focusRoom(sel.id);
    }
    if (!same) emitSelect();
  };

  const focusAgent = (id: string, opts: { follow?: boolean } = {}) => {
    const ch = sim.person(id);
    if (!ch) return;
    overviewActive = false;
    const zoom = Math.max(camera.zoom, camera.snapZoom(3));
    const c = camera.centerFor(ch.x, ch.y - 12, zoom);
    camera.animateTo(c.x, c.y, zoom, Date.now(), 420);
    camera.follow = opts.follow ? id : null;
  };

  const focusRoom = (id: string) => {
    const layout = sim.rooms.get(id)?.layout ?? sim.building.core.find((room) => room.id === id);
    if (!layout) return;
    overviewActive = false;
    camera.follow = null;
    const r = layout.rect;
    const rect = { x: r.x * TILE, y: r.y * TILE - 8, w: r.w * TILE, h: r.h * TILE + 16 };
    const fit = camera.fitZoom(rect, 40);
    const zoom = Math.min(4, Math.max(camera.minZoom, camera.snapZoom(fit, 'down')));
    const c = camera.centerFor(rect.x + rect.w / 2, rect.y + rect.h / 2, zoom);
    camera.animateTo(c.x, c.y, zoom, Date.now(), 420);
  };

  // На экскурсии скрыты все реальные названия, метки задач и всплывающие события.
  // Симуляция живёт как прежде: управляем только кадром и видимостью интерфейса.
  const roleId = (role: string): string => 'ai-hub-role-' + role;
  const roomBounds = (id?: string): Bounds | null => {
    if (!id) return null;
    const r = (sim.rooms.get(id)?.layout ?? sim.building.core.find(room => room.id === id))?.rect;
    return r ? { x: r.x * TILE, y: r.y * TILE, w: r.w * TILE, h: r.h * TILE } : null;
  };
  const hubRoomId = (room: 'management' | 'work' | 'control') =>
    room === 'management' ? sim.person(roleId('conductor'))?.roomId ?? sim.person(roleId('analyst'))?.roomId
      ?? [...sim.rooms.values()].find(r => r.info.name.includes('Управление'))?.id : 'ai-hub:' + room;
  const startTour = (): TourView | undefined => {
    if (tourActive || playback || visitMode || suspended) return;
    const saved = { x: camera.x, y: camera.y, zoom: camera.zoom, follow: camera.follow, overview: overviewActive };
    normalTourInsets = { ...camera.insets };
    tourActive = true;
    let target: TourTarget = 'overview';
    let follows: string | null = null;
    let restored = false;
    const targetBounds = () => {
      if (follows) {
        const person = sim.person(follows);
        if (person) return { x: person.x - 19, y: person.y - 34, w: 38, h: 41 };
      }
      switch (target) {
        case 'reception': return roomBounds(RECEPTION_ID);
        case 'directors': return roomBounds(DIRECTORS_ID) ?? roomBounds(RECEPTION_ID);
        case 'management': case 'conductor': case 'analyst': return roomBounds(hubRoomId('management')) ?? roomBounds(RECEPTION_ID);
        case 'control': case 'auditor': return roomBounds(hubRoomId('control'));
        case 'work': return roomBounds(hubRoomId('work'));
        default: return null;
      }
    };
    return {
      focus(next, inset, reduced) {
        if (restored) return;
        target = next;
        camera.insets = { top: inset.top, bottom: inset.bottom, left: 0, right: 0 };
        updateBounds();
        follows = null;
        if (!reduced && (next === 'conductor' || next === 'analyst' || next === 'auditor')) {
          const id = roleId(next);
          if (sim.person(id)) follows = id;
        }
        const rect = targetBounds();
        if (!rect) { overview(!reduced); return; }
        overviewActive = false;
        camera.follow = follows;
        camera.stop();
        const zoom = Math.min(follows ? 3.5 : 4, Math.max(camera.minZoom, camera.fitZoom(rect, 25)));
        const center = camera.centerFor(rect.x + rect.w / 2, rect.y + rect.h / 2, zoom);
        if (reduced) { camera.x = center.x; camera.y = center.y; camera.zoom = zoom; camera.clamp(); }
        else camera.animateTo(center.x, center.y, zoom, Date.now(), 850);
      },
      bounds() {
        if (restored) return null;
        const r = targetBounds();
        if (!r) return null;
        const a = camera.worldToScreen(r.x, r.y), b = camera.worldToScreen(r.x + r.w, r.y + r.h);
        return { x: a.x, y: a.y, w: b.x - a.x, h: b.y - a.y };
      },
      restore() {
        if (restored) return;
        restored = true;
        tourActive = false;
        if (normalTourInsets) camera.insets = normalTourInsets;
        normalTourInsets = null;
        updateBounds();
        camera.stop();
        overviewActive = saved.overview;
        if (saved.overview) overview(false);
        else {
          camera.x = saved.x; camera.y = saved.y; camera.zoom = saved.zoom;
          camera.follow = saved.follow && sim.person(saved.follow) ? saved.follow : null;
          camera.clamp();
        }
      },
    };
  };

  let watched = '';
  const watchScene = () => {
    if (!sim.executive) return;
    const targets = new Map<string, { name: string; roomId?: string; agentId: string; priority: number }>();
    const priority = { meeting: 0, pair: 1, desk: 3 };
    for (const ch of sim.chars.values()) {
      if (ch.inside || ch.arriving || ch.leaving || ch.gone || ch.replan) continue;
      const scene = ch.officeScene;
      if (scene?.kind === 'desk' && ch.atSpot === ch.homeSpot) {
        targets.set(ch.id, { name: scene.title, agentId: ch.id, priority: priority.desk });
      } else if (scene && scene.kind !== 'desk' && ch.tempSpots.length) {
        targets.set(scene.roomId, { name: scene.title, roomId: scene.roomId, agentId: ch.id, priority: priority[scene.kind] });
      } else if ((ch.mode === 'work' || ch.mode === 'shell') && !isHubTaskCharacter(ch.id)) {
        const name = ch.info.name + (ch.mode === 'shell' ? ' ждёт результата команды' : ' за работой');
        targets.set(ch.id, { name, agentId: ch.id, priority: 2 });
      } else if (ch.gathering?.host === ch.id && ch.gathering.phase === 'run') {
        targets.set(ch.id, { name: tr(KINDS[ch.gathering.kind].label), agentId: ch.id, priority: 4 });
      }
    }
    const episode = sim.executive.episode;
    if (episode) {
      targets.set('office-episode', { name: episode.title, roomId: episode.roomId, agentId: '', priority: 0 });
    } else if (sim.executive.report && !targets.has(DIRECTORS_ID)) {
      targets.set(DIRECTORS_ID, { name: 'Встреча в кабинете директоров', roomId: DIRECTORS_ID, agentId: '', priority: 0 });
    }
    const ordered = [...targets].sort(([, a], [, b]) => a.priority - b.priority);
    if (!ordered.length) return;
    const [id, target] = ordered[(ordered.findIndex(([key]) => key === watched) + 1) % ordered.length];
    watched = id;
    if (target.roomId) focusRoom(target.roomId);
    else focusAgent(target.agentId);
    return target.name;
  };

  const zoomStep = (steps: number, sx = camera.viewW / 2, sy = camera.viewH / 2) => {
    overviewActive = false;
    camera.zoomAt(camera.stepZoom(steps), sx, sy, Date.now(), true);
  };

  // ------------------------------------------------------------------ hit-test

  const pick = (sx: number, sy: number): Hit => {
    const w = camera.screenToWorld(sx, sy);
    let best: string | null = null;
    let bestDepth = -Infinity;
    const slack = Math.max(1, 3 / camera.zoom);
    for (const [id, h] of renderer.heads) {
      if (!h.visible || id === VISITOR_ID || sim.executive?.cast.has(id)) continue;
      if (w.x < h.bx - slack || w.x > h.bx + h.bw + slack || w.y < h.by - slack || w.y > h.by + h.bh + slack) continue;
      if (h.depth > bestDepth) {
        bestDepth = h.depth;
        best = id;
      }
    }
    if (best) return { type: 'agent', id: best };
    const tx = Math.floor(w.x / TILE);
    const ty = Math.floor(w.y / TILE);
    for (const room of sim.rooms.values()) if (room.present && !room.ghost && inRect(room.layout.rect, tx, ty)) return { type: 'room', id: room.id };
    return null;
  };

  const setHover = (id: string | null) => {
    if (id === hover) return;
    hover = id;
    canvas.style.cursor = id ? 'pointer' : 'grab';
    hoverCbs.forEach((cb) => cb(id));
  };

  /** Visita: um toque no chão leva o visitante até lá (num agente, abre o cartão dele). */
  const visitClick = (hit: Hit, at: { x: number; y: number }) => {
    if (hit?.type === 'agent') return setSelection(hit);
    setSelection(null);
    const w = camera.screenToWorld(at.x, at.y);
    if (sim.visitorWalkTo(Math.floor(w.x / TILE), Math.floor(w.y / TILE))) followVisitor();
  };
  const followVisitor = () => {
    if (!sim.visitor) return;
    overviewActive = false;
    camera.follow = VISITOR_ID;
  };

  const detachInput = attachInput(canvas, camera, {
    pick,
    click: (hit, at) => {
      if (visitMode) return visitClick(hit, at);
      const p = camera.screenToWorld(at.x, at.y);
      if (hit?.type !== 'agent' && openHubPlans && renderer.hitsHubPlans(p.x, p.y)) return openHubPlans();
      setSelection(hit);
    },
    doubleClick: (hit) => {
      if (hit?.type === 'agent') {
        setSelection(hit);
        focusAgent(hit.id, { follow: true });
      } else if (hit?.type === 'room') focusRoom(hit.id);
    },
    hover: (sx, sy, inside) => {
      mouse = inside ? { x: sx, y: sy } : null;
      if (!inside) setHover(null);
    },
    interact: () => {
      overviewActive = false;
      camera.follow = null;
      camera.stop();
    },
    overview: () => overview(true),
    zoomStep,
    active: () => !suspended,
    keys: () => !visitMode,
  });

  // ------------------------------------------------------------------ dados

  const onSnapshot = () => {
    const snap = store.snapshot;
    if (!snap) return;
    try {
      // No timelapse, os horários do snapshot vão para o relógio do mundo (world/playback.ts).
      if (playback) sim.applySnapshot(rebaseSnapshot(snap, worldNow - snap.serverTime), worldNow);
      else sim.applySnapshot(snap, Date.now());
    } catch (err) {
      console.error('[mundo] snapshot inválido ignorado', err);
    }
  };
  const offSnapshot = store.on('snapshot', onSnapshot);
  if (store.snapshot) onSnapshot();

  void loadWorldAssets(abort.signal).then((a) => {
    if (!a) return;
    assets = a;
    renderer.setAssets(a);
  });

  // medições de texto em cache: refaz quando alguma fonte termina de carregar
  if (document.fonts) document.fonts.addEventListener?.('loadingdone', () => overlay.resetCaches(), { signal: abort.signal });
  // load() existe no navegador; ambientes sem FontFaceSet completo (jsdom, testes) não têm.
  if (typeof document.fonts?.load === 'function') void document.fonts.load('11px "Habblaud Coin"', '🪙').catch(() => undefined);

  // ------------------------------------------------------------------ laço

  const loop = (ts: number) => {
    raf = requestAnimationFrame(loop);
    const real = Date.now();
    const realDt = lastTs ? Math.min(0.1, Math.max(0, (ts - lastTs) / 1000)) : 1 / 60;
    lastTs = ts;
    // Timelapse: simulação e desenho no relógio do mundo (acelerado ou parado); a câmera segue no tempo real.
    const k = playback ? Math.max(0, playback.scale()) : 1;
    const dt = realDt * k;
    if (playback) worldNow += dt * 1000;
    const now = playback ? worldNow : real;
    try {
      resize();
      sim.update(dt, now);
      // partidas e apostas resolvidas: para o feed (as do timelapse são encenação do passado: ficam fora)
      const events = sim.social.events;
      if (events.length) {
        if (!playback) for (const e of events) for (const cb of socialCbs) cb(e);
        events.length = 0;
      }
      const date = new Date(playback ? playback.clock() : real);
      const season = seasonFor(options.season, date);
      let theme = seasonalThemeFor(options.theme, date);
      if (!options.theme || options.theme === 'auto') {
        if ((theme === 'christmas' && season !== 'winter') || (theme === 'halloween' && season !== 'autumn')) theme = 'none';
      }
      renderer.sync(theme, season);
      const firstSnapshot = !framed && sim.initialized;
      if (firstSnapshot || sim.building.cols !== lastCols) {
        lastCols = sim.building.cols;
        framed ||= sim.initialized;
        refreshFrame(!firstSnapshot);
      }
      // visita: andando pelo teclado, a câmera vai junto
      if (visitMode && sim.visitor && (sim.visitorIntent.dx || sim.visitorIntent.dy) && camera.follow !== VISITOR_ID) followVisitor();
      const followCh = camera.follow ? sim.person(camera.follow) : undefined;
      if (camera.follow && !followCh) camera.follow = null;
      camera.update(real, followCh ? camera.centerFor(followCh.x, followCh.y - 12, camera.zoom) : null, realDt, !overviewActive);
      const drawnSelection = tourActive ? { agent: null, room: null, hover: null }
        : { agent: selection?.type === 'agent' ? selection.id : null, room: selection?.type === 'room' ? selection.id : null, hover };
      renderer.frame(now, dt, options, drawnSelection, tourActive);
      if (!tourActive) overlay.draw(now, options, drawnSelection);
      renderer.pruneHeads();
      // No timelapse o mundo fica mudo: o teclado e o elevador em alta velocidade só fariam barulho.
      if (soundCbs.size && !playback && !tourActive) cues.update(now, (c) => soundCbs.forEach((cb) => cb(c)));
      if (mouse) {
        const hit = pick(mouse.x, mouse.y);
        setHover(hit?.type === 'agent' ? hit.id : null);
      }
      // seleção de quem já foi embora
      if (selection?.type === 'agent' && !sim.chars.has(selection.id)) setSelection(null);
      if (selection?.type === 'room' && !sim.rooms.has(selection.id)) setSelection(null);
    } catch (err) {
      console.error('[mundo] erro no frame', err);
    }
  };

  const onVisibility = () => {
    if (suspended) return;
    if (document.hidden) {
      hiddenAt = Date.now();
      return;
    }
    lastTs = 0;
    if (hiddenAt && Date.now() - hiddenAt > 5000) sim.fastForward(playback ? worldNow : Date.now());
    hiddenAt = 0;
  };

  // Botão direito numa sala (ou num agente dentro dela): a UI oferece renomear a sala.
  const onContextMenu = (e: MouseEvent) => {
    if (!roomMenuCbs.size) return;
    const r = canvas.getBoundingClientRect();
    const sx = e.clientX - r.left;
    const sy = e.clientY - r.top;
    const hit = pick(sx, sy);
    const w = camera.screenToWorld(sx, sy);
    const roomId =
      hit?.type === 'room'
        ? hit.id
        : hit?.type === 'agent'
          ? (sim.chars.get(hit.id)?.roomId ?? null)
          : ([...sim.rooms.values()].find((room) => room.present && !room.ghost && inRect(room.layout.rect, Math.floor(w.x / TILE), Math.floor(w.y / TILE)))?.id ?? null);
    if (!roomId || !sim.rooms.has(roomId)) return;
    e.preventDefault();
    roomMenuCbs.forEach((cb) => cb(roomId, { x: e.clientX, y: e.clientY }));
  };
  canvas.addEventListener('contextmenu', onContextMenu);
  window.addEventListener('resize', resize);
  document.addEventListener('visibilitychange', onVisibility);
  resize();
  raf = requestAnimationFrame(loop);

  // ------------------------------------------------------------------ depuração

  const markMoved = () => (overviewActive = false);
  let debug = createDebug(sim, renderer, camera, markMoved);

  // ------------------------------------------------------------------ timelapse

  /**
   * Recomeça simulação e desenho do zero (o próximo snapshot é a carga inicial: todos já no lugar).
   * No timelapse as carteiras ficam só em memória, sem tocar nas moedinhas guardadas no navegador.
   */
  const rebuild = () => {
    // As carteiras ao vivo gravam a cada 5 s: não perde o que mudou desde a última vez (no replay, não grava nada).
    sim.social.wallets.save(Date.now());
    sim = new Sim(art, () => options, playback ? null : undefined, { visit: visitMode, display: !visitMode && !playback, executive: !visitMode && !playback });
    renderer = new Renderer(canvas, art, sim, camera);
    if (assets) renderer.setAssets(assets);
    if (playback) {
      const p = playback;
      renderer.clock = () => p.clock();
    }
    overlay = new Overlay(renderer.ctx, sim, renderer, camera);
    debug = createDebug(sim, renderer, camera, markMoved);
    cues = new SoundCues(sim, camera);
    lastCols = -1;
    framed = false;
    setHover(null);
  };

  return {
    select: (sel, opts) => setSelection(sel, !!opts?.focus),
    getSelection: () => selection,
    onSelect: (cb) => {
      selectCbs.add(cb);
      return () => void selectCbs.delete(cb);
    },
    onHover: (cb) => {
      hoverCbs.add(cb);
      return () => void hoverCbs.delete(cb);
    },
    focusAgent,
    focusRoom,
    startTour,
    watchScene,
    overview: () => overview(true),
    zoomBy: (factor) => {
      if (!Number.isFinite(factor) || factor <= 0 || factor === 1) return;
      const target = camera.snapZoom(camera.zoom * factor, factor > 1 ? 'up' : 'down');
      if (Math.abs(target - camera.zoom) < 1e-3) zoomStep(factor > 1 ? 1 : -1);
      else {
        overviewActive = false;
        camera.zoomAt(target, camera.viewW / 2, camera.viewH / 2, Date.now(), true);
      }
    },
    getOptions: () => ({ ...options }),
    setOptions: (o) => {
      const smokeChanged = o.smokeArea !== undefined && o.smokeArea !== options.smokeArea;
      options = { ...options, ...o };
      if (o.followSelected !== undefined) {
        camera.follow = o.followSelected && selection?.type === 'agent' ? selection.id : null;
        if (camera.follow) overviewActive = false;
      }
      // united: курилка меняет сетку и места — пересобираем здание сразу (кто был в кармане, возвращается внутрь)
      if (smokeChanged) {
        sim.relayout(true);
        refreshFrame(true);
      }
    },
    setViewInsets: (ins) => {
      const v = (n: number | undefined, cur: number) => (typeof n === 'number' && Number.isFinite(n) ? Math.max(0, n) : cur);
      const cur = normalTourInsets ?? camera.insets;
      const next = { top: v(ins.top, cur.top), right: v(ins.right, cur.right), bottom: v(ins.bottom, cur.bottom), left: v(ins.left, cur.left) };
      if (tourActive) { normalTourInsets = next; return; }
      camera.insets = next;
      refreshFrame(framed);
    },
    screenPositionOf: (id) => {
      const h = renderer.heads.get(id);
      if (!h || !h.visible) return null;
      const p = camera.worldToScreen(h.x, h.y - 2);
      if (p.x < 0 || p.y < 0 || p.x > camera.viewW || p.y > camera.viewH) return null;
      return p;
    },
    social: (id) => sim.social.info(id),
    onHubPlans: (cb) => { openHubPlans = cb; },
    onRoomContextMenu: (cb) => {
      roomMenuCbs.add(cb);
      return () => void roomMenuCbs.delete(cb);
    },
    onSocialEvent: (cb) => {
      socialCbs.add(cb);
      return () => void socialCbs.delete(cb);
    },
    setPlayback: (p) => {
      playback = p;
      worldNow = p ? p.clock() : 0;
      rebuild();
    },
    onSound: (cb) => {
      soundCbs.add(cb);
      return () => void soundCbs.delete(cb);
    },
    setSuspended: (on) => {
      if (on === suspended) return;
      suspended = on;
      if (on) {
        cancelAnimationFrame(raf);
        suspendedAt = Date.now();
        setHover(null);
        mouse = null;
        return;
      }
      lastTs = 0;
      if (suspendedAt && Date.now() - suspendedAt > 5000) sim.fastForward(playback ? worldNow : Date.now());
      suspendedAt = 0;
      hiddenAt = 0;
      raf = requestAnimationFrame(loop);
    },
    destroy: () => {
      cancelAnimationFrame(raf);
      abort.abort();
      offSnapshot();
      detachInput();
      window.removeEventListener('resize', resize);
      canvas.removeEventListener('contextmenu', onContextMenu);
      document.removeEventListener('visibilitychange', onVisibility);
      selectCbs.clear();
      hoverCbs.clear();
      socialCbs.clear();
      soundCbs.clear();
    },
    get debug() {
      return debug;
    },
    visit: {
      setVisitor: (me) => {
        if (!visitMode) return;
        sim.setVisitor(me ? visitorInfo(me, Date.now()) : null, Date.now());
      },
      setIntent: (intent) => {
        sim.visitorIntent = visitMode ? { ...intent } : { ...NO_INTENT };
      },
      setLight: (mode) => {
        if (!visitMode || sim.visitLight === mode) return;
        sim.visitLight = mode;
        sim.applyVisitLight(Date.now());
      },
      atExit: () => visitMode && !!sim.visitorElevator(),
      exit: (done) => {
        if (!visitMode || !sim.visitorExit(done)) return false;
        followVisitor();
        return true;
      },
      visitorScreen: () => {
        const h = renderer.heads.get(VISITOR_ID);
        if (!h || !h.visible) return null;
        const p = camera.worldToScreen(h.x, h.y - 2);
        if (p.x < 0 || p.y < 0 || p.x > camera.viewW || p.y > camera.viewH) return null;
        return p;
      },
      boardScreen: () => {
        const r = visitMode ? renderer.paintingRect(RECEPTION_ID) : null;
        if (!r) return null;
        const a = camera.worldToScreen(r.x, r.y);
        const b = camera.worldToScreen(r.x + r.w, r.y + r.h);
        if (b.x < 0 || b.y < 0 || a.x > camera.viewW || a.y > camera.viewH) return null;
        return { x: a.x, y: a.y, w: b.x - a.x, h: b.y - a.y };
      },
    },
  };
}
