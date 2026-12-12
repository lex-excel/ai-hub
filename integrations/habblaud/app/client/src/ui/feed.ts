// Feed de atividade (painel inferior recolhível): últimos eventos do escritório, do mais antigo ao mais recente.
import { retainFeed } from '../../../shared/activity-feed';
import { partsKey } from '../../../shared/appearance';
import type { AgentInfo, FeedItem } from '../../../shared/types';
import { createAvatar, createAvatarPlaceholder, updateAvatar } from './avatar';
import type { UiComponent, UiContext } from './context';
import { h, KeyedList, setAttr, setHidden, setStyleVar, setText, setTitle } from './dom';
import { describeFeedActivity } from './feed-activity';
import { formatClock, formatDateTime, relativeTime } from './format';
import { ICONS } from './icons';
import { shellDoneKind } from './model';
import { officeIsEmpty } from './overlays';
import { createAccountChip, updateAccountChip } from './widgets';
import { tr } from '../../../shared/i18n';

const VISIBLE = 50;
/** A partir daqui o horário absoluto ("14:05") lê melhor que "há 7 h". */
const RELATIVE_LIMIT = 6 * 60 * 60 * 1_000;
/** Idade máxima de um evento para ganhar a animação de entrada (evita animar em bloco ao reabrir o painel). */
const FRESH_MS = 60_000;
const DEFAULT_ACC = '#8b98b3';

type AgentMeta = Pick<AgentInfo, 'seed' | 'look' | 'kind' | 'account' | 'parts'>;

export class FeedPanel implements UiComponent {
  readonly el: HTMLElement;
  private list: HTMLElement;
  private rows: KeyedList<FeedItem>;
  private items: FeedItem[] = [];
  private pending: FeedItem[] = [];
  private pendingCounts = new Map<string | undefined, number>();
  private hovering = false;
  private scrolledUp = false;
  private newPill: HTMLButtonElement;
  private statusNote: HTMLElement;
  private ticker: HTMLElement;
  private toggleBtn: HTMLButtonElement;
  private empty: HTMLElement;
  private filterNote: HTMLElement;
  /** Aparência/conta dos agentes com eventos guardados (o feed sobrevive à saída do agente). */
  private meta = new Map<string, AgentMeta>();
  /** Evento mais recente de cada agente: só a ponta da fila ganha o pulso de "esperando". */
  private latestAt = new Map<string, number>();

  constructor(private ctx: UiContext) {
    this.list = h('ol', { class: 'ui-feed__list', role: 'log', attrs: { 'aria-label': tr('Eventos recentes'), 'aria-live': 'off' } });
    this.rows = new KeyedList<FeedItem>(this.list, {
      key: (f) => f.id,
      create: (f) => this.createRow(f),
      update: (li, f) => this.updateRow(li, f),
    });
    this.empty = h('p', { class: 'ui-feed__empty', text: tr('Os eventos dos agentes aparecem aqui assim que acontecem.') });
    this.newPill = h('button', { class: 'ui-feed__new', type: 'button', hidden: true, on: { click: () => this.resume() } });
    this.statusNote = h('span', { class: 'ui-feed__count', hidden: true });
    this.ticker = h('span', { class: 'ui-feed__ticker', attrs: { 'aria-hidden': 'true' } });
    this.filterNote = h('span', { class: 'ui-feed__filter', hidden: true });
    this.toggleBtn = h('button', { class: 'ui-icon-btn ui-icon-btn--sm', type: 'button', on: { click: () => ctx.togglePanel('feed') } });
    const scroller = h('div', { class: 'ui-feed__scroll' }, this.list, this.empty);
    scroller.addEventListener('scroll', () => {
      this.scrolledUp = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight > 24;
      if (!this.scrolledUp && !this.hovering) this.flushSoon();
    });
    this.el = h(
      'section',
      { class: 'ui-panel ui-feed', attrs: { 'aria-label': tr('Feed de atividade'), id: 'ui-feed' } },
      h(
        'div',
        { class: 'ui-feed__head' },
        h('button', { class: 'ui-feed__title', type: 'button', on: { click: () => ctx.togglePanel('feed') } }, h('h2', { text: tr('Atividade') }), this.filterNote, this.statusNote, this.ticker),
        this.newPill,
        this.toggleBtn,
      ),
      scroller,
    );
    // Pausa a rolagem enquanto o mouse está sobre a lista.
    scroller.addEventListener('mouseenter', () => (this.hovering = true));
    scroller.addEventListener('mouseleave', () => {
      this.hovering = false;
      this.flushSoon();
    });

    ctx.store.on('feed', (fresh) => {
      this.appendPending(fresh);
      ctx.invalidate();
    });
    this.appendPending(ctx.store.feed);
    // Partidas e apostas resolvidas no escritório (vida social) entram no feed como eventos locais.
    ctx.world.onSocialEvent?.((e) => {
      const a = ctx.agent(e.agentId);
      if (!a) return;
      this.appendPending([{
        id: e.id,
        agentId: a.id,
        roomId: a.roomId,
        agentName: a.name,
        roomName: e.place,
        account: a.account,
        activity: { id: e.id, kind: 'other', icon: e.icon, text: e.text, at: e.at },
      }]);
      ctx.invalidate();
    });
  }

  render(): void {
    for (const a of this.ctx.store.snapshot?.agents ?? []) {
      const m = this.meta.get(a.id);
      if (!m || m.seed !== a.seed || m.account !== a.account || partsKey(m.parts) !== partsKey(a.parts)) {
        this.meta.set(a.id, { seed: a.seed, look: a.look, kind: a.kind, account: a.account, parts: a.parts });
      }
    }
    const open = this.ctx.isPanelOpen('feed');
    const paused = this.hovering || this.scrolledUp;
    this.items = retainFeed(this.items, VISIBLE);
    if (this.pending.length && (!paused || !open)) this.flush();
    this.pruneMeta();

    // Filtro por conta da barra lateral: também vale para o feed.
    const hidden = this.ctx.prefs.hiddenAccounts;
    const filtering = hidden.length > 0;
    const visible = this.visibleItems();
    const pending = filtering ? this.pending.filter((f) => this.visible(f)) : this.pending;
    let newCount = 0;
    for (const [account, count] of this.pendingCounts) if (!account || !hidden.includes(account)) newCount += count;
    setHidden(this.newPill, !(paused && newCount > 0 && open));
    if (newCount) setText(this.newPill, newCount === 1 ? tr('1 nova') : tr('{0} novas', [Math.min(newCount, 99)]));
    // Escritório vazio: o cartão central já explica; o feed só mostra o que houver de antes.
    const officeEmpty = officeIsEmpty(this.ctx);
    setHidden(this.empty, visible.length > 0 || officeEmpty);
    setHidden(this.filterNote, !filtering || visible.length === this.items.length);
    if (filtering) {
      const names = hidden.map((id) => this.ctx.account(id)?.name ?? id);
      setText(this.filterNote, tr('filtrado'));
      setTitle(this.filterNote, tr('Sem {0} (filtro da barra lateral)', [names.join(', ')]));
    }

    const latest = pending[pending.length - 1] ?? visible[visible.length - 1];
    setText(this.ticker, latest ? `${latest.agentName}: ${latest.activity.icon} ${describeFeedActivity(latest)}` : '');
    // Quem está no escritório agora: trabalho em curso e quem espera resposta (respeita o filtro de contas).
    let working = 0;
    let waiting = 0;
    for (const a of this.ctx.store.snapshot?.agents ?? []) {
      if (!this.accountVisible(a.account)) continue;
      if (a.status === 'working' || a.status === 'shell') working++;
      else if (a.status === 'waiting') waiting++;
    }
    setHidden(this.statusNote, working + waiting === 0);
    if (working + waiting > 0) setText(this.statusNote, tr('Em andamento: {0} · Esperando: {1}', [working, waiting]));
    this.toggleBtn.innerHTML = open ? ICONS.chevronDown : ICONS.chevronUp;
    const label = open ? tr('Recolher feed ( ] )') : tr('Abrir feed ( ] )');
    setAttr(this.toggleBtn, 'aria-label', label);
    setTitle(this.toggleBtn, label);
    setAttr(this.toggleBtn, 'aria-expanded', String(open));

    // Contas podem ter mudado de cor/nome (ou o filtro mudou): atualiza as linhas visíveis.
    this.latestAt.clear();
    for (const f of this.items) {
      const prev = this.latestAt.get(f.agentId);
      if (prev === undefined || f.activity.at > prev) this.latestAt.set(f.agentId, f.activity.at);
    }
    if (open) this.syncRows(visible);
  }

  private syncRows(visible: FeedItem[]): void {
    this.rows.sync(visible.slice().sort((a, b) => a.activity.at - b.activity.at));
  }

  /** Conta do evento: a do próprio item (servidor novo) ou a do agente, se já apareceu. */
  private accountOf(f: FeedItem): string | undefined {
    return f.account ?? this.meta.get(f.agentId)?.account ?? this.ctx.agent(f.agentId)?.account;
  }

  private visible(f: FeedItem): boolean {
    return this.accountVisible(this.accountOf(f));
  }

  /** O filtro da barra lateral esconde a conta; eventos sem conta conhecida continuam visíveis. */
  private accountVisible(account: string | undefined): boolean {
    return !account || !this.ctx.prefs.hiddenAccounts.includes(account);
  }

  private visibleItems(): FeedItem[] {
    if (!this.ctx.prefs.hiddenAccounts.length) return this.items;
    return this.items.filter((item) => this.visible(item));
  }

  private appendPending(fresh: FeedItem[]): void {
    // A contagem por conta sobrevive ao descarte das pendências mais antigas.
    for (const f of fresh) {
      const account = this.accountOf(f);
      this.pendingCounts.set(account, (this.pendingCounts.get(account) ?? 0) + 1);
    }
    this.pending = retainFeed([...this.pending, ...fresh], VISIBLE);
    this.pruneMeta();
  }

  /** Esquece quem saiu do escritório e não tem mais evento guardado. */
  private pruneMeta(): void {
    const needed = new Set([...this.items, ...this.pending].map((f) => f.agentId));
    for (const a of this.ctx.store.snapshot?.agents ?? []) needed.add(a.id);
    for (const id of this.meta.keys()) if (!needed.has(id)) this.meta.delete(id);
  }

  private flush(): void {
    const known = new Set(this.items.map((f) => f.id));
    for (const f of this.pending) if (!known.has(f.id)) this.items.push(f);
    this.pending = [];
    this.pendingCounts.clear();
    this.items = retainFeed(this.items, VISIBLE);
    this.pruneMeta();
    const visible = this.visibleItems();
    this.syncRows(visible);
    const scroller = this.list.parentElement!;
    requestAnimationFrame(() => {
      scroller.scrollTop = scroller.scrollHeight;
    });
  }

  private flushSoon(): void {
    this.scrolledUp = false;
    this.ctx.invalidate();
  }

  private resume(): void {
    this.hovering = false;
    this.scrolledUp = false;
    this.flush();
    this.ctx.invalidate();
  }

  private createRow(f: FeedItem): HTMLElement {
    const m = this.meta.get(f.agentId) ?? this.metaFromStore(f.agentId);
    const avatar = m ? createAvatar(m, 'xs') : createAvatarPlaceholder('xs');
    // Ordem da linha: tempo → sala → personagem (placa) → ícone → ação.
    const who = h('span', { class: 'ui-feed__who' }, avatar, createAccountChip('sm'), h('span', { class: 'ui-feed__name' }));
    const btn = h(
      'button',
      { class: 'ui-feed__row', type: 'button' },
      h('time', { class: 'ui-feed__time' }),
      h('span', { class: 'ui-feed__room' }),
      who,
      h('span', { class: 'ui-feed__icon', attrs: { 'aria-hidden': 'true' } }),
      h('span', { class: 'ui-feed__text' }),
    );
    btn.addEventListener('click', () => {
      if (this.ctx.agent(f.agentId)) this.ctx.select({ type: 'agent', id: f.agentId }, { focus: true });
      else if (this.ctx.store.room(f.roomId)) this.ctx.select({ type: 'room', id: f.roomId }, { focus: true });
    });
    return h('li', { class: 'ui-feed__item' }, btn);
  }

  private updateRow(li: HTMLElement, f: FeedItem): void {
    const btn = li.firstElementChild as HTMLElement;
    const [time, room, who, icon, text] = btn.children as unknown as HTMLElement[];
    const [avatar, chip, name] = who.children as unknown as HTMLElement[];
    const m = this.meta.get(f.agentId);
    const now = this.ctx.now();
    // Até 6 h o leitor ganha com o tempo relativo ("só agora", "há 3 min"); depois o horário absoluto diz mais.
    setText(time, now - f.activity.at >= RELATIVE_LIMIT ? formatClock(f.activity.at, false) : relativeTime(f.activity.at, now));
    setAttr(time, 'datetime', new Date(f.activity.at).toISOString());
    if (m) updateAvatar(avatar, m, 'xs');
    setText(name, f.agentName);
    setTitle(who, f.agentName);
    const acc = this.accountOf(f);
    const accInfo = acc ? this.ctx.account(acc) : undefined;
    // A cor da conta vive na placa e na borda; o nome continua branco (contraste previsível).
    setStyleVar(btn, '--acc', accInfo?.color ?? DEFAULT_ACC);
    updateAccountChip(chip, accInfo, acc ?? '');
    setHidden(chip, !acc);
    setText(room, f.roomName);
    setText(icon, f.activity.icon);
    setAttr(icon, 'data-kind', f.activity.kind);
    const action = describeFeedActivity(f);
    setText(text, action);
    const agent = this.ctx.agent(f.agentId);
    const present = !!agent;
    const error = !!f.activity.error;
    li.classList.toggle('is-error', error);
    li.classList.toggle('is-working', present && !error && (agent.status === 'working' || agent.status === 'shell'));
    li.classList.toggle('is-waiting', present && !error && agent.status === 'waiting');
    li.classList.toggle('is-waiting-now', present && !error && agent.status === 'waiting' && this.latestAt.get(f.agentId) === f.activity.at);
    li.classList.toggle('is-social', f.id.startsWith('social:'));
    // Fim de um shell (✅ terminou / ❌ falhou ou foi interrompido): linha com destaque próprio.
    const done = shellDoneKind(f.activity);
    li.classList.toggle('is-shell-ok', done === 'ok');
    li.classList.toggle('is-shell-fail', done === 'fail');
    li.classList.toggle('is-gone', !present);
    // Evento antigo que só entrou na lista ao reabrir o painel não repete a animação de entrada.
    if (li.classList.contains('is-entering') && now - f.activity.at > FRESH_MS) li.classList.remove('is-entering');
    const details = [...new Set([f.activity.text, f.activity.detail].filter((value) => value && value !== action))];
    setTitle(btn, [`${formatDateTime(f.activity.at)} · ${f.roomName} · ${f.agentName}`, action, ...details].join('\n'));
  }

  private metaFromStore(id: string): AgentMeta | undefined {
    const a = this.ctx.agent(id);
    if (!a) return undefined;
    const m: AgentMeta = { seed: a.seed, look: a.look, kind: a.kind, account: a.account, parts: a.parts };
    this.meta.set(id, m);
    return m;
  }
}
