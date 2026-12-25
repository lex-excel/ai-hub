import type { AgentInfo } from '../../../../shared/types';
import type { Appearance, ArtModule, Dir, HeldItem, Pose } from '../../art/api';
import { TILE } from '../constants';
import { BRAND_MARK } from '../../ui/brand';
import { displayNames } from '../office-cast';
import { DIRECTORS_ID, OFFICE_DOOR, PARKING, RECEPTION_GUEST, WEST_ENTRANCE, WORK_RECEPTION_GUEST } from '../layout/executive';
import { pickOfficeEpisode, pickWorkOfficeEpisode, type EpisodeScreen } from './executive-episodes';
import { RECEPTION_ID } from '../layout/core';
import type { SpotDef } from '../layout/types';
import { DESK_DISCUSSIONS, MEETING_AGENDAS, WORK_DESK_DISCUSSIONS, WORK_MEETING_AGENDAS, type Agenda, type Discussion, type OfficeScene } from './staff-scenes';
import { isHubTaskCharacter } from './behavior';
import {
  directorFor,
  emojiFor,
  HubReactionBook,
  hubSceneLines,
  pickHubReaction,
  type HubReaction,
  type HubTaskSignal,
} from './hub-reaction';
import { Character } from './character';
import { ORCHESTRATOR_SCALE } from './orchestrator';
import type { Sim } from './sim';

const workCast = BRAND_MARK === 'metiz';

type Point = { x: number; y: number };
type Director = 0 | 1;
type VehicleState = 'away' | 'in' | 'parked' | 'out';
type Scene = Generator<number, void>;
export interface ExecutiveVehicle {
  bay: number;
  state: VehicleState;
  since: number;
  color: string;
  suv: boolean;
}

export const DRIVE_MS = 3000;
const CAR_DOOR_MS = 450;
const BOTH: readonly Director[] = [0, 1];
const ASSISTANT_SCALE = 0.8;

function makePerson(art: ArtModule, key: string, name: string, role: string,
  look: 'm' | 'f', seed: number, style: Partial<Appearance>, roomId = DIRECTORS_ID,
  permanent = false): Character {
  const id = '@executive:' + key;
  const info: AgentInfo = {
    id, name, role, look, roomId, seed, kind: 'main', account: '', sessionId: id, status: 'idle',
    startedAt: 0, lastEventAt: 0, statusSince: 0, recent: [], tasks: [],
    stats: { toolCalls: 0, tokensIn: 0, tokensOut: 0, subagents: 0 },
    ...(permanent ? { permanent: true as const } : {}),
  };
  return new Character(info, { ...art.appearanceFromSeed(seed, { look, sub: false }), ...style });
}

export class ExecutiveOffice {
  readonly cast = new Map<string, Character>();
  readonly directors: readonly [Character, Character];
  readonly receptionist: Character;
  readonly vehicles: ExecutiveVehicle[] = [
    { bay: 0, state: 'away', since: 0, color: '#191e28', suv: true },
    { bay: 1, state: 'away', since: 0, color: '#191e28', suv: true },
    { bay: 2, state: 'away', since: 0, color: '#8897a9', suv: false },
  ];
  report: EpisodeScreen | null = null;
  episode: { title: string; roomId: string } | null = null;
  readonly roundsActive = false;
  private timeline: Scene;
  private nextAt: number | null = null;
  /** После утреннего приезда семья может реагировать на хаб; до этого — только сценарий дня. */
  private dayReady = false;
  /** Начатый визит к карточке хаба: ведёт сцену, пока не закончится. */
  private hubStage: Scene | null = null;
  private readonly hubBook = new HubReactionBook();
  private pair: Scene | null = null;
  private pairAt: number | null = null;
  private nextPair = 0;
  private nextAgenda = 0;
  private nextEpisode = 0;
  private now = 0;

  constructor(private readonly art: ArtModule, private readonly sim: Sim, private readonly rng = Math.random) {
    this.directors = [
      makePerson(art, 'lead', displayNames.lead ?? 'Директор', displayNames.leadRole ?? 'Директор', 'm', 1878, workCast ? {
        skin: '#ffe2cc', hair: '#87593a', eyes: '#2f5f9e', hairStyle: 'side_part', facialHair: 'none',
        topStyle: 'shirt_tie', top: '#243f6c', topAccent: '#a63853',
        bottom: '#293746', accessory: 'none', lanyard: null,
      } : {
        skin: '#f7dcc4', hair: '#a97b52', eyes: '#3f7fbf', hairStyle: 'side_part', facialHair: 'none',
        topStyle: 'shirt_tie', top: '#26324c', topAccent: '#2f998f',
        bottom: '#252a34', shoes: '#161a21', accessory: 'none', lanyard: '#d2a94f',
      }, DIRECTORS_ID, true),
      makePerson(art, 'director', displayNames.director ?? 'Директор', displayNames.directorRole ?? 'Директор', workCast ? 'm' : 'f', 4181, workCast ? {
        hairStyle: 'short', topStyle: 'shirt_tie', top: '#343944', topAccent: '#7396bd',
        bottom: '#2d323b', accessory: 'glasses', accessoryColor: '#20252d', lanyard: null,
      } : {
        skin: '#f3d3bb', hair: '#6b4a35', eyes: '#4b6b52', hairStyle: 'bob', facialHair: 'none',
        topStyle: 'jacket', top: '#805062', topAccent: '#e5c398',
        bottom: '#3a3f47', bottomStyle: 'skirt', accessory: 'earrings', accessoryColor: '#c9a76a', lanyard: null,
      }, DIRECTORS_ID, true),
    ];
    this.receptionist = makePerson(art, 'reception', displayNames.reception ?? 'Ресепшен', displayNames.receptionRole ?? 'Помощник', workCast ? 'f' : 'm', 9397, workCast ? {
      hairStyle: 'bun', topStyle: 'blouse', top: '#f1e7dd', topAccent: '#76546c',
      bottom: '#665470', bottomStyle: 'skirt', accessory: 'earrings', lanyard: '#735585',
    } : {
      skin: '#ffddc2', hair: '#8a5a33', eyes: '#4b7f5a', hairStyle: 'spiky', facialHair: 'none',
      topStyle: 'hoodie', top: '#e7a748', topAccent: '#369594',
      bottom: '#4b6b8a', bottomStyle: 'pants', shoes: '#3b3b3b', accessory: 'none', lanyard: null,
    }, RECEPTION_ID, true);
    // Прежний состав личного офиса: директор крупнее всех, помощник — ребёнок.
    this.directors[0].visualScale = ORCHESTRATOR_SCALE;
    if (workCast) this.directors[1].visualScale = ORCHESTRATOR_SCALE;
    this.receptionist.visualScale = workCast ? 1 : ASSISTANT_SCALE;
    for (const ch of [...this.directors, this.receptionist]) this.cast.set(ch.id, ch);
    for (const ch of this.directors) ch.inside = true;
    const desk = this.spots('reception')[0];
    this.receptionist.placeAtTile(desk.tx, desk.ty);
    this.receptionist.dir = 'down';
    this.receptionist.setPose('read', 'papers');
    this.timeline = this.day();
  }

  advance(now: number): void {
    this.now = now;
    this.advancePair(now);
    if (this.nextAt === null) this.nextAt = now + 2200;
    if (now < this.nextAt) return;
    for (const ch of this.cast.values()) if (ch.step || ch.queue.length) return;
    const stage = this.nextStage(now);
    this.nextAt = now + (stage.done ? 1000 : stage.value);
  }

  /** Следующая сцена: начатый визит к карточке хаба, иначе — обычный сценарий дня. */
  private nextStage(now: number): IteratorResult<number, void> {
    if (!this.hubStage) this.hubStage = this.startHubScene(now) ?? null;
    const scene = this.hubStage ?? this.timeline;
    const stage = scene.next();
    if (stage.done) this.hubStage = null;
    return stage;
  }

  private advancePair(now: number): void {
    if (this.pairAt === null) this.pairAt = now + 32_000;
    if (now < this.pairAt) return;
    if (this.pair) {
      const stage = this.pair.next();
      if (!stage.done) {
        this.pairAt = now + stage.value;
        return;
      }
      this.pair = null;
      this.pairAt = now + 44_000 + this.rng() * 23_000;
      return;
    }
    const topics = workCast ? WORK_DESK_DISCUSSIONS : DESK_DISCUSSIONS;
    const topic = topics[this.nextPair % topics.length];
    const rooms = [...this.sim.rooms.values()].filter((room) => room.present && !room.ghost && room.phase === 'ready' && room.lightOn);
    const start = Math.floor(this.rng() * rooms.length);
    for (let i = 0; i < rooms.length; i++) {
      const room = rooms[(start + i) % rooms.length];
      const seats = room.layout.spots.filter((seat) => seat.kind === 'stool' || seat.kind === 'nook');
      const scene = this.discussion({ kind: 'pair', title: topic.title, roomId: room.id }, topic, seats);
      const stage = scene.next();
      if (stage.done) continue;
      this.nextPair++;
      this.pair = scene;
      this.pairAt = now + stage.value;
      return;
    }
    this.pairAt = now + 10_000;
  }

  private spots(group: string): SpotDef[] {
    return this.sim.spots.ofKind('executive').filter((spot) => spot.group === group);
  }

  /** Задачи AI-Hub, которые сейчас в офисе: по ним семья решает, куда идти. */
  private hubTasks(): HubTaskSignal[] {
    const signals: HubTaskSignal[] = [];
    for (const ch of this.sim.chars.values()) {
      if (!isHubTaskCharacter(ch.id) || ch.gone || ch.leaving || ch.missingSince !== null) continue;
      const stage = ch.info.title ?? ch.info.waitingFor;
      signals.push({
        id: ch.id.slice('ai-hub-task-'.length),
        status: ch.info.status,
        statusSince: ch.info.statusSince,
        ...(stage === undefined ? {} : { stage }),
      });
    }
    return signals;
  }

  /**
   * Реакция на состояние хаба вместо очередной сцены дня: кто ждёт решения — директор идёт
   * разбираться. undefined — событий нет или пауза не прошла, тогда работает обычный день.
   */
  private startHubScene(now: number): Scene | undefined {
    if (!this.dayReady || this.episode) return undefined;
    const reaction = pickHubReaction(this.hubTasks(), now, this.hubBook);
    if (!reaction) return undefined;
    const index = directorFor(reaction.kind);
    const lead = this.directors[index];
    const stop = this.sim.hubTaskStop(reaction.taskId, lead);
    if (!stop) return undefined;
    this.hubBook.remember(reaction, now);
    return this.hubVisit(reaction, index, stop);
  }

  /** Короткий разговор у стола карточки: директор спрашивает, персонаж задачи отвечает сроком. */
  private *hubVisit(reaction: HubReaction, index: Director,
    stop: { ch: Character; point: Point; dir: Dir }): Scene {
    const lead = this.directors[index];
    const lines = hubSceneLines(reaction);
    this.go(lead, stop.point, stop.dir, 'papers');
    yield 0;
    this.speak(lead, lines.lead, 'talk', 'papers', undefined, 'hub');
    yield 950;
    this.say(stop.ch, lines.answer, 'hub');
    stop.ch.chatEmoji = emojiFor(reaction.kind);
    stop.ch.chatUntil = this.now + 3200;
    yield 2300;
    this.speak(lead, lines.reply, 'talk', 'papers');
    yield 1800;
    this.home(index);
    yield 1600;
  }

  private speak(ch: Character, text: string, pose: Pose = 'talk', held: HeldItem = 'none', dir?: Dir, source: 'scene' | 'hub' = 'scene'): void {
    ch.queue.push({ t: 'do', fn: () => this.say(ch, text, source) }, { t: 'act', pose, held, dir, ms: 3400 });
  }

  private say(ch: Character, text: string, source: 'scene' | 'hub' = 'scene'): void {
    ch.sayText = text;
    ch.sayAt = this.now;
    ch.decorativeSpeechAt = source === 'scene' ? this.now : -1;
    ch.sayUntil = this.now + 3500;
  }

  private go(ch: Character, point: Point, dir?: Dir, held?: HeldItem): void {
    if (ch.atSpot) ch.queue.push({ t: 'exit' });
    ch.queue.push({ t: 'go', tx: point.x, ty: point.y, dir, held });
  }

  private seat(ch: Character, spot: SpotDef): void {
    this.go(ch, { x: spot.tx, y: spot.ty }, spot.dir);
    ch.queue.push({ t: 'enter', spot: spot.id });
  }

  private home(index: Director): void {
    const ch = this.directors[index];
    this.seat(ch, this.spots('director:' + index)[0]);
    ch.queue.push({ t: 'do', fn: () => ch.setPose(index === 0 ? 'type' : 'read', index === 0 ? 'none' : 'papers') });
  }

  private reception(): void {
    const spot = this.spots('reception')[0];
    this.go(this.receptionist, { x: spot.tx, y: spot.ty }, 'down', 'papers');
    this.receptionist.queue.push({ t: 'do', fn: () => this.receptionist.setPose('read', 'papers') });
  }

  private drive(bay: number, state: VehicleState): void {
    Object.assign(this.vehicles[bay], { state, since: this.now });
  }

  private walkFromCar(ch: Character, bay: number, offset = 0): void {
    ch.placeAtTile(-4 + offset, PARKING.bays[bay].y);
    ch.inside = false;
    ch.dir = 'right';
    ch.setPose('stand');
    ch.queue.push({ t: 'act', pose: 'stand', ms: CAR_DOOR_MS });
    this.go(ch, WEST_ENTRANCE, 'right');
  }

  private *arrive(group: readonly Director[]): Scene {
    for (const index of group) this.drive(index, 'in');
    yield DRIVE_MS;
    for (const index of group) {
      this.drive(index, 'parked');
      this.walkFromCar(this.directors[index], index);
    }
    yield 0;
    for (const index of group) this.home(index);
    this.speak(this.receptionist, group.length === 2 ? 'Оба на месте. Ставлю чайник.' : 'Привет! За окнами уже светлеет.', 'talk', 'papers', 'down');
    yield 450;
  }

  private *leaveOffice(group: readonly Director[]): Scene {
    for (const index of group) this.go(this.directors[index], OFFICE_DOOR, 'up');
    yield 0;
  }

  private *depart(group: readonly Director[]): Scene {
    const lead = this.directors[group[0]];
    const line = group.length === 2 ? 'Прогуляемся? Здесь ещё горит свет.'
      : 'Выйду ненадолго, подышу.';
    this.speak(lead, line);
    yield 0;
    yield* this.leaveOffice(group);
    for (const index of group) {
      this.go(this.directors[index], WEST_ENTRANCE, 'left');
    }
    yield 0;
    for (const index of group) {
      this.go(this.directors[index], { x: -4, y: PARKING.bays[index].y }, 'left');
      this.directors[index].queue.push({ t: 'act', pose: 'stand', ms: CAR_DOOR_MS });
    }
    yield 0;
    for (const index of group) {
      this.directors[index].inside = true;
      this.drive(index, 'out');
    }
    yield DRIVE_MS;
    for (const index of group) this.drive(index, 'away');
  }

  private *staffMeeting(): Scene {
    const agendas = workCast ? WORK_MEETING_AGENDAS : MEETING_AGENDAS;
    const agenda = agendas[this.nextAgenda % agendas.length];
    const room = this.sim.spots.group('meeting');
    const discussion = this.discussion({ kind: 'meeting', title: agenda.title, roomId: DIRECTORS_ID }, agenda, room, agenda.screen);
    const first = discussion.next();
    if (first.done) return;
    this.nextAgenda++;
    yield first.value;
    yield* discussion;
  }

  private *discussion(scene: OfficeScene, topic: Discussion, chairs: readonly SpotDef[], screen?: Agenda['screen']): Scene {
    let finished = false;
    let writer: Character | undefined;
    const group = this.sim.planStaffDiscussion(scene, chairs, () => finished, (ch) => ch === writer, this.rng);
    if (group.length < 2) return;

    this.say(group[0].ch, topic.lines[0]);
    const active = () => group.filter(({ ch }) => ch.officeScene === scene && ch.mode === 'idle' && !ch.replan && ch.missingSince === null);
    const ready = ({ ch, seat }: typeof group[number]) => ch.atSpot === seat.id && ch.step?.t === 'until';
    const deadline = this.now + (screen ? 43_000 : 16_000);
    let remaining = active();
    while (this.now < deadline && remaining.length >= 2 && !remaining.every(ready)) {
      yield 250;
      remaining = active();
    }
    for (const participant of remaining) {
      if (!ready(participant)) this.sim.interrupt(participant.ch);
    }

    for (let i = 1; i < topic.lines.length; i++) {
      const participants = active().filter(ready);
      if (participants.length < 2) break;
      if (screen) this.report = screen;
      const { ch } = participants[(i - 1) % participants.length];
      const hold = ch.step;
      if (hold?.t === 'until') hold.pose = 'talk';
      this.say(ch, topic.lines[i]);
      const lineEnds = this.now + 3600;
      while (this.now < lineEnds && active().length >= 2) yield 200;
      if (hold?.t === 'until') hold.pose = 'sit';
      if (i === topic.lines.length - 1 && active().length >= 2) writer = ch;
    }
    finished = true;
    if (screen) this.report = null;
    yield 1200;
  }

  private *playEpisode(): Scene {
    const cast = { lead: this.directors[0], director: this.directors[1], reception: this.receptionist };
    const episode = workCast ? pickWorkOfficeEpisode(this.nextEpisode) : pickOfficeEpisode(this.nextEpisode);
    if (episode.beats.some(([who]) => cast[who].inside)) return;
    this.nextEpisode++;
    this.episode = { title: episode.title, roomId: episode.location === 'reception' ? RECEPTION_ID : DIRECTORS_ID };
    const actors = [...new Set(episode.beats.map(([who]) => who))];
    if (episode.location === 'reception') {
      const visitor = actors.find((who) => who !== 'reception');
      if (visitor) this.go(cast[visitor], workCast ? WORK_RECEPTION_GUEST : RECEPTION_GUEST[0], 'up');
    } else {
      const spots = this.spots('briefing');
      for (const [i, who] of actors.entries()) {
        const spot = spots[i];
        if (spot) this.go(cast[who], { x: spot.tx, y: spot.ty }, 'up', 'tablet');
      }
    }
    yield 0;
    for (const [who, line, pose, item, screen] of episode.beats) {
      const actor = cast[who];
      if (screen) this.report = screen;
      this.speak(actor, line, pose, item);
      yield 0;
      actor.setPose('stand');
    }
    yield 600;
    this.report = null;
    this.episode = null;
    for (const who of actors) {
      if (who === 'reception') this.reception();
      else this.home(who === 'lead' ? 0 : 1);
    }
    yield 0;
  }

  private *day(): Scene {
    yield* this.arrive(BOTH);
    this.dayReady = true;
    yield 1200;
    for (let cycle = 0; ; cycle++) {
      yield* this.playEpisode();
      yield 12_000 + (cycle % 3) * 3500;
      if (cycle % 3 === 1) {
        yield* this.staffMeeting();
        yield 5000;
      }
      if (cycle % 5 === 4) {
        yield* this.depart(BOTH);
        yield 7700;
        yield* this.arrive(BOTH);
        yield 3500;
      }
    }
  }

}

export function movingCarX(vehicle: ExecutiveVehicle, now: number): number {
  const bayX = PARKING.bays[vehicle.bay].x * TILE;
  const roadX = PARKING.roadX * TILE;
  const k = Math.max(0, Math.min(1, (now - vehicle.since) / DRIVE_MS));
  const eased = k * k * (3 - 2 * k);
  return vehicle.state === 'in' ? roadX + (bayX - roadX) * eased
    : vehicle.state === 'out' ? bayX + (roadX - bayX) * eased : bayX;
}
