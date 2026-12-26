var __create = Object.create;
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __getProtoOf = Object.getPrototypeOf;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(
  // If the importer is in node compatibility mode or this is not an ESM
  // file that has been converted to a CommonJS file using a Babel-
  // compatible transform (i.e. "__esModule" has not been set), then set
  // "default" to the CommonJS "module.exports" for node compatibility.
  isNodeMode || !mod || !mod.__esModule ? __defProp(target, "default", { value: mod, enumerable: true }) : target,
  mod
));
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

// coordination.js
var coordination_exports = {};
__export(coordination_exports, {
  Coordination: () => Coordination,
  Core: () => Core,
  CoreRoleNodes: () => CoreRoleNodes,
  DotCoordinatorNode: () => DotCoordinatorNode,
  MapRoleNode: () => MapRoleNode,
  RoleStrip: () => RoleStrip,
  RoleView: () => RoleView,
  TaskRoleNodes: () => TaskRoleNodes,
  buildCoordination: () => buildCoordination,
  buildMapModel: () => buildMapModel,
  completeMotionSnapshot: () => completeMotionSnapshot,
  completeOpenSnapshot: () => completeOpenSnapshot,
  completePlanSnapshot: () => completePlanSnapshot,
  connectorDelta: () => connectorDelta,
  connectorPath: () => connectorPath,
  dotAttemptRows: () => dotAttemptRows,
  dotBeamPath: () => dotBeamPath,
  dotMembersEnded: () => dotMembersEnded,
  dotObservationState: () => dotObservationState,
  eligibleRolePlanIds: () => eligibleRolePlanIds,
  flipVector: () => flipVector,
  lastConfirmedDotTasks: () => lastConfirmedDotTasks,
  mapTaskState: () => mapTaskState,
  nestedRoleExecutions: () => nestedRoleExecutions,
  partitionPlanCards: () => partitionPlanCards,
  pollVisible: () => pollVisible,
  projectDotEpochs: () => projectDotEpochs,
  resolveDotObservation: () => resolveDotObservation,
  selectMapRoles: () => selectMapRoles,
  staleDotNotice: () => staleDotNotice,
  transitionDelta: () => transitionDelta,
  useDotPresence: () => useDotPresence
});
module.exports = __toCommonJS(coordination_exports);

// role-state.ts
function roleState(r, now = Date.now()) {
  const a = r.started ?? 0, b = r.heartbeat ?? 0;
  if (!["coordinator-report", "local-copy", "office-event", "role-v1"].includes(r.source ?? "") || !Number.isSafeInteger(a) || !Number.isSafeInteger(b) || a <= 0 || b < a || b > now || !(r.task_id === null || typeof r.task_id === "string" && /^T-[0-9]{4,8}$/.test(r.task_id)) || !(r.plan_id === null || typeof r.plan_id === "string" && /^P-[0-9]{4,8}$/.test(r.plan_id))) return "\u041D\u0435\u0442 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u044F";
  if (r.phase === "heartbeat" && a >= b) return "\u041D\u0435\u0442 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u044F";
  if (r.phase === "done") return "\u0417\u0430\u0432\u0435\u0440\u0448\u0435\u043D\u043E";
  if (r.phase === "error") return "\u041E\u0448\u0438\u0431\u043A\u0430";
  if (!["start", "heartbeat"].includes(r.phase)) return "\u041D\u0435\u0442 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u044F";
  return now - b >= 12e4 ? "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B" : "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442";
}

// coordination.js
var React = __toESM(require("react"), 1);
var h = React.createElement;
var TTL = 9e4;
var FUTURE = 5e3;
var WORKFLOW = /* @__PURE__ */ new Set(["RUNNING", "QUEUED", "WAITING_APPROVAL", "REVIEW", "BLOCKED", "PLANNING"]);
var EXECUTING = /* @__PURE__ */ new Set(["start", "heartbeat"]);
var TASK_ID = /^T-[0-9]{4,12}$/;
var PLAN_ID = /^P-[0-9]{4,12}$/;
var DIRECT_LABEL = {
  checking: "\u0418\u0434\u0451\u0442 \u043F\u0440\u043E\u0432\u0435\u0440\u043A\u0430",
  result_ready: "\u0420\u0435\u0437\u0443\u043B\u044C\u0442\u0430\u0442 \u0433\u043E\u0442\u043E\u0432",
  accepted: "\u041F\u0435\u0440\u0435\u0434\u0430\u0447\u0430 \u043F\u0440\u0438\u043D\u044F\u0442\u0430",
  running: "\u041A\u043B\u0438\u0435\u043D\u0442 \u0441\u043E\u043E\u0431\u0449\u0438\u043B \u043E \u0440\u0430\u0431\u043E\u0442\u0435",
  unknown_status: "\u0421\u0442\u0430\u0442\u0443\u0441 \u043D\u0435\u0438\u0437\u0432\u0435\u0441\u0442\u0435\u043D",
  completed: "\u0420\u0430\u0431\u043E\u0442\u0430 \u0438\u0441\u043F\u043E\u043B\u043D\u0438\u0442\u0435\u043B\u044F \u0437\u0430\u0432\u0435\u0440\u0448\u0435\u043D\u0430",
  failed: "\u041E\u0448\u0438\u0431\u043A\u0430 \u0438\u0441\u043F\u043E\u043B\u043D\u0438\u0442\u0435\u043B\u044F"
};
var EVENT_LABEL = {
  ...DIRECT_LABEL,
  start: "\u0417\u0430\u043F\u0443\u0441\u043A \u043D\u0430\u0431\u043B\u044E\u0434\u0430\u0435\u0442\u0441\u044F",
  heartbeat: "\u0421\u0432\u044F\u0437\u044C \u0441 \u043F\u0440\u043E\u0446\u0435\u0441\u0441\u043E\u043C",
  finish: "\u041A\u0432\u0438\u0442\u0430\u043D\u0446\u0438\u044F \u0441\u043E\u0445\u0440\u0430\u043D\u0435\u043D\u0430",
  error: "\u0412\u044B\u043F\u043E\u043B\u043D\u0435\u043D\u0438\u0435 \u0437\u0430\u0432\u0435\u0440\u0448\u0438\u043B\u043E\u0441\u044C \u043E\u0448\u0438\u0431\u043A\u043E\u0439",
  blocked: "\u0417\u0430\u043F\u0443\u0441\u043A \u0437\u0430\u0431\u043B\u043E\u043A\u0438\u0440\u043E\u0432\u0430\u043D",
  launch_error: "\u041E\u0448\u0438\u0431\u043A\u0430 \u0437\u0430\u043F\u0443\u0441\u043A\u0430"
};
var BRANCH_LABEL = {
  ...DIRECT_LABEL,
  active: "\u041F\u0440\u043E\u0446\u0435\u0441\u0441 \u0437\u0430\u043F\u0443\u0449\u0435\u043D",
  stale: "\u0421\u0442\u0430\u0442\u0443\u0441 \u043D\u0435\u0438\u0437\u0432\u0435\u0441\u0442\u0435\u043D",
  returned: "\u041A\u0432\u0438\u0442\u0430\u043D\u0446\u0438\u044F \u0441\u043E\u0445\u0440\u0430\u043D\u0435\u043D\u0430",
  error: "\u041E\u0448\u0438\u0431\u043A\u0430 \u0432\u044B\u043F\u043E\u043B\u043D\u0435\u043D\u0438\u044F",
  blocked: "\u0417\u0430\u043F\u0443\u0441\u043A \u0437\u0430\u0431\u043B\u043E\u043A\u0438\u0440\u043E\u0432\u0430\u043D",
  launch_error: "\u041E\u0448\u0438\u0431\u043A\u0430 \u0437\u0430\u043F\u0443\u0441\u043A\u0430",
  unobserved: "\u0418\u0441\u043F\u043E\u043B\u043D\u0438\u0442\u0435\u043B\u044C \u043D\u0435 \u043D\u0430\u0431\u043B\u044E\u0434\u0430\u0435\u0442\u0441\u044F",
  unknown: "\u0418\u0441\u0442\u043E\u0447\u043D\u0438\u043A \u0441\u043E\u0431\u044B\u0442\u0438\u0439 \u043D\u0435\u0434\u043E\u0441\u0442\u0443\u043F\u0435\u043D"
};
var items = (value) => Array.isArray(value) ? value : [];
var fresh = (stamp, now) => {
  const age = now - Date.parse(stamp);
  return age >= -FUTURE && age <= TTL;
};
var clock = (stamp) => new Date(stamp).toLocaleString("ru-RU", {
  day: "2-digit",
  month: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit"
});
function partitionPlanCards(snapshot) {
  const plans = items(snapshot?.plans?.items);
  const owner = plans.filter((p) => p.waiting?.on === "owner");
  const active = plans.filter((p) => p.waiting?.on !== "owner");
  const total = Number(snapshot?.plans?.total) || plans.length;
  const ownerTotal = Number(snapshot?.plans?.owner_total) || owner.length;
  return { plans, owner, active, ownerTotal, activeTotal: Math.max(active.length, total - ownerTotal) };
}
function buildCoordination(snapshot, observation, now = Date.now()) {
  const tasksFresh = fresh(snapshot?.generated_at, now);
  const sourceFresh = observation?.status === "ok" && fresh(observation.generated_at, now);
  const byTask = /* @__PURE__ */ new Map();
  const relations = /* @__PURE__ */ new Map();
  for (const card of [...items(snapshot?.tasks?.items), ...items(snapshot?.open_tasks?.items)]) {
    if (TASK_ID.test(card?.id)) byTask.set(card.id, card);
  }
  for (const plan of partitionPlanCards(snapshot).plans) {
    if (!PLAN_ID.test(plan?.id)) continue;
    for (const taskId of items(plan.tasks)) {
      if (typeof taskId !== "string" || !TASK_ID.test(taskId)) continue;
      if (!relations.has(taskId)) relations.set(taskId, /* @__PURE__ */ new Map());
      relations.get(taskId).set(plan.id, plan);
    }
  }
  const observedTasks = /* @__PURE__ */ new Set();
  const runs = /* @__PURE__ */ new Map();
  for (const run of items(observation?.runs)) {
    const event = run?.latest;
    if (!event || !TASK_ID.test(event.task_id) || !/^[A-Za-z0-9_-]{1,120}$/.test(event.run_id) || !Object.hasOwn(EVENT_LABEL, event.kind)) continue;
    const task = byTask.get(event.task_id);
    const recent = fresh(event.observed_at, now);
    const direct = event.source === "direct";
    if (direct !== Object.hasOwn(DIRECT_LABEL, event.kind)) continue;
    const executing = EXECUTING.has(event.kind) || direct && !["completed", "failed"].includes(event.kind);
    if (!recent && (!executing || !WORKFLOW.has(task?.status))) continue;
    const status = direct ? executing && !(sourceFresh && recent) ? "stale" : event.kind : executing ? sourceFresh && recent ? "active" : "stale" : event.kind === "finish" && event.receipt_written === true && event.ok === true ? "returned" : event.kind === "finish" ? "unknown" : event.kind;
    runs.set(event.run_id, {
      key: "run:" + event.run_id,
      taskId: event.task_id,
      task,
      event,
      status,
      plans: [...relations.get(event.task_id)?.values() || []],
      history: items(run.events)
    });
    observedTasks.add(event.task_id);
  }
  const branches = [...runs.values()];
  for (const [taskId, task] of byTask) {
    if (WORKFLOW.has(task.status) && !observedTasks.has(taskId)) {
      branches.push({
        key: "task:" + taskId,
        taskId,
        task,
        plans: [...relations.get(taskId)?.values() || []],
        status: sourceFresh ? "unobserved" : "unknown",
        history: []
      });
    }
  }
  const priority = { checking: 0, result_ready: 1, accepted: 0, running: 0, completed: 1, failed: 2, unknown_status: 3, active: 0, returned: 1, error: 2, launch_error: 2, blocked: 2, stale: 3, unobserved: 4, unknown: 4 };
  branches.sort((a, b) => priority[a.status] - priority[b.status] || Number(b.task?.status === "RUNNING" && b.plans.length > 0) - Number(a.task?.status === "RUNNING" && a.plans.length > 0) || (Date.parse(b.event?.observed_at) || 0) - (Date.parse(a.event?.observed_at) || 0) || a.key.localeCompare(b.key));
  return {
    branches,
    visible: branches.slice(0, 2),
    extra: branches.slice(2),
    sourceFresh,
    tasksFresh,
    idle: sourceFresh && tasksFresh && !observation.truncated && branches.length === 0
  };
}
var points = Array.from({ length: 100 }, (_, i) => {
  const angle = i * 2.399963;
  const radius = Math.sqrt((i + 0.5) / 100);
  return [150 + Math.cos(angle) * radius * 97, 134 + Math.sin(angle) * radius * 81];
});
var edges = points.flatMap(([x, y], i) => points.slice(i + 1).flatMap(([a, b], j) => Math.hypot(x - a, y - b) < (i < 22 && j + i < 33 ? 44 : 20) ? ["M" + x.toFixed(1) + " " + y.toFixed(1) + "L" + a.toFixed(1) + " " + b.toFixed(1)] : []));
var Core = React.memo(function Core2({ large, roleNodesJson = "[]", dotJson = "null", dotState = "unknown", dotEpoch = null, dotProofJson = "null", dotUnconfirmedAt = null, dotUnconfirmedTasks = 0, openCard, energized = false }) {
  const dot = JSON.parse(dotJson);
  const dotSlot = React.useRef(null);
  const unconfirmed = !dot && Number.isFinite(dotUnconfirmedAt);
  const dotIndependent = !!dot && dot.links?.length > 0 && dot.links.every((x) => !x.taskId && !x.planId);
  useDotPresence(dotSlot, !!dot, dotState, dotEpoch, dot?.members || null, JSON.parse(dotProofJson), dotIndependent);
  return h(
    "div",
    { className: "ahpc-core" + (large ? " ahpc-core-large" : "") + (dot ? " ahpc-core-dot" : "") + (energized || dot && !dotIndependent ? " ahpc-core-energized" : "") },
    h("div", { className: "coreDotSlot", ref: dotSlot, key: "dot-slot", "data-live": dot ? "yes" : "no", "data-unconfirmed": unconfirmed ? "yes" : void 0, "data-dot-epoch": dot ? dotEpoch : void 0 }, dot && h(DotCoordinatorNode, { ...dot, openCard, key: "dot" }), unconfirmed && h("div", { className: "dotUnconfirmed", "data-last-dot-tasks": dotUnconfirmedTasks || void 0, title: (dotUnconfirmedTasks ? "\u041A\u0430\u0440\u0442\u043E\u0447\u043A\u0430 \u0432 \u0440\u0430\u0431\u043E\u0442\u0435, \u043F\u043E\u0441\u043B\u0435\u0434\u043D\u0435\u0435 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u0435: " : "\u041F\u043E\u0441\u043B\u0435\u0434\u043D\u0435\u0435 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u0435: ") + clock(dotUnconfirmedAt) }, h("span", { className: "dotUnconfirmedArt", "aria-hidden": true }, h(DotNeuralArt)), h("strong", null, "Dot"), h("span", null, dotUnconfirmedTasks ? "\u041F\u043E\u0441\u043B\u0435\u0434\u043D\u0438\u0439 \u0438\u0441\u043F\u043E\u043B\u043D\u0438\u0442\u0435\u043B\u044C \xB7 \u0432 \u0440\u0430\u0431\u043E\u0442\u0435" : "\u041F\u043E\u0441\u043B\u0435\u0434\u043D\u0438\u0439 \u0441\u0438\u0433\u043D\u0430\u043B"), h("span", null, clock(dotUnconfirmedAt)))),
    h(
      "svg",
      { key: "plasma", viewBox: "0 0 300 268", "aria-hidden": "true", focusable: "false" },
      h("ellipse", { className: "ahpc-orbit", cx: 150, cy: 134, rx: 144, ry: 103, transform: "rotate(-15 150 134)" }),
      h("ellipse", { className: "ahpc-orbit", cx: 150, cy: 134, rx: 139, ry: 111, transform: "rotate(25 150 134)" }),
      h("ellipse", { className: "ahpc-orbit", cx: 150, cy: 134, rx: 121, ry: 101 }),
      h("path", { className: "ahpc-mesh", d: edges.join(" ") }),
      points.map(([cx, cy], i) => h("circle", {
        key: i,
        cx,
        cy,
        r: i % 7 === 0 ? 2.7 : i % 3 === 0 ? 1.5 : 0.9,
        fill: i % 3 === 0 ? "#c8b3ff" : "#9deaff",
        opacity: i % 7 === 0 ? 1 : 0.75,
        className: i % 7 === 0 ? "ahpc-bright" : void 0
      }))
    ),
    h("strong", { className: "ahpc-core-label aihub-brand", key: "label", "aria-label": "AI-Hub \u2014 \u041A\u043E\u043E\u0440\u0434\u0438\u043D\u0430\u0442\u043E\u0440" }, "AI-Hub"),
    h(CoreRoleNodes, { rows: JSON.parse(roleNodesJson), key: "roles" })
  );
});
var LIVE_AGENT_STATES = /* @__PURE__ */ new Set(["active", "running", "checking"]);
var ownerTask = (t) => ["REVIEW", "WAITING_APPROVAL"].includes(t?.status);
var eventWait = (t) => t?.wait?.kind === "event" && typeof t.wait.reason === "string" && t.wait.reason.trim();
var agentLabel = (event) => {
  const worker = String(event?.worker || "");
  if (event?.confirmed_model) return event.confirmed_model;
  if (worker.toLowerCase() === "codex") return "Codex";
  return worker || "\u0418\u0441\u043F\u043E\u043B\u043D\u0438\u0442\u0435\u043B\u044C";
};
var agentTone = (event) => String(event?.confirmed_model || event?.worker).toLowerCase().includes("deepseek") ? "#6de3bd" : String(event?.worker).toLowerCase() === "codex" ? "#bdadff" : "#7ce5ff";
function mapTaskState(b, graph, confirmedRole = false) {
  if (!graph.tasksFresh) return "snapshot";
  if (eventWait(b.task)) return "wait";
  if (b.task.status === "QUEUED") return "queued";
  if (b.task.status === "PLANNING") return "planning";
  if (b.task.status === "BLOCKED") return "blocked";
  if (b.task.status === "RUNNING" && confirmedRole === true) return "active";
  if (!graph.sourceFresh) return "unknown";
  return b.agentRuns[0]?.status || b.runs[0]?.status || "unobserved";
}
function buildMapModel(snapshot, graph) {
  const part = partitionPlanCards(snapshot), activePlans = part.active, ownerPlans = part.owner;
  const activeIds = new Set(activePlans.map((p) => p.id));
  const rows = /* @__PURE__ */ new Map();
  for (const b of graph.branches) {
    if (!b.task || !WORKFLOW.has(b.task.status)) continue;
    if (!rows.has(b.taskId)) rows.set(b.taskId, { ...b, runs: [], agentRuns: [], activePlanIds: [] });
    if (b.event) rows.get(b.taskId).runs.push(b);
  }
  const owner = [], working = [];
  for (const b of rows.values()) {
    if (ownerTask(b.task)) {
      owner.push(b);
      continue;
    }
    b.activePlanIds = b.plans.filter((p) => activeIds.has(p.id)).map((p) => p.id).sort();
    b.agentRuns = graph.tasksFresh && graph.sourceFresh && b.task.status === "RUNNING" && !eventWait(b.task) ? b.runs.filter((r) => LIVE_AGENT_STATES.has(r.status)) : [];
    b.faded = b.task.status === "RUNNING" && !eventWait(b.task) ? b.runs.filter(
      (r) => (r.status === "stale" || r.status === "unknown_status" || !graph.tasksFresh) && ["running", "checking", "start", "heartbeat", "unknown_status"].includes(r.event.kind) && Number.isFinite(Date.parse(r.event.observed_at))
    ).map((r) => ({ ...r, status: "stale" })) : [];
    working.push(b);
  }
  const groups = new Map(activePlans.map((p) => [p.id, { id: p.id, plan: p, children: [] }]));
  const planInfo = /* @__PURE__ */ new Map(), relatedByPlan = /* @__PURE__ */ new Map();
  for (const b of working) {
    for (const pid of b.activePlanIds) {
      if (!relatedByPlan.has(pid)) relatedByPlan.set(pid, []);
      relatedByPlan.get(pid).push(b);
    }
    const id = b.activePlanIds[0] || b.taskId;
    if (!groups.has(id)) groups.set(id, { id, children: [] });
    groups.get(id).children.push(b);
  }
  for (const p of activePlans) {
    const related = relatedByPlan.get(p.id) || [];
    const live = related.some((b) => b.agentRuns.length);
    const explicit = p.status === "ACTIVE" && p.wait?.kind === "event" && Boolean(p.wait.reason);
    const state = !graph.tasksFresh ? "snapshot" : explicit ? "event-wait" : live ? "active" : "wait";
    const waiting = related.length && related.every((b) => eventWait(b.task) || b.task.status !== "RUNNING");
    const eventText = explicit ? ["\u0412 \u043E\u0436\u0438\u0434\u0430\u043D\u0438\u0438", p.wait.reason, p.wait.until && "\u0434\u043E " + p.wait.until, live && "\u0420\u0430\u0431\u043E\u0442\u0430 \u043F\u043E \u0441\u0432\u044F\u0437\u0430\u043D\u043D\u043E\u0439 \u0437\u0430\u0434\u0430\u0447\u0435 \u043D\u0430\u0431\u043B\u044E\u0434\u0430\u0435\u0442\u0441\u044F"].filter(Boolean).join(" \xB7 ") : "";
    const label = state === "snapshot" ? "\u0421\u043D\u0438\u043C\u043E\u043A \u0443\u0441\u0442\u0430\u0440\u0435\u043B" : explicit ? eventText : live ? "\u0420\u0430\u0431\u043E\u0442\u0430 \u043D\u0430\u0431\u043B\u044E\u0434\u0430\u0435\u0442\u0441\u044F" : related.length ? (waiting ? "\u041E\u0436\u0438\u0434\u0430\u0435\u0442 \u0440\u0430\u0431\u043E\u0442\u044B \u0438\u043B\u0438 \u0441\u043E\u0431\u044B\u0442\u0438\u044F" : "\u0420\u0430\u0431\u043E\u0442\u0430 \u043F\u043E\u043A\u0430 \u043D\u0435 \u043D\u0430\u0431\u043B\u044E\u0434\u0430\u0435\u0442\u0441\u044F") + " \xB7 \u0417\u0430\u0434\u0430\u0447\u0438 " + related.length : "\u041E\u0436\u0438\u0434\u0430\u0435\u0442 \u0441\u043B\u0435\u0434\u0443\u044E\u0449\u0435\u0433\u043E \u0448\u0430\u0433\u0430";
    planInfo.set(p.id, { state, label });
  }
  return {
    working,
    owner,
    activePlans,
    ownerPlans,
    planInfo,
    groups: [...groups.values()].sort((a, b) => b.children.length - a.children.length || a.id.localeCompare(b.id)),
    pending: working.filter((b) => eventWait(b.task)).length,
    queued: working.filter((b) => b.task.status === "QUEUED").length,
    planning: working.filter((b) => b.task.status === "PLANNING").length,
    blocked: working.filter((b) => b.task.status === "BLOCKED").length,
    agents: working.reduce((n, b) => n + b.agentRuns.length, 0),
    sourceFresh: graph.sourceFresh,
    tasksFresh: graph.tasksFresh
  };
}
function transitionDelta(previous, current, knownStates, enabled = true) {
  const arrivals = [], handoffs = [], departures = [];
  if (!enabled || !previous) return { arrivals, handoffs, departures };
  for (const [id, row] of current) {
    const old = previous.get(id);
    if (!old) arrivals.push(id);
    else if (old.zone !== row.zone || old.state !== row.state) handoffs.push(id);
  }
  for (const [id] of previous) {
    if (!current.has(id) && ["COMPLETED", "FAILED", "CANCELLED", "DEFERRED", "DONE", "REJECTED", "PAUSED"].includes(knownStates.get(id)))
      departures.push(id);
  }
  return { arrivals, handoffs, departures };
}
function completeOpenSnapshot(snapshot) {
  const open = snapshot?.open_tasks;
  return Array.isArray(open?.items) && typeof open.total === "number" && Number.isFinite(open.total) && open.total >= 0 && open.total <= open.items.length;
}
function completePlanSnapshot(snapshot) {
  const plans = snapshot?.plans, rows = plans?.items;
  if (!Array.isArray(rows) || !Number.isInteger(plans.total) || plans.total < 0 || plans.total !== rows.length || !Number.isInteger(plans.owner_total) || plans.owner_total < 0 || plans.owner_total > plans.total) return false;
  const ids = new Set(rows.map((p) => p?.id));
  return ids.size === rows.length && [...ids].every((id) => typeof id === "string" && PLAN_ID.test(id)) && rows.filter((p) => p.waiting?.on === "owner").length === plans.owner_total;
}
function completeMotionSnapshot(snapshot) {
  return completeOpenSnapshot(snapshot) && completePlanSnapshot(snapshot);
}
function connectorPath(a, b, side, narrow = false, lane = 0) {
  const [x, y] = a, [u, v] = b;
  if (narrow) {
    const r = Math.min(12, Math.abs(x - lane) * 0.45, Math.abs(u - lane) * 0.45, Math.abs(v - y) * 0.25);
    const dx = Math.sign(lane - x) || 1, dy = Math.sign(v - y) || 1, dend = Math.sign(u - lane) || 1;
    return "M" + x + " " + y + " H" + (lane - dx * r) + " Q" + lane + " " + y + " " + lane + " " + (y + dy * r) + " V" + (v - dy * r) + " Q" + lane + " " + v + " " + (lane + dend * r) + " " + v + " H" + u;
  }
  const bend = Math.max(12, Math.abs(u - x) * 0.5);
  return "M" + x + " " + y + " C" + (x + side * bend) + " " + y + " " + (u - side * bend) + " " + v + " " + u + " " + v;
}
function dotBeamPath(a, b) {
  const [x, y] = a, [u, v] = b, m = (y + v) / 2;
  return "M" + x + " " + y + " C" + x + " " + m + " " + u + " " + m + " " + u + " " + v;
}
function connectorDelta(previous, next, enabled = true) {
  const added = [], removed = [], retained = [];
  for (const id of next.keys()) (previous.has(id) ? retained : added).push(id);
  for (const id of previous.keys()) if (!next.has(id)) removed.push(id);
  return { added: enabled ? added : [], removed: enabled ? removed : [], retained };
}
function flipVector(before, after) {
  if (!before || !after) return null;
  const x = before.left - after.left, y = before.top - after.top;
  return Number.isFinite(x) && Number.isFinite(y) && Math.hypot(x, y) > 2 ? { x, y } : null;
}
function returnRoute(root, id) {
  const edges2 = [...root.querySelectorAll(".threads [data-edge-target]")];
  const select = (target) => {
    const choices = edges2.filter((e) => e.dataset.edgeTarget === target && e.dataset.leave !== "yes");
    return choices.find((e) => e.dataset.dim === "no") || choices[0];
  };
  const sample = (edge) => {
    const path = edge?.querySelector?.(".beamMain");
    if (!path?.getTotalLength || !path?.getPointAtLength || !path?.getScreenCTM || typeof DOMPoint !== "function") return [];
    try {
      const length = path.getTotalLength(), matrix = path.getScreenCTM(), base = root.getBoundingClientRect();
      if (!matrix || !Number.isFinite(length) || length <= 0) return [];
      return Array.from({ length: 11 }, (_, i) => {
        const n = path.getPointAtLength(length * (1 - i / 10)), q = new DOMPoint(n.x, n.y).matrixTransform(matrix);
        return { x: q.x - base.left, y: q.y - base.top };
      }).filter((v) => Number.isFinite(v.x) && Number.isFinite(v.y));
    } catch {
      return [];
    }
  };
  const child = select(id), segment = sample(child);
  if (!segment.length) return [];
  const parent = child?.dataset.edgeParent;
  if (!parent) return segment;
  const trunk = sample(select(parent));
  if (!trunk.length) return [];
  const route = segment.concat(trunk);
  route.childEnd = segment.length - 1;
  return route;
}
function routeProgress(points2) {
  const distance = [0];
  for (let i = 1; i < points2.length; i++) distance.push(distance.at(-1) + Math.hypot(points2[i].x - points2[i - 1].x, points2[i].y - points2[i - 1].y));
  const total = distance.at(-1) || 0;
  return distance.map((n, i) => total ? n / total : i / Math.max(1, points2.length - 1));
}
function neuralPort(pos, point) {
  const x0 = pos.left, x1 = pos.left + pos.width, y0 = pos.top, y1 = pos.top + pos.height;
  const x = Number.isFinite(point?.x) ? point.x : x0;
  const edge = Math.abs(x - x0) <= Math.abs(x - x1) ? "left" : "right";
  return { edge, x: edge === "left" ? x0 : x1, y: Math.max(y0, Math.min(y1, Number.isFinite(point?.y) ? point.y : (y0 + y1) / 2)) };
}
function neuralReturnFrames(pos, route, target, port = neuralPort(pos, route?.[0])) {
  const x = port.x, y = port.y;
  const valid = Array.isArray(route) ? route.filter((p) => Number.isFinite(p?.x) && Number.isFinite(p?.y)) : [];
  const transform = (q, sx, sy = sx) => "translate(" + (q.x - x).toFixed(1) + "px," + (q.y - y).toFixed(1) + "px) scale(" + sx.toFixed(3) + "," + sy.toFixed(3) + ")";
  const frames = [
    { offset: 0, transform: "translate(0px,0px) scale(1)", opacity: 1 },
    { offset: 0.065, transform: "translate(0px,0px) scale(.97,1.035)", opacity: 1 },
    { offset: 0.14, transform: "translate(0px,0px) scale(.38,.82)", opacity: 0.98 }
  ];
  const progress = routeProgress(valid);
  valid.forEach((q, i) => {
    const t = progress[i];
    frames.push({ offset: 0.2 + 0.57 * t, transform: transform(q, 0.25 - 0.188 * t, 0.72 - 0.58 * t), opacity: 1 - 0.27 * t });
  });
  if (target && Number.isFinite(target.x) && Number.isFinite(target.y)) frames.push({ offset: 1, transform: transform(target, 0.035, 0.035), opacity: 0 });
  else frames.push({ offset: 1, transform: transform(valid.at(-1) || { x, y }, 0.04, 0.04), opacity: 0 });
  return frames;
}
function useNodeLifecycle(mapRef, ghostRef, logical, knownStates, fresh2, stamp) {
  const old = React.useRef(null);
  const positions = React.useRef(/* @__PURE__ */ new Map());
  const timers = React.useRef(/* @__PURE__ */ new Set());
  const paintTokens = React.useRef(/* @__PURE__ */ new WeakMap());
  const motions = React.useRef(/* @__PURE__ */ new Map());
  const ghosts = React.useRef(/* @__PURE__ */ new Map());
  const latestLogical = React.useRef(logical);
  latestLogical.current = logical;
  const signature = [...logical.entries()].map(([key, r]) => [key, r.zone, r.state].join(":")).sort().join("|");
  const capture = () => {
    const root = mapRef.current;
    const found = /* @__PURE__ */ new Map();
    if (!root) return found;
    const base = root.getBoundingClientRect();
    for (const node of root.querySelectorAll(".mapNode[data-id],.mapNode[data-owner-id],.mapPlan[data-plan]")) {
      const id = node.dataset.id || node.dataset.ownerId || node.dataset.plan;
      if (!latestLogical.current.has(id)) continue;
      const r = node.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      const br = node.querySelector(".ahpc-branch,.ownerTask")?.getBoundingClientRect?.() || r;
      found.set(id, {
        left: r.left - base.left,
        top: r.top - base.top,
        width: r.width,
        height: r.height,
        node,
        card: { left: br.left - base.left, top: br.top - base.top, width: br.width, height: br.height },
        title: node.querySelector("strong")?.textContent || id
      });
    }
    return found;
  };
  function later(callback, delay) {
    const timer = setTimeout(() => {
      timers.current.delete(timer);
      callback();
    }, delay);
    timers.current.add(timer);
    return timer;
  }
  function removeGhost(id) {
    const found = ghosts.current.get(id);
    if (!found) return;
    clearTimeout(found.timer);
    found.motion?.cancel();
    timers.current.delete(found.timer);
    found.node.remove();
    ghosts.current.delete(id);
  }
  function clearEffects() {
    for (const motion of motions.current.values()) motion.cancel();
    motions.current.clear();
    for (const timer of timers.current) clearTimeout(timer);
    timers.current.clear();
    for (const found of ghosts.current.values()) found.motion?.cancel();
    ghosts.current.clear();
    paintTokens.current = /* @__PURE__ */ new WeakMap();
    ghostRef.current?.replaceChildren();
    for (const el of mapRef.current?.querySelectorAll(".mapArrive,.mapHandoff") || []) {
      el.classList.remove("mapArrive", "mapHandoff");
      delete el.dataset.birthEdge;
      for (const prop of ["--birth-ox", "--birth-oy", "--birth-x", "--birth-y"]) el.style.removeProperty?.(prop);
    }
  }
  React.useLayoutEffect(() => {
    const root = mapRef.current;
    if (!root) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const enabled = fresh2 && !reduced && !document.hidden;
    for (const id of logical.keys()) removeGhost(id);
    const delta = transitionDelta(old.current, logical, knownStates, enabled);
    const change = delta.arrivals.length || delta.handoffs.length || delta.departures.length;
    if (change) {
      for (const motion of motions.current.values()) motion.cancel();
      motions.current.clear();
    }
    const next = capture();
    if (!enabled) {
      clearEffects();
      old.current = null;
      positions.current = /* @__PURE__ */ new Map();
      return;
    }
    const paint = (id, cls) => {
      const node = next.get(id)?.node;
      if (!node) return;
      node.classList.remove("mapArrive", "mapHandoff");
      delete node.dataset.birthEdge;
      for (const prop of ["--birth-ox", "--birth-oy", "--birth-x", "--birth-y"]) node.style.removeProperty?.(prop);
      if (cls === "mapArrive" && logical.get(id)?.zone === "map") {
        const core = root.querySelector(".mapScene .ahpc-core>canvas") || root.querySelector(".mapScene .ahpc-core>svg") || root.querySelector(".mapScene .ahpc-core");
        const b = core?.getBoundingClientRect(), n = node.getBoundingClientRect();
        if (b && b.width && b.height) {
          const card = node.querySelector(".ahpc-branch,.ownerTask")?.getBoundingClientRect?.() || n;
          const scene = root.querySelector(".mapScene"), narrow = typeof getComputedStyle === "function" && scene && getComputedStyle(scene).display === "flex";
          const edge = narrow || b.left + b.width / 2 <= card.left + card.width / 2 ? "left" : "right";
          const portX = edge === "left" ? card.left : card.right ?? card.left + card.width, portY = card.top + card.height / 2;
          node.dataset.birthEdge = edge;
          node.style.setProperty("--birth-ox", portX - n.left + "px");
          node.style.setProperty("--birth-oy", portY - n.top + "px");
          node.style.setProperty("--birth-x", b.left + b.width / 2 - portX + "px");
          node.style.setProperty("--birth-y", b.top + b.height * 0.52 - portY + "px");
        }
      }
      node.classList.add(cls);
      const token = {};
      paintTokens.current.set(node, token);
      later(() => {
        if (paintTokens.current.get(node) === token) {
          node.classList.remove(cls);
          delete node.dataset.birthEdge;
          for (const prop of ["--birth-ox", "--birth-oy", "--birth-x", "--birth-y"]) node.style.removeProperty?.(prop);
        }
      }, 1260);
    };
    if (change && old.current) {
      for (const [id, pos] of next) {
        if (!old.current.has(id) || !pos.node.animate) continue;
        const v = flipVector(positions.current.get(id), pos);
        if (!v) continue;
        const motion = pos.node.animate(
          [{ transform: "translate(" + v.x + "px," + v.y + "px)" }, { transform: "translate(0,0)" }],
          { duration: 760, easing: "cubic-bezier(.2,.72,.22,1)" }
        );
        motions.current.set(pos.node, motion);
        const done = () => {
          if (motions.current.get(pos.node) === motion) motions.current.delete(pos.node);
        };
        motion.onfinish = done;
        motion.oncancel = done;
      }
      root.dispatchEvent(new CustomEvent("map-geometry-motion", { bubbles: true }));
    }
    delta.arrivals.forEach((id) => paint(id, "mapArrive"));
    if (delta.arrivals.length) root.dispatchEvent(new CustomEvent("map-geometry-motion", { bubbles: true }));
    delta.handoffs.forEach((id) => paint(id, "mapHandoff"));
    for (const id of delta.departures) {
      const prior = positions.current.get(id);
      const host = ghostRef.current;
      if (!prior || !host) continue;
      const pos = { ...prior, ...prior.card };
      removeGhost(id);
      const ghost = document.createElement("div");
      ghost.className = "mapDissolve";
      ghost.dataset.returnId = id;
      ghost.setAttribute("aria-hidden", "true");
      ghost.style.left = pos.left + "px";
      ghost.style.top = pos.top + "px";
      ghost.style.width = pos.width + "px";
      ghost.style.height = pos.height + "px";
      const core = root.querySelector(".mapScene .ahpc-core>canvas") || root.querySelector(".mapScene .ahpc-core>svg") || root.querySelector(".mapScene .ahpc-core");
      let target = null, route = [], port = null;
      if (core && old.current?.get(id)?.zone === "map" && ["COMPLETED", "DONE"].includes(knownStates.get(id))) {
        ghost.dataset.returnToCore = "yes";
        const box = root.getBoundingClientRect(), r = core.getBoundingClientRect();
        route = returnRoute(root, id);
        if (route.length) {
          const progress = routeProgress(route);
          ghost.dataset.pullMs = String(Math.max(120, Math.round(1260 * 0.57 * (progress[route.childEnd ?? route.length - 1] || 1))));
          target = { x: r.left - box.left + r.width * 0.5, y: r.top - box.top + r.height * 0.52 };
          port = neuralPort(pos, route[0]);
          const px = port.x - pos.left, py = port.y - pos.top;
          ghost.dataset.anchorEdge = port.edge;
          ghost.style.transformOrigin = px + "px " + py + "px";
          ghost.style.setProperty("--port-x", px + "px");
          ghost.style.setProperty("--port-y", py + "px");
          ghost.style.setProperty("--return-x", target.x - port.x + "px");
          ghost.style.setProperty("--return-y", target.y - port.y + "px");
          ghost.classList.add("mapPull");
        } else delete ghost.dataset.returnToCore;
      }
      const name = document.createElement("span");
      name.textContent = pos.title;
      ghost.append(name);
      for (let i = 0; i < (port ? 15 : 7); i++) {
        const spark = document.createElement("i");
        const sx = i * 31 % 95 + 3, sy = i * 23 % 82 + 7;
        spark.style.setProperty("--x", sx + "%");
        spark.style.setProperty("--y", sy + "%");
        if (port) {
          spark.style.setProperty("--drain-x", port.x - pos.left - pos.width * sx / 100 + "px");
          spark.style.setProperty("--drain-y", port.y - pos.top - pos.height * sy / 100 + "px");
          spark.style.setProperty("--spark-delay", i % 5 * 18 + "ms");
        }
        spark.style.setProperty("--dx", (i % 2 ? 1 : -1) * (12 + i * 4) + "px");
        spark.style.setProperty("--dy", (i % 3 - 1) * (12 + i * 3) + "px");
        ghost.append(spark);
      }
      host.append(ghost);
      let motion = null;
      if (target && route.length && typeof ghost.animate === "function") {
        motion = ghost.animate(neuralReturnFrames(pos, route, target, port), { duration: 1260, easing: "linear", fill: "both" });
      } else ghost.classList.remove("mapPull");
      const timer = later(() => {
        if (ghosts.current.get(id)?.node === ghost) removeGhost(id);
      }, 1320);
      ghosts.current.set(id, { node: ghost, timer, motion });
    }
    old.current = new Map(logical);
    if (change || motions.current.size === 0) positions.current = next;
  }, [signature, fresh2, stamp]);
  React.useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const reset = () => {
      clearEffects();
      old.current = null;
      positions.current = /* @__PURE__ */ new Map();
    };
    const resize = () => {
      if (!motions.current.size) positions.current = capture();
    };
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(resize) : null;
    if (mapRef.current) observer?.observe(mapRef.current);
    document.addEventListener("visibilitychange", reset);
    media.addEventListener?.("change", reset);
    window.addEventListener("resize", resize);
    const scroll = () => {
      clearEffects();
      positions.current = capture();
    };
    mapRef.current?.addEventListener?.("scroll", scroll, true);
    return () => {
      mapRef.current?.removeEventListener?.("scroll", scroll, true);
      document.removeEventListener("visibilitychange", reset);
      media.removeEventListener?.("change", reset);
      window.removeEventListener("resize", resize);
      observer?.disconnect();
      clearEffects();
    };
  }, []);
}
function pollVisible(read, onValue, onLost, { interval = 2500, timeout = 4500, doc = document, now = Date.now, later = setTimeout, cancel = clearTimeout } = {}) {
  let stopped = false, scheduled = null, current = null, generation = 0;
  const clear = () => {
    if (scheduled !== null) {
      cancel(scheduled);
      scheduled = null;
    }
  };
  const schedule = (delay) => {
    clear();
    if (!stopped && !doc.hidden) scheduled = later(() => {
      scheduled = null;
      refresh();
    }, delay);
  };
  const invalidate = () => {
    generation++;
    clear();
    current?.abort();
    onLost();
  };
  async function refresh() {
    if (stopped || doc.hidden || current || !read) return;
    const begin = now(), epoch = generation, controller = new AbortController();
    current = controller;
    const deadline = later(() => controller.abort(), timeout);
    try {
      const value = await read(controller.signal);
      if (!stopped && !doc.hidden && epoch === generation) {
        if (controller.signal.aborted) onLost();
        else onValue(value);
      }
    } catch {
      if (!stopped && !doc.hidden && epoch === generation) onLost();
    } finally {
      cancel(deadline);
      current = null;
      if (!stopped && !doc.hidden) schedule(epoch !== generation ? 0 : Math.max(500, interval - (now() - begin)));
    }
  }
  const visibility = () => {
    invalidate();
    if (!doc.hidden && !current) refresh();
  };
  doc.addEventListener("visibilitychange", visibility);
  if (!doc.hidden) refresh();
  return () => {
    stopped = true;
    generation++;
    clear();
    current?.abort();
    doc.removeEventListener("visibilitychange", visibility);
  };
}
function useRoleData(ownClock = true) {
  const [signal, set] = React.useState({ data: null, status: "loading" }), [tick, time] = React.useState(Date.now);
  React.useEffect(() => {
    const stop = pollVisible(async (signal2) => {
      const res = await fetch("/api/roles", { cache: "no-store", signal: signal2 });
      if (!res.ok) throw Error();
      const rows = await res.json();
      if (!Array.isArray(rows)) throw Error();
      return rows;
    }, (rows) => {
      set({ data: rows, status: "ok" });
      time(Date.now());
    }, () => {
      set((previous) => ({ data: previous.data?.map((r) => ({ ...r, lost: true })) || null, status: "unavailable" }));
      time(Date.now());
    }, { timeout: 7e3 });
    const clock2 = ownClock ? setInterval(() => {
      if (!document.hidden) time(Date.now());
    }, 1e3) : null;
    return () => {
      stop();
      if (clock2 !== null) clearInterval(clock2);
    };
  }, [ownClock]);
  return { ...signal, tick };
}
var EXEC_CLIENTS = /* @__PURE__ */ new Set(["dot", "codex", "deepseek", "claude", "opencode", "local", "other"]);
var roleKey = (row) => row.key || row.role;
function nestedRoleExecutions(data, tick) {
  const byId = /* @__PURE__ */ new Map(), conflicts = /* @__PURE__ */ new Set(), issues = /* @__PURE__ */ new Set();
  for (const parent of Array.isArray(data) ? data : []) {
    if (!parent || typeof parent.role !== "string" || !/^[a-z][a-z-]{0,39}$/.test(parent.role) || ["dot-work", "backup"].includes(parent.role) || !Object.hasOwn(parent, "executions_status")) continue;
    if (!["role-v1", void 0].includes(parent.source) || typeof parent.name !== "string" || parent.lost || parent.executions_status !== "ok" || !Array.isArray(parent.executions)) {
      issues.add(parent.role);
      continue;
    }
    for (const e of parent.executions) {
      if (!e || e.source !== "coordinator-execution-v1" || e.role !== parent.role || typeof e.execution_id !== "string" || !/^[a-f0-9]{64}$/.test(e.execution_id) || !TASK_ID.test(e.task_id) || !(e.plan_id === null || PLAN_ID.test(e.plan_id)) || !(e.client === null || EXEC_CLIENTS.has(e.client)) || !Number.isSafeInteger(e.started) || !Number.isSafeInteger(e.heartbeat) || e.started <= 0 || e.heartbeat < e.started || e.heartbeat > tick || e.phase === "heartbeat" && e.heartbeat === e.started) {
        issues.add(parent.role);
        continue;
      }
      const active = ["start", "heartbeat"].includes(e.phase) && e.evidence === "observed-running" && ["fresh", "stale"].includes(e.freshness);
      const terminal = ["done", "error"].includes(e.phase) && e.evidence === "callback" && e.freshness === "terminal";
      if (!active && !terminal) {
        issues.add(parent.role);
        continue;
      }
      if (terminal && tick - e.heartbeat > 864e5) continue;
      const label = terminal ? e.phase === "done" ? "\u0417\u0430\u0432\u0435\u0440\u0448\u0435\u043D\u043E" : "\u041E\u0448\u0438\u0431\u043A\u0430" : e.freshness === "fresh" && tick - e.heartbeat < 12e4 ? "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442" : "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B";
      const row = {
        role: parent.role,
        name: parent.name,
        source: e.source,
        task_id: e.task_id,
        plan_id: e.plan_id,
        client: e.client,
        phase: e.phase,
        started: e.started,
        heartbeat: e.heartbeat,
        label,
        key: "execution:" + e.execution_id
      };
      const previous = byId.get(e.execution_id);
      if (previous && ["role", "task_id", "plan_id", "client", "started"].some((key) => row[key] !== previous[key])) {
        conflicts.add(e.execution_id);
        issues.add(parent.role);
        issues.add(previous.role);
        continue;
      }
      const previousTerminal = previous && ["done", "error"].includes(previous.phase);
      if (previousTerminal && !terminal) continue;
      if (!previous || terminal && !previousTerminal || row.heartbeat > previous.heartbeat || row.heartbeat === previous.heartbeat && (terminal || row.label === "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B")) byId.set(e.execution_id, row);
    }
  }
  return { rows: [...byId.entries()].filter(([id, row]) => !conflicts.has(id) && !issues.has(row.role)).map(([, row]) => row), issues };
}
function RoleStrip({ tasks, openCard }) {
  const { data, tick, status } = useRoleData();
  const graph = buildCoordination(tasks, null, tick);
  const model = buildMapModel(tasks, graph);
  return h(RoleView, { working: [...model.working, ...model.owner], knownTasks: [...items(tasks?.tasks?.items), ...items(tasks?.open_tasks?.items)], knownPlans: items(tasks?.plans?.recent?.items), plans: partitionPlanCards(tasks).plans, fresh: graph.tasksFresh, openCard, data, tick, status });
}
function RoleView({ working = [], knownTasks = [], plans = [], knownPlans = [], fresh: fresh2 = false, openCard, data, tick, status }) {
  const expiry = Math.max(tick, Date.now());
  const nested = nestedRoleExecutions(data, expiry);
  const attempts = dotAttemptRows(data, expiry);
  const separate = nested.rows.concat(attempts.map((r) => ({ ...r, name: "Dot", key: "dot:" + r.execution_id, label: roleState(r, expiry) })));
  const rows = [...(data || []).filter((r) => !(r.role === "dot-work" && Object.hasOwn(r, "dot_status")) && !separate.some((x) => x.role === r.role && x.task_id === r.task_id && x.plan_id === r.plan_id)).map((r) => ({ ...r, key: roleKey(r), label: r.lost && ["start", "heartbeat"].includes(r.phase) ? "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B" : roleState(r, expiry) })), ...separate];
  const visible = rows.filter((r) => r.label !== "\u041D\u0435\u0442 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u044F" && r.label !== "\u0417\u0430\u0432\u0435\u0440\u0448\u0435\u043D\u043E");
  const ended = rows.filter((r) => r.label === "\u0417\u0430\u0432\u0435\u0440\u0448\u0435\u043D\u043E");
  const quiet = rows.filter((r) => r.label === "\u041D\u0435\u0442 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u044F");
  const unavailable = !data || data.length > 0 && data.every((r) => r.lost);
  return h(
    "section",
    { className: "roleStrip", "aria-label": "\u0410\u0433\u0435\u043D\u0442\u044B" },
    h(
      "div",
      { className: "roleStripHead" },
      h("strong", null, "\u0410\u0433\u0435\u043D\u0442\u044B"),
      h("span", { role: "status" }, status === "loading" ? "\u0417\u0430\u0433\u0440\u0443\u0437\u043A\u0430 \u0441\u0438\u0433\u043D\u0430\u043B\u043E\u0432\u2026" : unavailable ? "\u0418\u0441\u0442\u043E\u0447\u043D\u0438\u043A \u0441\u0438\u0433\u043D\u0430\u043B\u043E\u0432 \u043D\u0435\u0434\u043E\u0441\u0442\u0443\u043F\u0435\u043D" : nested.issues.size || data.some((r) => r.dot_status && r.dot_status !== "ok") ? "\u0427\u0430\u0441\u0442\u044C \u0441\u0438\u0433\u043D\u0430\u043B\u043E\u0432 \u043D\u0435\u0434\u043E\u0441\u0442\u0443\u043F\u043D\u0430" : !visible.length ? "\u041D\u0435\u0442 \u0441\u0432\u0435\u0436\u0438\u0445 \u0441\u0438\u0433\u043D\u0430\u043B\u043E\u0432" : null)
    ),
    visible.length > 0 && h("div", { className: "roleStripItems" }, visible.map((r) => {
      const live = r.label === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442", stale = r.label === "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B";
      const branch = fresh2 && r.task_id && working.find((b) => b.taskId === r.task_id);
      const known = fresh2 && (r.task_id ? branch?.task || knownTasks.find((t) => t.id === r.task_id) : plans.find((p) => p.id === r.plan_id) || knownPlans.find((p) => p.id === r.plan_id));
      const closed = known && ["COMPLETED", "FAILED", "CANCELLED", "DEFERRED", "DONE", "REJECTED"].includes(known.status);
      const waiting = known && !closed && (eventWait(known) || ownerTask(known) || known.waiting?.on === "owner" || (r.task_id ? known.status !== "RUNNING" : known.status !== "ACTIVE"));
      const exactPlan = !r.task_id || !r.plan_id || branch?.activePlanIds?.includes(r.plan_id);
      const target = exactPlan ? known : null;
      const state = closed ? "stale" : waiting ? "wait" : live ? "active" : stale ? "stale" : "error";
      const label = closed ? "\u041A\u0430\u0440\u0442\u043E\u0447\u043A\u0430 \u0437\u0430\u043A\u0440\u044B\u0442\u0430" : waiting ? "\u041E\u0436\u0438\u0434\u0430\u0435\u0442" : stale ? "\u041D\u0435\u0442 \u0441\u0432\u0435\u0436\u0435\u0433\u043E \u0441\u0438\u0433\u043D\u0430\u043B\u0430" : r.label;
      const id = r.task_id || r.plan_id;
      const props = target?.path && openCard ? { type: "button", onClick: () => openCard(target) } : {};
      return h(
        props.onClick ? "button" : "span",
        {
          ...props,
          className: "roleStripItem",
          key: roleKey(r),
          "data-role": r.role,
          "data-agent-state": state,
          title: stale ? "\u041F\u043E\u0441\u043B\u0435\u0434\u043D\u0438\u0439 \u0441\u0438\u0433\u043D\u0430\u043B " + clock(r.heartbeat) : void 0
        },
        h("i", { "aria-hidden": true }),
        h("b", null, r.name || r.role),
        h("span", null, label),
        id && h("span", { className: "roleStripRef" }, id)
      );
    })),
    (ended.length > 0 || quiet.length > 0) && h(
      "div",
      { className: "roleStripHistory" },
      ended.length > 0 && h("details", null, h("summary", null, "\u0417\u0430\u0432\u0435\u0440\u0448\u0435\u043D\u0438\u044F \xB7 " + ended.length), ended.map((r) => h("div", { key: roleKey(r) }, [r.name, r.task_id, clock(r.heartbeat)].filter(Boolean).join(" \xB7 ")))),
      quiet.length > 0 && h("details", null, h("summary", null, "\u0411\u0435\u0437 \u043E\u0442\u0434\u0435\u043B\u044C\u043D\u043E\u0433\u043E \u0441\u0438\u0433\u043D\u0430\u043B\u0430 \xB7 " + quiet.length), quiet.map((r) => r.name).join(", "))
    )
  );
}
function selectMapRoles(data, tick, working = [], fresh2 = false, allowUnlinkedDot = false, knownTasks = [], linkDot = true) {
  const valid = /* @__PURE__ */ new Map();
  for (const row of Array.isArray(data) ? data : []) {
    if (!row || typeof row.role !== "string" || !/^[a-z][a-z-]{0,39}$/.test(row.role)) continue;
    if (row.role === "dot-work" !== (row.source === "coordinator-report")) continue;
    const previous = valid.get(row.role);
    if (!previous || !Number.isFinite(row.heartbeat) || Number.isFinite(previous.heartbeat) && (row.heartbeat > previous.heartbeat || row.heartbeat === previous.heartbeat && (row.lost || !["start", "heartbeat"].includes(row.phase)))) valid.set(row.role, row);
  }
  const core = [], byTask = /* @__PURE__ */ new Map();
  let dot = null;
  const parent = valid.get("dot-work"), hasModern = !!parent && Object.hasOwn(parent, "dot_status");
  const dotRows = hasModern ? dotAttemptRows(data, tick).filter((r) => roleState(r, tick) === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442") : parent ? [parent] : [];
  const dotLinks = [];
  const cards = new Map([...working.map((b) => b.task), ...knownTasks].map((t) => [t.id, t]));
  for (const row of [...valid.values()].filter((r) => r.role !== "dot-work").concat(nestedRoleExecutions(data, tick).rows, dotRows)) {
    const observed = row.source === "coordinator-execution-v1" ? row.label === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442" : roleState(row, tick) === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442";
    if (!["start", "heartbeat"].includes(row.phase) || row.lost || !observed) continue;
    const known = fresh2 && cards.get(row.task_id);
    const inactiveCard = known && (known.status !== "RUNNING" || eventWait(known));
    const linked = fresh2 && row.task_id && working.find((b) => b.taskId === row.task_id && b.task?.path && b.task.status === "RUNNING" && !eventWait(b.task) && (!row.plan_id || b.activePlanIds?.includes(row.plan_id)));
    if (row.role === "dot-work") {
      if (inactiveCard && (hasModern || allowUnlinkedDot) || hasModern && row.task_id && !linked && !allowUnlinkedDot) continue;
      const branch = linkDot && linked;
      dotLinks.push({
        target: branch ? branch.task : null,
        taskId: row.task_id,
        planId: row.plan_id,
        activePlanIds: branch ? (branch.activePlanIds || []).filter((id) => !row.plan_id || row.plan_id === id) : [],
        key: row.task_id || row.plan_id || "core",
        member: row.execution_id || String(row.started)
      });
      continue;
    }
    if (inactiveCard) continue;
    const item = { role: row.role, label: row.name || row.role, key: roleKey(row), placement: linked ? "task" : "core", target: linked ? linked.task : null, planId: row.plan_id, taskId: row.task_id, client: row.source === "coordinator-execution-v1" ? row.client : null };
    if (linked) {
      if (!byTask.has(linked.taskId)) byTask.set(linked.taskId, []);
      byTask.get(linked.taskId).push(item);
    } else core.push(item);
  }
  if (dotLinks.length) {
    const one = dotLinks.length === 1 ? dotLinks[0] : null;
    dot = {
      role: "dot-work",
      label: "Dot",
      placement: "above-coordinator",
      target: one?.target || null,
      taskId: one?.taskId || null,
      planId: one?.planId || null,
      activePlanIds: [...new Set(dotLinks.flatMap((x) => x.activePlanIds))],
      links: dotLinks,
      ...hasModern ? { streams: [...new Set(dotLinks.filter((x) => x.target).map((x) => x.key))].sort(), members: dotLinks.map((x) => x.member).sort() } : {}
    };
  }
  return { core, byTask, dot };
}
function eligibleRolePlanIds(branch, linkedRoles, activePlans) {
  if (branch?.task?.status !== "RUNNING" || eventWait(branch.task) || !linkedRoles?.length) return [];
  const allowed = new Set(activePlans.filter((p) => p.wait?.kind !== "event" && p.waiting?.on !== "owner").map((p) => p.id));
  return [...new Set((branch.activePlanIds || []).filter((id) => allowed.has(id) && linkedRoles.some((r) => !r.planId || r.planId === id)))];
}
function resolveDotObservation(data, now, working, tasksFresh, motionReady, knownTasks = []) {
  const observation = dotObservationState(data, now, true);
  const roles = selectMapRoles(data, now, working, tasksFresh, true, knownTasks, motionReady);
  if (observation.state !== "active") roles.dot = null;
  else if (roles.dot) roles.dot.linkageUnavailable = !motionReady || roles.dot.links.every((link) => link.taskId && !link.target);
  if (observation.state === "active" && !roles.dot) observation.state = "unknown";
  const lastDotTasks = lastConfirmedDotTasks(data, now, working, motionReady);
  const staleNotice = lastDotTasks.size ? { count: lastDotTasks.size, at: Math.max(...lastDotTasks.values()) } : null;
  const standalone = observation.state === "expired" ? dotAttemptRows(data, now).filter((r) => !r.task_id && !r.plan_id && roleState(r, now) === "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B" && now - r.heartbeat < 864e5) : [];
  const unconfirmedAt = !roles.dot ? staleNotice?.at ?? (standalone.length ? Math.max(...standalone.map((r) => r.heartbeat)) : null) : null;
  return { roles, observation, staleNotice, unconfirmedAt, lastDotTasks };
}
function lastConfirmedDotTasks(data, now, working, complete) {
  const result = /* @__PURE__ */ new Map();
  if (!complete || !Array.isArray(data)) return result;
  const parent = data.filter((r) => r?.role === "dot-work");
  if (parent.length !== 1 || parent[0].lost) return result;
  const row = parent[0];
  const attempts = Object.hasOwn(row, "dot_status") ? dotAttemptRows(data, now) : row.source === "coordinator-report" ? [row] : [];
  const latest = /* @__PURE__ */ new Map();
  for (const r of attempts) {
    if (!r.task_id) continue;
    const prev = latest.get(r.task_id);
    if (!prev || r.heartbeat > prev.heartbeat || r.heartbeat === prev.heartbeat && ["done", "error"].includes(r.phase)) latest.set(r.task_id, r);
  }
  for (const [taskId, r] of latest) {
    if (roleState(r, now) !== "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B" || now - r.heartbeat >= 864e5) continue;
    if (working.some((b) => b.taskId === taskId && b.task?.path && b.task.status === "RUNNING" && !eventWait(b.task) && (!r.plan_id || b.activePlanIds?.includes(r.plan_id)))) result.set(taskId, r.heartbeat);
  }
  return result;
}
function staleDotNotice(data, now, working, complete) {
  const map = lastConfirmedDotTasks(data, now, working, complete);
  return map.size ? { count: map.size, at: Math.max(...map.values()) } : null;
}
function dotObservationState(data, now, complete) {
  if (!complete || !Array.isArray(data)) return { state: "unknown", epoch: null };
  const matches = data.filter((r2) => r2?.role === "dot-work");
  if (matches.length !== 1) return { state: "unknown", epoch: null };
  const r = matches[0];
  if (r.lost) return { state: "unknown", epoch: null };
  if (Object.hasOwn(r, "dot_status")) {
    const rows = dotAttemptRows(data, now);
    const active = rows.filter((x) => roleState(x, now) === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442");
    const proof = rows.map((x) => ({ id: x.execution_id, state: roleState(x, now) === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442" ? "active" : roleState(x, now) === "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B" ? "expired" : "terminal" }));
    if (active.length) return { state: "active", epoch: Math.min(...active.map((x) => x.started)), proof };
    if (!rows.length) return { state: "unknown", epoch: null, proof: [] };
    const newest = rows.reduce((a, b) => a.heartbeat >= b.heartbeat ? a : b);
    return { state: roleState(newest, now) === "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B" ? "expired" : "terminal", epoch: newest.started, proof };
  }
  if (r.source !== "coordinator-report") return { state: "unknown", epoch: null };
  const value = roleState(r, now);
  const state = value === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442" ? "active" : value === "\u0421\u0438\u0433\u043D\u0430\u043B \u0443\u0441\u0442\u0430\u0440\u0435\u043B" ? "expired" : ["\u0417\u0430\u0432\u0435\u0440\u0448\u0435\u043D\u043E", "\u041E\u0448\u0438\u0431\u043A\u0430"].includes(value) ? "terminal" : "unknown";
  return { state, epoch: state === "unknown" ? null : r.started };
}
function dotAttemptRows(data, now) {
  const parents = Array.isArray(data) ? data.filter((r) => r?.role === "dot-work") : [];
  if (parents.length !== 1 || parents[0].lost || parents[0].dot_status !== "ok" || !Array.isArray(parents[0].dot_attempts) || parents[0].dot_attempts.length > 512) return [];
  const seen = /* @__PURE__ */ new Set(), freshKeys = /* @__PURE__ */ new Set(), rows = [];
  for (const e of parents[0].dot_attempts) {
    if (e?.source !== "coordinator-report" || e.role !== "dot-work" || typeof e.execution_id !== "string" || !/^[a-f0-9]{64}$/.test(e.execution_id) || seen.has(e.execution_id) || !["fresh", "stale", "terminal"].includes(e.freshness) || !Number.isSafeInteger(e.started) || !Number.isSafeInteger(e.heartbeat) || e.started <= 0 || e.heartbeat < e.started || e.heartbeat > now || e.task_id !== null && !/^T-[0-9]{4,8}$/.test(e.task_id) || e.plan_id !== null && !/^P-[0-9]{4,8}$/.test(e.plan_id) || e.phase === "start" && e.started !== e.heartbeat || e.phase === "heartbeat" && e.started >= e.heartbeat || (e.freshness === "terminal" ? !["done", "error"].includes(e.phase) : !["start", "heartbeat"].includes(e.phase))) return [];
    seen.add(e.execution_id);
    if (e.freshness === "terminal" && now - e.heartbeat >= 864e5) continue;
    const state = roleState(e, now);
    if (state === "\u041D\u0435\u0442 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u044F") return [];
    if (e.freshness === "stale") {
      if (state === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442") continue;
    }
    if (state === "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442") {
      const key = e.task_id || e.plan_id || "core";
      if (freshKeys.has(key)) return [];
      freshKeys.add(key);
    }
    rows.push(e);
  }
  return rows;
}
function dotMembersEnded(previous, proof) {
  if (!Array.isArray(previous) || !previous.length || !Array.isArray(proof)) return false;
  const states = new Map(proof.map((x) => [x.id, x.state]));
  return previous.every((id) => ["terminal", "expired"].includes(states.get(id)));
}
function projectDotEpochs(registry, dot, proof) {
  if (!Array.isArray(proof)) return { streams: void 0, proof: void 0 };
  const token = (id) => {
    if (!registry.ids.has(id)) registry.ids.set(id, ++registry.next);
    return String(registry.ids.get(id));
  };
  const entries = proof.map((x) => [token(x.id), x.state]);
  return {
    streams: dot?.streams ? dot.links.filter((x) => dot.streams.includes(x.key)).map((x) => x.key + ":" + token(x.member)).join(",") : void 0,
    proof: entries.map(([id, state]) => id + ":" + state).join(",")
  };
}
function useDotPresence(slotRef, active, state, epoch, members = null, proof = null, independent = false) {
  const last = React.useRef(null), ghost = React.useRef(null), timer = React.useRef(null), birthCycle = React.useRef(false), departingMembers = React.useRef(null);
  const signature = members ? members.join(",") : null;
  const proofSignature = Array.isArray(proof) ? proof.map((x) => x.id + ":" + x.state).join(",") : null;
  const latest = React.useRef({ active, state, epoch, members, independent });
  latest.current = { active, state, epoch, members, independent };
  const clear = () => {
    clearTimeout(timer.current);
    timer.current = null;
    ghost.current?.remove();
    ghost.current = null;
    departingMembers.current = null;
    slotRef.current?.classList.remove("dotBorn", "dotBornAlt", "dotReturning");
  };
  const enabled = () => !document.hidden && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const follow = () => slotRef.current?.dispatchEvent(new CustomEvent("map-geometry-motion", { bubbles: true }));
  const particles = (node) => {
    for (let i = 0; i < 8; i++) {
      const spark = document.createElement("i"), angle = i * Math.PI / 4;
      spark.style.setProperty("--dx", Math.round(Math.cos(angle) * 30) + "px");
      spark.style.setProperty("--dy", Math.round(Math.sin(angle) * 22) + "px");
      node.append(spark);
    }
  };
  React.useLayoutEffect(() => {
    const slot = slotRef.current;
    if (!slot) return;
    const previous = last.current;
    const artwork = active ? previous?.active && previous.artwork ? previous.artwork : slot.querySelector?.(".dotNeuralArt")?.cloneNode?.(true) : null;
    last.current = { active, state, epoch, members, independent, artwork };
    if (!enabled() || state === "unknown") {
      clear();
      return;
    }
    if (departingMembers.current && !dotMembersEnded(departingMembers.current, proof)) clear();
    const overlap = members && previous?.members && members.some((id) => previous.members.includes(id));
    if (active && (!previous?.active || (members && previous.members ? !overlap : previous.epoch !== epoch))) {
      clear();
      birthCycle.current = !birthCycle.current;
      slot.classList.add("dotBorn");
      if (birthCycle.current) slot.classList.add("dotBornAlt");
      const node = document.createElement("span");
      node.className = "dotBirthParticles";
      node.setAttribute("aria-hidden", "true");
      particles(node);
      ghost.current = node;
      slot.append(node);
      follow();
      timer.current = setTimeout(() => {
        clear();
      }, 700);
    } else if (!active && previous?.active && (previous.members ? dotMembersEnded(previous.members, proof) : previous.epoch === epoch) && ["terminal", "expired"].includes(state)) {
      clear();
      const node = document.createElement("span");
      node.className = "dotReturnGhost" + (previous.independent ? " dotSelfGhost" : "");
      node.setAttribute("aria-hidden", "true");
      if (previous.artwork) {
        node.append(previous.artwork.cloneNode(true));
        node.dataset.neuralGhost = "yes";
      }
      particles(node);
      ghost.current = node;
      departingMembers.current = previous.members;
      slot.append(node);
      slot.classList.add("dotReturning");
      follow();
      timer.current = setTimeout(() => {
        clear();
        follow();
      }, 1240);
    } else if (!active && previous?.active) {
      clear();
    }
  }, [active, state, epoch, signature, proofSignature, independent]);
  React.useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const reset = () => {
      clear();
      const state2 = latest.current;
      last.current = { ...state2, artwork: state2.active ? slotRef.current?.querySelector?.(".dotNeuralArt")?.cloneNode?.(true) : null };
    };
    document.addEventListener("visibilitychange", reset);
    media.addEventListener?.("change", reset);
    window.addEventListener("pagehide", reset);
    return () => {
      document.removeEventListener("visibilitychange", reset);
      media.removeEventListener?.("change", reset);
      window.removeEventListener("pagehide", reset);
      clear();
    };
  }, []);
}
var dotNeuralPaths = Array.from({ length: 25 }, (_, i) => {
  const a = i * 2.399963, r = 28 + 24 * (0.5 + 0.5 * Math.sin(i * 2.137)), q = 15 + 11 * Math.cos(i * 1.17);
  const point = (radius, angle) => [60 + radius * Math.cos(angle), 60 + radius * Math.sin(angle)];
  const [x, y] = point(r, a), [u, v] = point(q, a + 0.3), [b, c] = point(r * 0.73, a - 0.29);
  const [tx, ty] = point(r + 5, a + 0.13), [fx, fy] = point(r * 0.84, a + 0.43);
  const n = (v2) => +v2.toFixed(2);
  const path = "M " + n(60 + 5 * Math.cos(a)) + " " + n(60 + 5 * Math.sin(a)) + " Q " + n(u) + " " + n(v) + " " + n(b) + " " + n(c) + " T " + n(x) + " " + n(y);
  return { path, branch: "M " + n(b) + " " + n(c) + " Q " + n(fx) + " " + n(fy) + " " + n(tx) + " " + n(ty), x: n(x), y: n(y), tx: n(tx), ty: n(ty), color: i % 5 === 0 ? "#fff4c5" : i % 3 === 0 ? "#b5b7ff" : "#80fff1", delay: -(i % 7) * 0.47 };
});
var dotCrossLinks = dotNeuralPaths.slice(0, 17).map((f, i) => {
  const q = dotNeuralPaths[(i + 5) % dotNeuralPaths.length], cx = (f.x + q.x) / 2, cy = (f.y + q.y) / 2;
  return "M " + f.x + " " + f.y + " Q " + (60 + (cx - 60) * 0.67).toFixed(2) + " " + (60 + (cy - 60) * 0.67).toFixed(2) + " " + q.x + " " + q.y;
});
function DotNeuralArt() {
  return h(
    "svg",
    { className: "dotNeuralArt", viewBox: "0 0 120 120", "aria-hidden": true, focusable: false },
    h(
      "defs",
      null,
      h("radialGradient", { id: "dotNeuralCore" }, h("stop", { offset: "0%", stopColor: "#ffffff" }), h("stop", { offset: "16%", stopColor: "#eafffa" }), h("stop", { offset: "36%", stopColor: "#83fff1", stopOpacity: ".88" }), h("stop", { offset: "64%", stopColor: "#2cadd1", stopOpacity: ".28" }), h("stop", { offset: "100%", stopColor: "#183d6c", stopOpacity: "0" })),
      h("radialGradient", { id: "dotNeuralHalo" }, h("stop", { offset: "0%", stopColor: "#3affd3", stopOpacity: ".4" }), h("stop", { offset: "54%", stopColor: "#3bb7dc", stopOpacity: ".12" }), h("stop", { offset: "100%", stopColor: "#305abc", stopOpacity: "0" }))
    ),
    h("path", { d: "M60 5 C82 10 88 15 101 35 S112 70 99 88 S77 110 58 113 S23 104 13 82 S3 56 15 37 S38 8 60 5Z", fill: "url(#dotNeuralHalo)", className: "dotAura" }),
    h(
      "g",
      { className: "dotNeuralField" },
      h("g", { className: "dotCrossMesh" }, dotCrossLinks.map((d, i) => h("path", { d, key: i, className: "dotCrossLink" }))),
      dotNeuralPaths.map((f, i) => h(
        "g",
        { key: i, style: { "--dot-delay": f.delay + "s", "--dot-thread": f.color } },
        h("path", { d: f.path, className: "dotFilamentGlow" }),
        h("path", { d: f.path, className: "dotFilament" }),
        h("path", { d: f.branch, className: "dotDendrite" }),
        h("path", { d: f.path, pathLength: 100, className: "dotFilamentPulse" }),
        h("circle", { cx: f.x, cy: f.y, r: i % 4 === 0 ? 2 : 1.2, fill: f.color, className: "dotSynapse" }),
        h("circle", { cx: f.tx, cy: f.ty, r: 0.65, fill: f.color, opacity: 0.55 })
      )),
      h("circle", { cx: 60, cy: 60, r: 28, fill: "url(#dotNeuralCore)", className: "dotCoreLight" }),
      h("circle", { cx: 60, cy: 60, r: 4.7, fill: "#fafefc", className: "dotCoreSpark" })
    )
  );
}
function DotCoordinatorNode({ target, taskId, planId, links = [], streams, streamEpochs, linkageUnavailable = false, openCard }) {
  const clickable = !!target && typeof openCard === "function";
  const count = links.length || 1;
  const linkedCount = links.filter((x) => x.target).length;
  const partial = linkedCount > 0 && linkedCount < count;
  const independent = links.length > 0 && links.every((x) => !x.taskId && !x.planId);
  const details = ["Dot \xB7 \u041B\u0438\u0447\u043D\u044B\u0439 \u043F\u043E\u043C\u043E\u0449\u043D\u0438\u043A \xB7 \u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442", count > 1 ? "\u041F\u0430\u0440\u0430\u043B\u043B\u0435\u043B\u044C\u043D\u044B\u0435 \u043F\u043E\u0442\u043E\u043A\u0438: " + count : null, ...linkageUnavailable ? ["\u0421\u0432\u044F\u0437\u044C \u0441 \u043A\u0430\u0440\u0442\u043E\u0447\u043A\u0430\u043C\u0438 \u043D\u0435 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0430"] : count > 1 ? links.map((x) => x.taskId || x.planId || "\u041E\u0442\u0434\u0435\u043B\u044C\u043D\u0430\u044F \u0440\u0430\u0431\u043E\u0442\u0430") : [taskId, planId], clickable ? "\u041E\u0442\u043A\u0440\u044B\u0442\u044C \u043A\u0430\u0440\u0442\u043E\u0447\u043A\u0443 \u0437\u0430\u0434\u0430\u0447\u0438" : null].filter(Boolean).join(" \xB7 ");
  return h(
    "div",
    {
      className: "coreDotDock",
      "data-role-node": "dot-work",
      "data-placement": "above-coordinator",
      "data-role-target": clickable ? target.id : void 0,
      "data-dot-independent": independent ? "yes" : void 0,
      "data-dot-streams": streams?.join(","),
      "data-dot-stream-epochs": streamEpochs,
      "data-dot-stream-count": count
    },
    h(
      clickable ? "button" : "span",
      {
        className: "mapAgent coreDotOrb",
        type: clickable ? "button" : void 0,
        title: details,
        "aria-label": details,
        onClick: clickable ? () => openCard(target) : void 0,
        style: { "--orb-tone": "#93f0cd" }
      },
      h("span", { className: "agentPlasma dotLivingSphere", "aria-hidden": true }, h(DotNeuralArt)),
      h("span", { className: "agentCaption" }, h("strong", null, "Dot"), h("span", null, independent ? "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \xB7 \u043E\u0442\u0434\u0435\u043B\u044C\u043D\u043E" : linkageUnavailable ? "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \xB7 \u0431\u0435\u0437 \u0441\u0432\u044F\u0437\u0438 \u0441 \u043A\u0430\u0440\u0442\u043E\u0447\u043A\u0430\u043C\u0438" : partial ? "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \xB7 \u0441\u0432\u044F\u0437\u0430\u043D\u043E " + linkedCount + " \u0438\u0437 " + count : count > 1 ? "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \xB7 \u043F\u043E\u0442\u043E\u043A\u0438: " + count : "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442"))
    )
  );
}
function MapRoleNode({ role, label, placement, target, taskId, planId, client, openCard }) {
  const linked = placement === "task" && target;
  const clickable = linked && typeof openCard === "function";
  return h(
    "div",
    { className: "mapRoleDock", "data-placement": placement, "data-role-node": role, "data-role-target": linked ? target.id : void 0 },
    h(
      clickable ? "button" : "span",
      {
        className: "mapAgent mapRoleOrb",
        type: clickable ? "button" : void 0,
        onClick: clickable ? () => openCard(target) : void 0,
        title: [label, "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442", taskId, planId, client ? "\u041A\u043B\u0438\u0435\u043D\u0442: " + client : null].filter(Boolean).join(" \xB7 "),
        "aria-label": clickable ? label + " \xB7 \u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \xB7 \u043E\u0442\u043A\u0440\u044B\u0442\u044C " + target.id : void 0,
        style: { "--orb-tone": "#7cf1c9" }
      },
      h("span", { className: "agentPlasma", "aria-hidden": true }, h("i"), h("i"), h("i")),
      h("span", { className: "agentCaption" }, h("strong", null, label), h("span", null, "\u0420\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \xB7 " + (role === "dot-work" ? "\u043F\u043E\u043C\u043E\u0449\u043D\u0438\u043A" : "\u0430\u0433\u0435\u043D\u0442")))
    )
  );
}
function CoreRoleNodes({ rows = [] }) {
  return rows.length ? h(
    "div",
    { className: "mapCoreRoles", "aria-label": "\u041F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043D\u043D\u0430\u044F \u0440\u0430\u0431\u043E\u0442\u0430 \u0443 \u041A\u043E\u043E\u0440\u0434\u0438\u043D\u0430\u0442\u043E\u0440\u0430" },
    rows.map((r) => h(MapRoleNode, { ...r, key: roleKey(r) }))
  ) : null;
}
function TaskRoleNodes({ rows = [], openCard }) {
  return rows.length ? h(
    "div",
    { className: "mapTaskRoles", "aria-label": "\u041F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043D\u043D\u044B\u0435 \u0440\u043E\u043B\u0438 \u0437\u0430\u0434\u0430\u0447\u0438" },
    rows.map((r) => h(MapRoleNode, { ...r, key: roleKey(r), openCard }))
  ) : null;
}
function Coordination({ tasks, tasksLoading = false, openCard, readObservation }) {
  const [observation, setObservation] = React.useState(null);
  const [now, setNow] = React.useState(Date.now);
  const { data: roleData, tick: roleTick, status: roleStatus } = useRoleData(false);
  React.useEffect(() => {
    const stop = pollVisible(readObservation, (value) => {
      setObservation((previous) => value?.status === "ok" ? value : { ...previous, status: "unavailable" });
      setNow(Date.now());
    }, () => {
      setObservation((previous) => ({ ...previous, status: "unavailable" }));
      setNow(Date.now());
    });
    const clockTick = setInterval(() => {
      if (!document.hidden) setNow(Date.now());
    }, 1e3);
    return () => {
      stop();
      clearInterval(clockTick);
    };
  }, [readObservation]);
  const graph = React.useMemo(() => buildCoordination(tasks, observation, now), [tasks, observation, now]);
  const { working, owner, activePlans, ownerPlans, planInfo, groups, sourceFresh, tasksFresh } = React.useMemo(() => buildMapModel(tasks, graph), [tasks, graph]);
  const roleNow = Math.max(now, roleTick, Date.now()), motionReady = tasksFresh && completeMotionSnapshot(tasks);
  const knownTasks = [...items(tasks?.tasks?.items), ...items(tasks?.open_tasks?.items)];
  const { roles, observation: dotObservation, staleNotice, unconfirmedAt, lastDotTasks } = resolveDotObservation(roleData, roleNow, working, tasksFresh, motionReady, knownTasks);
  const dotEpochRegistry = React.useRef({ ids: /* @__PURE__ */ new Map(), next: 0 });
  const dotProjection = projectDotEpochs(dotEpochRegistry.current, roles.dot, dotObservation.proof);
  if (roles.dot && dotProjection.streams !== void 0) roles.dot.streamEpochs = dotProjection.streams;
  const coreRolesJson = JSON.stringify(roles.core);
  const dotJson = JSON.stringify(roles.dot);
  const rolePlansByTask = new Map(working.map((b) => [b.taskId, eligibleRolePlanIds(b, roles.byTask.get(b.taskId) || [], activePlans)]));
  const dotPlansByTask = new Map(working.map((b) => [b.taskId, eligibleRolePlanIds(b, (roles.dot?.links || []).filter((x) => x.target?.id === b.taskId), activePlans)]));
  const liveDotPlans = new Set([...dotPlansByTask.values()].flat()), liveRolePlans = new Set([...rolePlansByTask.values()].flat());
  const sides = [[], []], sizes = [0, 0];
  for (const g of groups) {
    const i = sizes[0] <= sizes[1] ? 0 : 1;
    sides[i].push(g);
    sizes[i] += Math.max(1, g.children.length);
  }
  const plan = (p) => {
    const info = planInfo.get(p.id);
    const dotPlan = liveDotPlans.has(p.id);
    const rolePlan = liveRolePlans.has(p.id);
    const livePlan = !!(dotPlan || rolePlan) && info?.state === "wait";
    return h(
      "button",
      { key: p.id, className: "mapPlan", "data-plan": p.id, "data-state": livePlan ? "active" : info?.state || "wait", "data-dot-plan": dotPlan ? "yes" : void 0, "data-role-plan": rolePlan ? "yes" : void 0, disabled: !p.path, onClick: () => openCard(p) },
      h("b", null, p.id),
      h("span", null, p.title || "\u041E\u0442\u043A\u0440\u044B\u0442\u044C \u043F\u043B\u0430\u043D"),
      h("span", { className: "mapNote" }, livePlan ? "\u0420\u0430\u0431\u043E\u0442\u0430 \u043D\u0430\u0431\u043B\u044E\u0434\u0430\u0435\u0442\u0441\u044F" + (dotPlan ? " \xB7 Dot" : "") : info?.label || "\u041E\u0436\u0438\u0434\u0430\u0435\u0442 \u0441\u043B\u0435\u0434\u0443\u044E\u0449\u0435\u0433\u043E \u0448\u0430\u0433\u0430")
    );
  };
  function agentOrb(r) {
    const label = agentLabel(r.event);
    return h(
      "span",
      { className: "mapAgent", "data-agent-state": r.status, key: r.key, style: { "--orb-tone": agentTone(r.event) } },
      h("span", { className: "agentPlasma", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
      h(
        "span",
        { className: "agentCaption" },
        h("strong", null, label),
        h("span", null, r.status === "stale" ? "\u041D\u0435\u0442 \u0441\u0432\u0435\u0436\u0435\u0433\u043E \u0441\u0438\u0433\u043D\u0430\u043B\u0430 \xB7 " + clock(r.event.observed_at) : r.status === "checking" ? "\u041F\u0440\u043E\u0432\u0435\u0440\u044F\u0435\u0442" : "\u0412\u044B\u043F\u043E\u043B\u043D\u044F\u0435\u0442"),
        r.status !== "stale" && r.event.requested_model && !r.event.confirmed_model && h("span", null, "\u0417\u0430\u043F\u0440\u043E\u0448\u0435\u043D\u0430 " + r.event.requested_model)
      )
    );
  }
  function card(b) {
    const t = b.task, w = t.wait;
    const activeRuns = [...b.agentRuns, ...b.faded];
    const linkedRoles = roles.byTask.get(b.taskId) || [];
    const dotTask = roles.dot?.links.some((x) => x.target?.id === b.taskId);
    const lastDot = lastDotTasks.get(b.taskId);
    const state = mapTaskState(b, graph, Boolean(linkedRoles.length || dotTask));
    const notes = state === "snapshot" ? "\u0421\u043D\u0438\u043C\u043E\u043A \u0443\u0441\u0442\u0430\u0440\u0435\u043B" : state === "wait" ? "\u25F7 \u0412 \u043E\u0436\u0438\u0434\u0430\u043D\u0438\u0438 \xB7 " + [w.reason, w.trigger, w.until].filter(Boolean).join(" \xB7 ") : state === "queued" ? "\u0412 \u043E\u0447\u0435\u0440\u0435\u0434\u0438" : state === "planning" ? "\u041F\u043B\u0430\u043D\u0438\u0440\u0443\u0435\u0442\u0441\u044F" : state === "blocked" ? "\u0417\u0430\u0431\u043B\u043E\u043A\u0438\u0440\u043E\u0432\u0430\u043D\u0430" : dotTask ? "Dot \u0440\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \u043D\u0430\u0434 \u0437\u0430\u0434\u0430\u0447\u0435\u0439" : state === "unknown" ? "\u0418\u0441\u0442\u043E\u0447\u043D\u0438\u043A \u0441\u043E\u0431\u044B\u0442\u0438\u0439 \u043D\u0435\u0434\u043E\u0441\u0442\u0443\u043F\u0435\u043D" : activeRuns.length || linkedRoles.length ? null : lastDot ? "\u0412 \u0440\u0430\u0431\u043E\u0442\u0435 \xB7 Dot, \u043F\u043E\u0441\u043B\u0435\u0434\u043D\u0435\u0435 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u0435 " + clock(lastDot) : b.runs.length ? BRANCH_LABEL[b.runs[0].status] || "\u041D\u0435\u0442 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043D\u043D\u043E\u0439 \u0440\u0430\u0431\u043E\u0442\u044B" : "\u0417\u0430\u043F\u0443\u0441\u043A \u043D\u0435 \u043D\u0430\u0431\u043B\u044E\u0434\u0430\u0435\u0442\u0441\u044F";
    return h(
      "div",
      { key: b.taskId, className: "mapNode", "data-id": b.taskId, "data-state": state, "data-dot-task": dotTask ? "yes" : void 0, "data-dot-last": !dotTask && lastDot ? "yes" : void 0, "data-provider-active": b.agentRuns.length ? "yes" : void 0, "data-dot-plans": (dotPlansByTask.get(b.taskId) || []).join(","), "data-role-task": linkedRoles.length ? "yes" : void 0, "data-role-plans": (rolePlansByTask.get(b.taskId) || []).join(","), "data-depth": b.agentRuns.length || linkedRoles.length || dotTask ? "near" : ["wait", "queued", "planning"].includes(state) ? "far" : "neutral", "data-plans": b.activePlanIds.join(",") },
      h(
        "button",
        { className: "ahpc-branch", disabled: !t.path, "data-status": state, onClick: () => openCard(t) },
        h("span", { className: "ahpc-branch-id" }, t.id),
        h("strong", null, t.title || t.id),
        notes && h("span", { className: "mapNote" }, notes)
      ),
      (activeRuns.length > 0 || linkedRoles.length > 0) && h(
        "div",
        { className: "mapAgents" + (linkedRoles.length ? " withRoles" : ""), "aria-label": linkedRoles.length ? "\u0418\u0441\u043F\u043E\u043B\u043D\u0438\u0442\u0435\u043B\u0438 \u0438 \u0440\u043E\u043B\u0438" : "\u0418\u0441\u043F\u043E\u043B\u043D\u0438\u0442\u0435\u043B\u0438" },
        h(TaskRoleNodes, { rows: linkedRoles, openCard }),
        activeRuns.map(agentOrb)
      )
    );
  }
  const side = (i) => h("div", { key: i, className: "mapSide side" + i }, sides[i].map((g) => h(
    "div",
    { key: g.id, className: "mapGroup" + (!g.plan ? " direct" : g.children.length ? "" : " planOnly") },
    g.plan && h("div", { className: "mapHub" }, plan(g.plan)),
    g.children.length > 0 && h("div", { className: "mapKids" }, g.children.map(card))
  )));
  const [expanded, setExpanded] = React.useState(false);
  const mapRef = React.useRef(null), ghostRef = React.useRef(null);
  const logical = new Map([
    ...working.map((b) => [b.taskId, { zone: "map", state: eventWait(b.task) ? "event-wait" : b.task.status }]),
    ...owner.map((b) => [b.taskId, { zone: "owner", state: b.task.status }]),
    ...activePlans.map((p) => [p.id, { zone: "map", state: p.effective || p.status }]),
    ...ownerPlans.map((p) => [p.id, { zone: "owner", state: p.status }])
  ]);
  const known = new Map([...items(tasks?.tasks?.items), ...items(tasks?.open_tasks?.items), ...items(tasks?.plans?.recent?.items)].filter((t) => TASK_ID.test(t?.id) || PLAN_ID.test(t?.id)).map((t) => [t.id, t.status]));
  useNodeLifecycle(mapRef, ghostRef, logical, known, tasksFresh && completeMotionSnapshot(tasks), tasks?.generated_at);
  const ownerRows = [...ownerPlans.map((p) => ({ card: p, kind: "\u041F\u043B\u0430\u043D", key: p.id })), ...owner.map((b) => ({ card: b.task, kind: b.task.status === "REVIEW" ? "\u041F\u0440\u0438\u0451\u043C\u043A\u0430" : "\u0421\u043E\u0433\u043B\u0430\u0441\u043E\u0432\u0430\u043D\u0438\u0435", key: b.taskId }))];
  const part = partitionPlanCards(tasks);
  const ownerBar = ownerRows.length || part.ownerTotal ? h(
    "section",
    { className: "mapOwner", "aria-label": "\u0416\u0434\u0443\u0442 \u0432\u0430\u0441" },
    h("h3", null, "\u0416\u0434\u0443\u0442 \u0432\u0430\u0441 \xB7 " + (part.ownerTotal + owner.length), h("small", null, "\u041F\u043B\u0430\u043D\u044B " + part.ownerTotal + " \xB7 \u0417\u0430\u0434\u0430\u0447\u0438 " + owner.length)),
    h(
      "div",
      { className: "ownerList" },
      ownerRows.slice(0, expanded ? ownerRows.length : Math.max(2, Math.min(ownerPlans.length, 3))).map((row) => {
        const t = row.card;
        return h(
          "div",
          { key: row.key, className: "mapNode", "data-owner-id": t.id },
          h(
            "button",
            { className: "ownerTask", title: t.title, disabled: !t.path, onClick: () => openCard(t) },
            h("span", null, t.id + " \xB7 " + row.kind),
            h("strong", null, t.title || t.id)
          )
        );
      }),
      ownerRows.length > Math.max(2, Math.min(ownerPlans.length, 3)) && h("button", { className: "ownerMore", "aria-expanded": expanded, onClick: () => setExpanded(!expanded) }, expanded ? "\u0421\u0432\u0435\u0440\u043D\u0443\u0442\u044C" : "\u0415\u0449\u0451 " + (ownerRows.length - Math.max(2, Math.min(ownerPlans.length, 3)))),
      part.ownerTotal > ownerPlans.length && h("span", { className: "mapNote" }, "\u0412 \u0441\u043D\u0438\u043C\u043A\u0435 \u043F\u043E\u043A\u0430\u0437\u0430\u043D\u044B \u043D\u0435 \u0432\u0441\u0435 \u043F\u043B\u0430\u043D\u044B")
    )
  ) : null;
  const any = groups.length > 0;
  const idle = motionReady && !any && !ownerBar && !roles.dot && !roles.core.length && !unconfirmedAt;
  return h(
    "div",
    { className: "ahpc mapped", ref: mapRef },
    h("style", null, CSS + MAPCSS),
    h(
      "div",
      { className: "mapViewport" },
      ownerBar,
      h("div", { className: "ahpc-scene mapScene" + (!sizes[1] ? " mono" : "") + (any ? "" : " empty"), "data-idle": idle ? "yes" : void 0, "data-motion-ready": motionReady ? "yes" : "no", "data-dot-observation": dotObservation.state, "data-dot-proof": dotProjection.proof }, side(0), h(Core, { large: idle, roleNodesJson: coreRolesJson, dotJson, dotState: dotObservation.state, dotEpoch: dotObservation.epoch, dotProofJson: JSON.stringify(dotObservation.proof || null), dotUnconfirmedAt: unconfirmedAt, dotUnconfirmedTasks: lastDotTasks.size, openCard, energized: working.some((b) => b.agentRuns.length || roles.byTask.has(b.taskId) || roles.dot?.links.some((x) => x.target?.id === b.taskId)) }), side(1))
    ),
    h(
      "div",
      { className: "coreNotices", role: "status" },
      !tasksFresh && h("span", null, tasksLoading ? "\u0417\u0430\u0433\u0440\u0443\u0437\u043A\u0430 \u0437\u0430\u0434\u0430\u0447\u2026" : "\u0421\u043D\u0438\u043C\u043E\u043A \u0437\u0430\u0434\u0430\u0447 \u043D\u0435\u0434\u043E\u0441\u0442\u0443\u043F\u0435\u043D \u0438\u043B\u0438 \u0443\u0441\u0442\u0430\u0440\u0435\u043B"),
      !sourceFresh && h("span", null, observation === null ? "\u0417\u0430\u0433\u0440\u0443\u0437\u043A\u0430 \u0441\u043E\u0431\u044B\u0442\u0438\u0439\u2026" : "\u0418\u0441\u0442\u043E\u0447\u043D\u0438\u043A \u0441\u043E\u0431\u044B\u0442\u0438\u0439 \u043D\u0435\u0434\u043E\u0441\u0442\u0443\u043F\u0435\u043D"),
      roleStatus === "unavailable" && h("span", null, "\u0421\u0438\u0433\u043D\u0430\u043B\u044B \u0430\u0433\u0435\u043D\u0442\u043E\u0432 \u043D\u0435\u0434\u043E\u0441\u0442\u0443\u043F\u043D\u044B"),
      tasksFresh && !completePlanSnapshot(tasks) && h("span", null, "\u0412 \u0441\u043D\u0438\u043C\u043A\u0435 \u043F\u043E\u043A\u0430\u0437\u0430\u043D\u044B \u043D\u0435 \u0432\u0441\u0435 \u043F\u043B\u0430\u043D\u044B"),
      observation?.truncated && h("span", null, "\u0427\u0430\u0441\u0442\u044C \u0441\u043E\u0431\u044B\u0442\u0438\u0439 \u043D\u0435 \u043F\u043E\u043A\u0430\u0437\u0430\u043D\u0430"),
      staleNotice && roles.dot && h("span", null, "\u0414\u0440\u0443\u0433\u0438\u0435 \u0437\u0430\u0434\u0430\u0447\u0438 Dot \xB7 \u043F\u043E\u0441\u043B\u0435\u0434\u043D\u0435\u0435 \u043F\u043E\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043D\u0438\u0435 " + clock(staleNotice.at))
    ),
    h("div", { className: "mapTransitionLayer", ref: ghostRef, "aria-hidden": "true" })
  );
}
var MAPCSS = ` .ahpc.mapped{display:flex;flex-direction:column;flex:1 1 0;height:100%;min-height:0;min-width:0;overflow:hidden;position:relative;padding:clamp(9px,1.4vw,20px)}
 .coreNotices{display:flex;flex-wrap:wrap;gap:4px 14px;color:#bfcad9;font-size:12px}
 .coreNotices:not(:empty){padding-top:6px}
 .mapViewport{display:flex;flex-direction:column;flex:1 1 0;min-height:0;min-width:0;overflow:auto;scrollbar-gutter:stable;border:1px solid #21415a;border-radius:14px;background:#0b1526;padding:0;overscroll-behavior:contain}
 .mapped .mapViewport>.mapOwner{flex:0 0 auto;padding:0 12px}
 .mapped .mapViewport>.mapScene{flex:1 0 auto;min-height:0;border:0;border-radius:0;overflow:hidden;align-content:center}
 .mapped .mapScene{display:grid!important;grid-template-columns:minmax(0,1fr) 25% minmax(0,1fr)!important;grid-template-rows:auto!important;align-items:center;gap:3%;padding:20px 16px;min-height:300px}
.mapped .mapScene.mono{grid-template-columns:minmax(0,1fr) 25% minmax(0,1fr)!important;gap:3%}
.mapped .mono .side1,.mapped .empty .mapSide{display:none}
.mapped .mapScene.empty{display:flex!important;justify-content:center;min-height:215px}
.mapped .empty .ahpc-core{max-width:270px}
.mapped .mapScene.empty:has(.ahpc-core-large){padding-inline:12px}
.mapped .mapScene.empty .ahpc-core-large{width:min(100%,540px,68vh);max-width:none}
.mapped .mapScene .ahpc-core{grid-column:2;grid-row:auto;min-width:0}
.mapSide,.mapGroup,.mapHub,.mapKids,.mapGrid{min-width:0;display:grid;gap:12px}
.mapGroup{align-items:center;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);column-gap:10%;--strand:#71e4ff}
.side1 .mapGroup{grid-template-columns:minmax(0,1fr) minmax(0,1.55fr);--strand:#b0b4ff}
.side0 .mapHub{grid-column:2;grid-row:1}
.side0 .mapKids{grid-column:1;grid-row:1}
.mapScene .mapGroup.direct{grid-template-columns:minmax(0,1fr);width:78%}
.side1 .direct{justify-self:end}
.mapNode,.mapHub{min-width:0;position:relative}
.mapped .mapNode .ahpc-branch,.mapped .mapPlan{display:grid;gap:5px;width:100%;padding:12px 15px;min-width:0;border-radius:16px;text-align:left;overflow-wrap:anywhere;white-space:normal}
.mapped .mapPlan{background:linear-gradient(125deg,#16394c,#121c32);color:#f2f8ff;border:1px solid var(--strand,#78bddd);font:500 13px/1.4 system-ui;cursor:pointer;box-shadow:0 0 15px #58bff017}
.mapPlan b{color:var(--strand,#a6edff)}
.mapNote,.mapped .mapRun{font:12px/1.4 system-ui;color:#bed4e6}
.mapped .mapRun{display:block;text-align:left;background:#132942;border:1px solid #365572;border-radius:10px;padding:5px 9px;width:100%;overflow-wrap:anywhere;margin-top:3px}
.mapped .mapRun:hover,.mapped .mapPlan:hover{border-color:white;color:white}
.mapped .mapNode[data-state=wait] .ahpc-branch{background:#242341;border-color:#9684db;--tone:#cfbfff}
.mapped .mapNode[data-state=wait] .mapNote{color:#e2d9ff}
.mapped .mapNode[data-depth=near] .mapNote{color:#8fffd8}

.mapped .mapOwner,.ownerList,.mapOwner .mapNode{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.mapped .mapOwner{margin:8px 0 12px;gap:14px}
.mapped .mapOwner h3{font:600 13px system-ui;color:#efc87e;margin:0}
.mapOwner h3::before{content:"";display:inline-block;background:#ffc464;border-radius:50%;width:6px;height:6px;margin:0 8px 2px 0}
.ownerList{flex:1 1 400px}
.mapOwner .mapNode{width:min(100%,258px);border:1px solid #a17b414f;border-left:2px solid #d7a758;border-radius:9px;padding:0 8px 0 0;background:#ffffff04;max-width:100%;gap:3px}
.mapped .mapOwner button{font:500 12px/1.35 system-ui;border:0;border-radius:7px;color:#e7edf7;background:transparent;cursor:pointer;padding:6px 8px}
.mapped .mapOwner button:hover{background:#fff1}
.mapOwner .ownerTask{display:grid;text-align:left;min-width:0;max-width:300px;flex:1 1 140px}
.ownerTask span{color:#efc87e}
.ownerTask strong{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mapped .mapOwner .ownerPlan{color:#b8cce7;padding:5px 4px;text-decoration:underline;text-underline-offset:3px}
.mapped .mapOwner .ownerMore{color:#ffd48c;border:1px solid #ad854757}
@media(max-width:680px){.mapped .mapOwner{gap:6px}.mapOwner .mapNode{width:min(100%,240px)}.ownerList{gap:5px}}
.mapTech h3{font-size:16px;margin:0 0 10px}
.mapGrid{grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr))}
.mapped .mapOwner .ahpc-branch{background:#382e1a;border-color:#d8aa4b;--tone:#ffdf83}
.mapped .mapGrid .mapPlan{display:block;padding:6px 10px;margin-top:4px;background:transparent;border:0}
.mapGrid .mapPlan b{margin-right:6px}
.mapped .ahpc-detail{margin-top:10px}
.mapped .mapScene>.threads{z-index:0}.mapped .mapScene>.mapSide{position:relative;z-index:2}.mapped .mapScene>.ahpc-core{z-index:1}
/* A restrained depth cue, never blur text. Individual scale composes with FLIP transform. */
.mapped .mapScene .mapNode,.mapped .mapScene .mapPlan{scale:1;transition:scale 680ms cubic-bezier(.2,.7,.2,1)}
.mapped .mapScene .mapNode[data-depth=near],.mapped .mapScene .mapPlan:is([data-state=active],[data-dot-plan=yes],[data-role-plan=yes]){scale:1.045;z-index:3}
.mapped .mapScene .mapNode[data-depth=far],.mapped .mapScene .mapPlan:is([data-state=wait],[data-state=event-wait]):not([data-dot-plan=yes],[data-role-plan=yes]){scale:.865;z-index:1}
.mapped .mapScene .mapNode[data-depth=near] .ahpc-branch,.mapped .mapScene .mapPlan:is([data-state=active],[data-dot-plan=yes],[data-role-plan=yes]){box-shadow:0 16px 32px #010914d0,0 0 27px #5edfff38,inset 0 1px 0 #baf4ff40}
.mapped .mapScene .mapNode[data-depth=far] .ahpc-branch,.mapped .mapScene .mapPlan:is([data-state=wait],[data-state=event-wait]):not([data-dot-plan=yes],[data-role-plan=yes]){box-shadow:0 3px 9px #01091455,inset 0 1px 0 #abb8fd10}
 .mapped .mapScene :is(.mapNode[data-depth=far],.mapPlan:is([data-state=wait],[data-state=event-wait])):is(:hover,:focus-within,:focus-visible){scale:1.045;z-index:8;box-shadow:0 14px 32px #010914bd}
 @media(max-width:1050px),(hover:none){.mapped .mapScene .mapNode,.mapped .mapScene .mapPlan{scale:1!important}}
 .mapped .mapScene .mapNode[data-depth=near] .ahpc-branch::after{content:"";pointer-events:none;position:absolute;top:20%;height:60%;width:7px;right:-2px;background:radial-gradient(ellipse,#a5feffb0,transparent 72%);animation:target-energy 2.4s ease-in-out infinite}
.mapped .mapScene .side1 .mapNode[data-depth=near] .ahpc-branch::after{right:auto;left:-2px}
@keyframes target-energy{0%,72%,100%{opacity:.20}44%{opacity:.84}}
.map-motion-paused .mapNode[data-depth=near] .ahpc-branch::after{animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){.mapNode[data-depth=near] .ahpc-branch::after{animation:none!important}}
.mapped .mapScene[data-motion-ready=no] .mapNode,.mapped .mapScene[data-motion-ready=no] .mapPlan{transition:none!important}
.mapped .mapScene[data-motion-ready=no] .mapNode[data-depth=near] .ahpc-branch::after,.mapped .mapScene[data-motion-ready=no]:not([data-dot-observation=active]) .ahpc-core-energized::before{animation:none!important}
 .dotStaleNotice{color:#bfcad9;font-weight:400;overflow-wrap:anywhere}
@media(prefers-reduced-motion:reduce){.mapped .mapScene .mapNode,.mapped .mapScene .mapPlan{transition:none!important}}
.mapped .mapTech{padding:15px}
.mapped .mapScene .mapNode[data-state=snapshot]{opacity:.8}
.mapGroup.planOnly{grid-template-columns:minmax(0,1fr);width:78%;justify-self:end}
.side1 .mapGroup.planOnly{justify-self:start}
.mapGroup.planOnly .mapHub{grid-column:1;grid-row:1}
.mapped .mapPlan[data-state=event-wait]{border-color:#9877db;background:linear-gradient(125deg,#342b50,#171e32)}
.mapped .mapPlan[data-state=wait]{border-color:#736d9e;background:linear-gradient(125deg,#222940,#151e30)}
.mapped .mapPlan .mapNote{font-size:11px;font-weight:400;color:#b3bdd0}
.mapped .mapOwner h3 small{display:block;font:400 11px/1.45 system-ui;color:#bdb6a5;margin-left:14px}
.mapAgents{display:flex;gap:7px;flex-wrap:wrap;padding:4px 0 0 13px;min-width:0;position:relative}
.mapAgent{display:flex;align-items:center;gap:7px;position:relative;border:1px solid color-mix(in srgb,var(--orb-tone) 25%,#28405c);background:#0e1b2b;border-radius:20px;padding:4px 8px 4px 4px;max-width:100%}
.mapAgents:before{content:"";position:absolute;left:15px;top:0;width:1px;height:5px;background:#7fb4d0}
.mapAgents.withRoles{padding-top:13px}
.mapAgents.withRoles:before{display:none}
.mapTaskRoles,.mapCoreRoles{display:flex;position:relative;flex-wrap:wrap;gap:7px;min-width:0;max-width:100%}
.mapTaskRoles{flex-basis:100%;align-items:center}
.mapTaskRoles::before,.mapCoreRoles::before{content:"";position:absolute;left:18px;top:-13px;width:1px;height:13px;background:#7cf1c9;pointer-events:none}
.mapRoleDock{display:inline-flex;min-width:0;max-width:100%}
.mapRoleOrb{font:inherit;color:inherit;text-align:left;max-width:100%;pointer-events:auto}
.mapRoleOrb:focus-visible{outline:2px solid #7cf1c9;outline-offset:2px}
.mapCoreRoles{margin-top:13px;justify-content:center;justify-self:center;pointer-events:none;width:100%}
.mapCoreRoles::before{left:50%}
.mapCoreRoles .mapRoleOrb{pointer-events:none}
 .mapped .ahpc-core{grid-template-rows:auto auto auto auto;row-gap:0;isolation:isolate}
 .coreDotSlot{grid-row:1;grid-column:1;position:relative;justify-self:stretch;display:grid;justify-items:center;align-items:start;height:0;min-width:0;pointer-events:none;z-index:3;transition:height 320ms ease}
 .coreDotSlot[data-live=yes]{height:auto;min-height:178px;padding-bottom:9px}.coreDotSlot.dotReturning{height:178px}
 .coreDotSlot[data-live=yes]{transition:none}
 .coreDotSlot[data-unconfirmed=yes]{height:auto;min-height:178px;padding-bottom:9px;pointer-events:auto}
 .dotUnconfirmed{display:grid;justify-items:center;align-items:center;color:#ccece9;font-size:11px;line-height:1.3;gap:1px;pointer-events:auto;text-align:center}
 .dotUnconfirmed strong{grid-row:1;font-size:14px;font-weight:650;letter-spacing:.10em;color:#e8fff8;text-shadow:0 0 9px #83fff18f}.dotUnconfirmed>span:nth-child(3){grid-row:2}.dotUnconfirmed>span:nth-child(4){grid-row:3}.dotUnconfirmedArt{grid-row:4;display:block;width:clamp(90px,10vw,132px);height:clamp(90px,10vw,132px);opacity:1;filter:drop-shadow(0 0 6px #77f3e675)}.dotUnconfirmedArt svg.dotNeuralArt{display:block;width:100%;height:100%}.dotUnconfirmedArt svg *{animation:none!important}.dotUnconfirmedArt .dotFilamentPulse{opacity:0!important}.coreDotSlot[data-unconfirmed=yes] .dotReturnGhost{display:none!important}
 .mapScene[data-dot-observation=unknown] .coreDotSlot{transition:none}
 .coreDotSlot>.coreDotDock{position:relative;z-index:3;pointer-events:auto;max-width:100%}
 .coreDotDock .coreDotOrb{display:grid;justify-items:center;gap:4px;padding:1px 9px 3px;min-width:0;max-width:100%;background:none;border:0;box-shadow:none;text-align:center;pointer-events:auto}
 .coreDotDock .coreDotOrb:hover{background:none;box-shadow:none}
 .coreDotDock .dotLivingSphere{--dot-size:clamp(90px,10vw,132px);position:relative;isolation:isolate;display:block;width:var(--dot-size);height:var(--dot-size);flex:none;overflow:visible;border:0;border-radius:0;background:none;box-shadow:none;animation:none}
 .coreDotDock svg.dotNeuralArt{width:100%;height:100%;overflow:visible;display:block;filter:drop-shadow(0 0 6px #77f3e675)}
 .dotNeuralArt .dotAura{transform-origin:60px 60px;animation:dot-aura 4.4s ease-in-out infinite}
 .dotNeuralField{transform-origin:60px 60px;animation:dot-field-breathe 5.6s ease-in-out infinite}
 .dotFilamentGlow,.dotFilament,.dotDendrite,.dotFilamentPulse{fill:none;stroke:var(--dot-thread);stroke-linecap:round;stroke-linejoin:round}
 .dotCrossLink{fill:none;stroke:#8bcdf1;stroke-width:.47;opacity:.31;stroke-linecap:round}.dotCrossMesh{animation:dot-field-breathe 7.2s ease-in-out infinite;transform-origin:60px 60px}
 .dotFilamentGlow{stroke-width:3.8;opacity:.19}
 .dotFilament{stroke-width:.86;opacity:.76}
 .dotDendrite{stroke-width:.66;opacity:.74}
 .dotFilamentPulse{stroke-width:2.0;stroke-dasharray:12 88;stroke-dashoffset:100;animation:dot-neural-travel 3.0s var(--dot-delay) linear infinite;filter:drop-shadow(0 0 2px #d7fff9)}
 .dotSynapse{animation:dot-synapse 3s var(--dot-delay) ease-in-out infinite;transform-box:fill-box;transform-origin:center}
 .dotCoreLight,.dotCoreSpark{transform-origin:60px 60px;animation:dot-core-intent 2.7s ease-in-out infinite}
 .coreDotOrb .agentCaption{grid-row:1;display:grid;gap:1px;max-width:100%;text-align:center}.coreDotDock .dotLivingSphere{grid-row:2}
 .coreDotOrb .agentCaption strong{color:#e4fff8;letter-spacing:.15em;font-size:15px;line-height:1.1;text-shadow:0 0 12px #80f5d888}
 .coreDotOrb .agentCaption span{color:#bde7e3;font-size:11px;line-height:1.15;white-space:normal;overflow-wrap:anywhere}
 @keyframes dot-aura{0%,100%{transform:scale(.93,.98);opacity:.68}50%{transform:scale(1.11,.96);opacity:.93}}
 @keyframes dot-field-breathe{0%,100%{transform:scale(.96,.98)}48%{transform:scale(1.045,.95)}72%{transform:scale(.99,1.04)}}
 @keyframes dot-neural-travel{0%{stroke-dashoffset:100;opacity:.28}25%{opacity:1}85%{opacity:.88}100%{stroke-dashoffset:0;opacity:.15}}
 @keyframes dot-synapse{0%,58%,100%{opacity:.55;transform:scale(.9)}37%{opacity:1;transform:scale(1.5)}}
 @keyframes dot-core-intent{0%,100%{transform:scale(.93);opacity:.85}44%{transform:scale(1.13);opacity:1}63%{transform:scale(1.02);opacity:.95}}
 .map-motion-paused .dotNeuralArt *{animation-play-state:paused!important}
 @media(prefers-reduced-motion:reduce){.dotNeuralArt *{animation:none!important}.dotFilamentPulse{stroke-dashoffset:37;opacity:.7}}
 @media(max-width:680px){.coreDotSlot[data-live=yes],.coreDotSlot[data-unconfirmed=yes]{min-height:142px}.coreDotSlot.dotReturning{height:142px}.coreDotDock .dotLivingSphere{--dot-size:92px}.dotUnconfirmedArt{width:92px;height:92px}}
 .coreDotDock button:focus-visible{outline:2px solid #93f0cd;outline-offset:2px}
 .mapped .ahpc-core>svg,.mapped .ahpc-core>canvas{grid-row:2;grid-column:1;position:relative;z-index:1}
 .mapped .ahpc-core>.ahpc-core-label{grid-row:3;grid-column:1}
  .mapped .ahpc-core>.aihub-brand{color:#d8f8ff;background:linear-gradient(100deg,#a3dbff 0%,#f1f8ff 42%,#c3b7ff 100%);background-clip:text;-webkit-background-clip:text;-webkit-text-fill-color:transparent;font-weight:750;font-size:clamp(19px,2.25vw,30px);letter-spacing:.105em;line-height:1.2;text-shadow:none;filter:drop-shadow(0 0 8px #93c4ff75);white-space:nowrap}
  @media(max-width:680px){.mapped .ahpc-core>.aihub-brand{font-size:20px}}
 .mapped .ahpc-core>.mapCoreRoles{grid-row:4;grid-column:1}
 .mapped .ahpc-core-energized::before{content:"";grid-row:2;grid-column:1;align-self:center;justify-self:center;z-index:0;width:88%;aspect-ratio:1;border-radius:50%;background:radial-gradient(circle,#c5ffe1 0,#6de2ff40 28%,transparent 70%);opacity:.36;pointer-events:none;animation:dot-core-breathe 2.4s ease-in-out infinite}
 .dotBirthParticles{position:absolute;top:18px;left:50%;width:1px;height:1px;pointer-events:none;opacity:0;animation:dot-birth-glow 700ms ease both}
 .dotBirthParticles i,.dotReturnGhost i{position:absolute;left:50%;top:50%;height:3px;width:3px;border-radius:50%;background:#caffeb;box-shadow:0 0 9px 2px #8fffd4;pointer-events:none}
 .dotBorn .coreDotOrb{transform-origin:50% 70%;animation:dot-orb-birth 700ms cubic-bezier(.18,.7,.26,1) both}
 .dotBorn.dotBornAlt .coreDotOrb{animation-name:dot-orb-birth-alt}
 .dotBirthParticles i{animation:dot-birth-particle 660ms ease-out both}
 .dotReturnGhost{position:absolute;top:23px;left:calc(50% - 55px);width:110px;height:110px;background:none;border:0;box-shadow:none;pointer-events:none;animation:dot-return 850ms 360ms cubic-bezier(.38,.12,.72,.9) both}
 .dotReturnGhost svg.dotNeuralArt{display:block;width:100%;height:100%;filter:drop-shadow(0 0 6px #77f3e675)}
 .dotReturnGhost svg.dotNeuralArt *{animation:none!important}.dotReturnGhost .dotFilamentPulse{opacity:.65;stroke-dashoffset:24}
 @media(max-width:680px){.dotReturnGhost{width:92px;height:92px;left:calc(50% - 46px)}}
 .dotReturnGhost i{animation:dot-return-particle 700ms 360ms ease-in both}
  .dotSelfGhost{animation-name:dot-self-fade;animation-delay:0ms}.dotSelfGhost i{animation-name:dot-self-particle;animation-delay:0ms}
  @keyframes dot-self-fade{0%{opacity:1;transform:scale(1)}100%{opacity:0;transform:scale(.45)}}
  @keyframes dot-self-particle{0%{opacity:.8;transform:translate(0,0)}100%{opacity:0;transform:translate(var(--dx),var(--dy)) scale(.1)}}
 @keyframes dot-orb-birth{0%{opacity:0;transform:translateY(19px) scale(.34);filter:blur(5px)}34%{opacity:.8;filter:blur(1px)}100%{opacity:1;transform:none;filter:none}}
 @keyframes dot-orb-birth-alt{0%{opacity:0;transform:translateY(19px) scale(.34);filter:blur(5px)}34%{opacity:.8;filter:blur(1px)}100%{opacity:1;transform:none;filter:none}}
 @keyframes dot-birth-glow{0%{opacity:0}20%{opacity:.86}100%{opacity:0}}
 @keyframes dot-birth-particle{0%{transform:translate(var(--dx),var(--dy)) scale(.5)}100%{transform:translate(0,0) scale(.15);opacity:0}}
 @keyframes dot-return{0%{opacity:1;transform:scale(1)}30%{opacity:.65}100%{opacity:0;transform:translateY(54px) scale(.12);filter:blur(3px)}}
 @keyframes dot-return-particle{0%{opacity:.8;transform:translate(0,0)}100%{opacity:0;transform:translate(var(--dx),calc(var(--dy) + 36px)) scale(.1)}}
 @media(prefers-reduced-motion:reduce){.coreDotSlot,.coreDotSlot *{animation:none!important;transition:none!important}.dotReturnGhost{display:none}}
 @keyframes dot-core-breathe{45%{opacity:.68;scale:1.07}}
.map-motion-paused .ahpc-core-energized::before{animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){.ahpc-core-energized::before{animation:none!important}}
.mapped [data-agent-state=stale] .agentPlasma,.mapped [data-agent-state=stale] .agentPlasma i{animation:none!important;transition:none!important}
.mapped [data-agent-state=stale] .agentPlasma{filter:grayscale(.8);opacity:.52}
.agentPlasma{position:relative;display:block;flex:none;width:27px;height:27px;border-radius:50%;overflow:hidden;background:radial-gradient(circle at 45% 40%,#fff 0,var(--orb-tone) 18%,#0a192d 65%);box-shadow:0 0 8px color-mix(in srgb,var(--orb-tone) 55%,transparent);animation:agent-breathe 2.6s ease-in-out infinite}
.agentPlasma i{position:absolute;inset:2px;border:1px solid var(--orb-tone);border-radius:45% 55% 65% 35%;animation:agent-spin 3.7s linear infinite}
.agentPlasma i:nth-child(2){inset:5px;animation-direction:reverse}
.agentPlasma i:nth-child(3){inset:1px 7px;animation-duration:2s}
.agentCaption{display:grid;min-width:0;color:#c2d6e4;font:11px/1.3 system-ui;overflow-wrap:anywhere}
.agentCaption strong{color:var(--orb-tone);font-weight:650}
@keyframes agent-spin{to{transform:rotate(360deg)}} @keyframes agent-breathe{50%{filter:brightness(1.3)}}
@media(prefers-reduced-motion:reduce){.agentPlasma,.agentPlasma i{animation:none}}
@media(max-width:1050px){.mapGroup.planOnly{width:100%}}

/* Discrete lifecycle only. Motion is decorative, not execution evidence. */
.ahpc.mapped{position:relative}
.mapTransitionLayer{position:absolute;inset:0;pointer-events:none;overflow:hidden;z-index:5}
 .ahpc.mapped{--card-neural-lattice:url('data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20160%2080%22%20preserveAspectRatio%3D%22none%22%3E%3Cdefs%3E%3CradialGradient%20id%3D%22a%22%3E%3Cstop%20stop-color%3D%22%23fff%22%2F%3E%3Cstop%20offset%3D%22.3%22%20stop-color%3D%22%23a8fff7%22%2F%3E%3Cstop%20offset%3D%221%22%20stop-color%3D%22%2373c8fd%22%20stop-opacity%3D%220%22%2F%3E%3C%2FradialGradient%3E%3C%2Fdefs%3E%3Ccircle%20cx%3D%22127.1%22%20cy%3D%2254.3%22%20r%3D%225.7%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%22127.1%22%20cy%3D%2254.3%22%20r%3D%221.7%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.84%22%2F%3E%3Ccircle%20cx%3D%22107.9%22%20cy%3D%2251.8%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%22106.6%22%20cy%3D%2239.5%22%20r%3D%220.8%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.79%22%2F%3E%3Ccircle%20cx%3D%2225.0%22%20cy%3D%2249.7%22%20r%3D%221.9%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.77%22%2F%3E%3Ccircle%20cx%3D%22146.5%22%20cy%3D%2251.5%22%20r%3D%221.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.60%22%2F%3E%3Ccircle%20cx%3D%2290.9%22%20cy%3D%2250.5%22%20r%3D%221.4%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.79%22%2F%3E%3Ccircle%20cx%3D%2274.1%22%20cy%3D%2237.4%22%20r%3D%221.4%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.68%22%2F%3E%3Ccircle%20cx%3D%2225.9%22%20cy%3D%2238.9%22%20r%3D%222.5%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2225.9%22%20cy%3D%2238.9%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.96%22%2F%3E%3Ccircle%20cx%3D%2214.7%22%20cy%3D%2226.2%22%20r%3D%220.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.80%22%2F%3E%3Ccircle%20cx%3D%2299.9%22%20cy%3D%2226.0%22%20r%3D%220.8%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.58%22%2F%3E%3Ccircle%20cx%3D%22123.4%22%20cy%3D%2235.0%22%20r%3D%220.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%2221.2%22%20cy%3D%2265.8%22%20r%3D%220.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.91%22%2F%3E%3Ccircle%20cx%3D%2221.7%22%20cy%3D%2216.3%22%20r%3D%221.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.75%22%2F%3E%3Ccircle%20cx%3D%2270.2%22%20cy%3D%2231.0%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.46%22%2F%3E%3Ccircle%20cx%3D%22127.5%22%20cy%3D%2220.8%22%20r%3D%226.0%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%22127.5%22%20cy%3D%2220.8%22%20r%3D%221.8%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.68%22%2F%3E%3Ccircle%20cx%3D%22110.2%22%20cy%3D%2237.8%22%20r%3D%221.0%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.50%22%2F%3E%3Ccircle%20cx%3D%2247.6%22%20cy%3D%2267.3%22%20r%3D%220.7%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.83%22%2F%3E%3Ccircle%20cx%3D%22109.7%22%20cy%3D%2230.1%22%20r%3D%221.2%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.57%22%2F%3E%3Ccircle%20cx%3D%22126.2%22%20cy%3D%2249.0%22%20r%3D%220.8%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.67%22%2F%3E%3Ccircle%20cx%3D%22108.8%22%20cy%3D%2250.5%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.65%22%2F%3E%3Ccircle%20cx%3D%2272.4%22%20cy%3D%2236.6%22%20r%3D%222.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.64%22%2F%3E%3Ccircle%20cx%3D%2210.7%22%20cy%3D%2214.1%22%20r%3D%223.7%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2210.7%22%20cy%3D%2214.1%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.93%22%2F%3E%3Ccircle%20cx%3D%22117.2%22%20cy%3D%2228.5%22%20r%3D%221.3%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.47%22%2F%3E%3Ccircle%20cx%3D%2274.4%22%20cy%3D%2211.7%22%20r%3D%221.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.71%22%2F%3E%3Ccircle%20cx%3D%22140.9%22%20cy%3D%2237.2%22%20r%3D%220.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.61%22%2F%3E%3Ccircle%20cx%3D%22131.5%22%20cy%3D%2227.9%22%20r%3D%221.4%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.69%22%2F%3E%3Ccircle%20cx%3D%2280.2%22%20cy%3D%2257.7%22%20r%3D%220.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.49%22%2F%3E%3Ccircle%20cx%3D%2298.0%22%20cy%3D%2245.6%22%20r%3D%221.6%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.48%22%2F%3E%3Ccircle%20cx%3D%2285.2%22%20cy%3D%2264.8%22%20r%3D%223.3%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2285.2%22%20cy%3D%2264.8%22%20r%3D%221.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.85%22%2F%3E%3Ccircle%20cx%3D%22143.9%22%20cy%3D%2243.2%22%20r%3D%221.5%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.98%22%2F%3E%3Ccircle%20cx%3D%22115.3%22%20cy%3D%2231.6%22%20r%3D%221.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.76%22%2F%3E%3Ccircle%20cx%3D%2260.9%22%20cy%3D%2236.6%22%20r%3D%221.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.79%22%2F%3E%3Ccircle%20cx%3D%2261.5%22%20cy%3D%2229.8%22%20r%3D%221.3%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.46%22%2F%3E%3Ccircle%20cx%3D%2243.3%22%20cy%3D%2244.0%22%20r%3D%221.1%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.56%22%2F%3E%3Ccircle%20cx%3D%2264.5%22%20cy%3D%228.3%22%20r%3D%221.3%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.98%22%2F%3E%3Ccircle%20cx%3D%2278.5%22%20cy%3D%2249.7%22%20r%3D%225.5%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2278.5%22%20cy%3D%2249.7%22%20r%3D%221.7%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%2296.8%22%20cy%3D%2257.4%22%20r%3D%221.9%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.66%22%2F%3E%3Ccircle%20cx%3D%2264.5%22%20cy%3D%2249.7%22%20r%3D%221.2%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.96%22%2F%3E%3Ccircle%20cx%3D%2275.6%22%20cy%3D%2229.3%22%20r%3D%221.5%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.61%22%2F%3E%3Ccircle%20cx%3D%22120.6%22%20cy%3D%2243.6%22%20r%3D%221.6%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.86%22%2F%3E%3Ccircle%20cx%3D%2245.9%22%20cy%3D%2225.4%22%20r%3D%221.2%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.74%22%2F%3E%3Ccircle%20cx%3D%22123.5%22%20cy%3D%2228.4%22%20r%3D%221.3%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.49%22%2F%3E%3Ccircle%20cx%3D%22117.3%22%20cy%3D%2265.2%22%20r%3D%224.9%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%22117.3%22%20cy%3D%2265.2%22%20r%3D%221.5%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.71%22%2F%3E%3Ccircle%20cx%3D%2223.8%22%20cy%3D%2229.2%22%20r%3D%221.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.59%22%2F%3E%3Ccircle%20cx%3D%2274.9%22%20cy%3D%2224.9%22%20r%3D%221.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.90%22%2F%3E%3Ccircle%20cx%3D%22137.8%22%20cy%3D%2248.3%22%20r%3D%221.8%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.73%22%2F%3E%3Ccircle%20cx%3D%2292.4%22%20cy%3D%2242.6%22%20r%3D%221.3%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.70%22%2F%3E%3Ccircle%20cx%3D%2230.7%22%20cy%3D%2252.4%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%221.00%22%2F%3E%3Ccircle%20cx%3D%2254.2%22%20cy%3D%2231.0%22%20r%3D%221.5%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.48%22%2F%3E%3Ccircle%20cx%3D%2286.3%22%20cy%3D%2253.7%22%20r%3D%222.3%22%20fill%3D%22url%28%23a%29%22%20opacity%3D%22.8%22%2F%3E%3Ccircle%20cx%3D%2286.3%22%20cy%3D%2253.7%22%20r%3D%220.7%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.92%22%2F%3E%3Ccircle%20cx%3D%2221.6%22%20cy%3D%2268.0%22%20r%3D%221.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.60%22%2F%3E%3Ccircle%20cx%3D%22142.2%22%20cy%3D%2215.4%22%20r%3D%220.8%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.96%22%2F%3E%3Ccircle%20cx%3D%22145.2%22%20cy%3D%2244.6%22%20r%3D%222.0%22%20fill%3D%22%23a1fff4%22%20opacity%3D%220.97%22%2F%3E%3Ccircle%20cx%3D%2299.4%22%20cy%3D%2223.3%22%20r%3D%221.6%22%20fill%3D%22%23d6c7ff%22%20opacity%3D%220.95%22%2F%3E%3Ccircle%20cx%3D%22121.3%22%20cy%3D%2263.3%22%20r%3D%221.9%22%20fill%3D%22%23eaf8ff%22%20opacity%3D%220.95%22%2F%3E%3Ccircle%20cx%3D%22126.8%22%20cy%3D%2265.5%22%20r%3D%221.6%22%20fill%3D%22%2380c8ff%22%20opacity%3D%220.79%22%2F%3E%3C%2Fsvg%3E')}
.mapArrive{transform-origin:var(--birth-ox,50%) var(--birth-oy,50%);animation:map-assemble 1150ms linear both;will-change:transform,opacity}
.mapHandoff{animation:map-handoff 850ms ease-out both}
.mapArrive::after,.mapHandoff::after{content:"";position:absolute;inset:0;border-radius:17px;pointer-events:none;z-index:3;box-shadow:inset 0 0 22px #91eaff24,0 0 19px #83defb32;animation:map-glow 1080ms ease-out both}
.mapDissolve{position:absolute;pointer-events:none;display:flex;align-items:center;padding:9px 12px;border-radius:16px;border:1px solid #72c5e5;background:linear-gradient(110deg,#15344b,#172233);color:#cbdef1;overflow:hidden;animation:map-dissolve 1260ms cubic-bezier(.42,0,.64,1) both}
 .mapDissolve.mapPull{animation:none;will-change:transform,opacity;isolation:isolate;overflow:visible;background:transparent;border-color:transparent;box-shadow:none}
 .mapDissolve.mapPull::before,.mapArrive[data-birth-edge]::before{content:"";position:absolute;inset:0;border-radius:15px;background-image:var(--card-neural-lattice);background-size:100% 100%;background-repeat:no-repeat;mix-blend-mode:screen;pointer-events:none;z-index:4;filter:drop-shadow(0 0 3px #8bfbfa)}
 .mapDissolve.mapPull[data-anchor-edge=right]::before,.mapArrive[data-birth-edge=right]::before{transform:scaleX(-1)}
 .mapDissolve.mapPull::before{animation:neuro-drain-grid 1260ms ease both}
 .mapDissolve.mapPull::after{content:"";position:absolute;left:var(--port-x);top:var(--port-y);width:14px;height:14px;border-radius:50%;background:radial-gradient(circle,#fff 8%,#a0ffff 29%,#6cfad9a0 47%,transparent 73%);box-shadow:0 0 14px #8cf7ff;transform:translate(-50%,-50%);pointer-events:none;z-index:5;animation:neuro-port-collapse 1260ms ease both}
 .mapDissolve.mapPull span{position:relative;z-index:3;animation:neuro-text-dissolve 450ms ease both}
 .mapDissolve.mapPull i{z-index:5;animation:neuro-spark-drain 720ms var(--spark-delay,0ms) cubic-bezier(.3,.55,.65,1) both}
 .mapArrive[data-birth-edge]::before{animation:neuro-grid-assemble 1150ms cubic-bezier(.15,.66,.3,1) both}
 .mapArrive[data-birth-edge]::after{border:1px solid #a0fff4;box-shadow:inset 0 0 21px #7ce6ff55,0 0 18px #8df8fb7a;animation:neuro-edge-assemble 1150ms ease-out both}
 @keyframes neuro-drain-grid{0%{opacity:.55}12%{opacity:1}46%{opacity:.95}86%{opacity:.82}100%{opacity:0}}
 @keyframes neuro-port-collapse{0%{opacity:.4;transform:translate(-50%,-50%) scale(.7)}18%{opacity:1;transform:translate(-50%,-50%) scale(1.8)}72%{opacity:.95;transform:translate(-50%,-50%) scale(1.7)}100%{opacity:0;transform:translate(-50%,-50%) scale(.15)}}
 @keyframes neuro-text-dissolve{0%{opacity:.85}35%,100%{opacity:0;filter:blur(2px)}}
 @keyframes neuro-spark-drain{0%{opacity:.85;transform:translate(0,0) scale(.9)}32%{opacity:1}100%{opacity:0;transform:translate(var(--drain-x),var(--drain-y)) scale(.15)}}
 @keyframes neuro-grid-assemble{0%{opacity:.9}20%{opacity:1}69%{opacity:1}87%{opacity:.65}100%{opacity:0}}
 .mapArrive[data-birth-edge].mapNode>.ahpc-branch,.mapArrive[data-birth-edge].mapNode>.mapAgentDock,.mapArrive[data-birth-edge].mapPlan>*{animation:neuro-form-reveal 1150ms ease both}
 .mapArrive[data-birth-edge].mapPlan{animation:map-assemble 1150ms linear both,neuro-plan-shell 1150ms ease both}
 @keyframes neuro-form-reveal{0%,57%{opacity:0}90%,100%{opacity:1}}
 @keyframes neuro-plan-shell{0%,57%{background:transparent;border-color:transparent;box-shadow:none;color:transparent}90%,100%{background:linear-gradient(125deg,#16394c,#121c32);border-color:var(--strand,#78bddd);color:#f2f8ff}}
 @media(prefers-reduced-motion:reduce){.mapArrive[data-birth-edge] *{animation:none!important}}
 @keyframes neuro-edge-assemble{0%,72%{opacity:0}88%{opacity:.9}100%{opacity:0}}
 .mapDissolve span{font:500 13px/1.35 system-ui;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mapDissolve i{position:absolute;left:var(--x);top:var(--y);width:3px;height:3px;border-radius:50%;background:#d5f9ff;box-shadow:0 0 7px #67d9f8;animation:map-particle 1000ms ease-out both}
@keyframes map-assemble{0%{opacity:0;transform:translate(var(--birth-x,0px),var(--birth-y,0px)) scale(.035,.055)}10%{opacity:.88;transform:translate(calc(var(--birth-x,0px)*.90),calc(var(--birth-y,0px)*.90)) scale(.075,.14)}30%{opacity:.95;transform:translate(calc(var(--birth-x,0px)*.52),calc(var(--birth-y,0px)*.52)) scale(.20,.33)}55%{opacity:1;transform:translate(calc(var(--birth-x,0px)*.12),calc(var(--birth-y,0px)*.12)) scale(.43,.64)}72%{opacity:1;transform:translate(0,0) scale(.72,.84)}90%{opacity:1;transform:translate(0,0) scale(.98,.99)}100%{opacity:1;transform:translate(0,0) scale(1)}}
@keyframes map-handoff{from{opacity:.78}to{opacity:1}}
@keyframes map-glow{0%,18%{opacity:0}45%{opacity:.75}100%{opacity:0}}
@keyframes map-dissolve{0%{opacity:.88}40%{opacity:.65}100%{opacity:0;transform:translate(var(--return-x,0px),var(--return-y,0px)) scale(.055);filter:blur(3px)}}
@keyframes map-particle{0%,25%{opacity:.7;transform:translate(0,0)}100%{opacity:0;transform:translate(var(--dx),var(--dy))}}
@media(prefers-reduced-motion:reduce){.mapArrive,.mapHandoff,.mapArrive::before,.mapArrive::after,.mapHandoff::after,.mapDissolve,.mapDissolve i,.mapDissolve::before,.mapDissolve::after,.mapDissolve span{animation:none!important}.mapTransitionLayer{display:none}}
@media(max-width:1050px){
.mapped .mapScene,.mapped .mapScene.mono{display:flex!important;flex-direction:column;gap:18px;padding:12px 12px 12px 28px;justify-content:flex-start}
 .mapped .mapScene.empty{justify-content:center}
.mapped .mapScene .ahpc-core{order:-1;max-width:240px}
.mapped .mapSide,.mapped .mapGroup.direct{width:100%}
.mapped .mapGroup{display:flex;flex-direction:column;align-items:stretch}
.mapped .mapKids{margin-left:25px}
.mapped .direct .mapKids{margin-left:0}
}

`;
var CSS = `
.ahpc{--ahpc-muted:#a9bbd7;--ahpc-blue:#8de0ff;--ahpc-line:#31466a;color:#edf5ff;background:#080e20;border:1px solid #2b3a5a;border-radius:16px;overflow:hidden;min-width:0;padding:clamp(12px,2vw,26px);font-size:14px;line-height:1.45}
.ahpc *{box-sizing:border-box}
.ahpc h2,.ahpc h3,.ahpc h4,.ahpc p{margin:0}
.ahpc-header{display:flex;justify-content:space-between;align-items:start;gap:12px;flex-wrap:wrap}
.ahpc-header h2{font-size:clamp(23px,3vw,34px);line-height:1.13;letter-spacing:-.025em}
.ahpc-header p{margin-top:5px;color:var(--ahpc-blue)}
.ahpc-sources{display:grid;gap:3px;color:var(--ahpc-muted);font-size:12px}
.ahpc-work{display:grid;grid-template-columns:minmax(0,1fr) minmax(290px,24%);gap:14px;margin-top:15px;align-items:stretch}
.ahpc-work[data-branches="0"]{grid-template-columns:minmax(0,1fr)}
.ahpc-scene{position:relative;isolation:isolate;min-width:0;display:grid;align-items:center;grid-template-columns:minmax(0,1fr) minmax(0,1.6fr) minmax(0,1fr);gap:clamp(10px,2.5vw,44px);padding:clamp(12px,2vw,26px);border:1px solid #263858;border-radius:14px;background:radial-gradient(ellipse at center,#24214b 0%,#111b39 35%,#0b1328 70%);overflow:hidden}
.ahpc-work[data-branches="0"] .ahpc-scene{grid-template-columns:minmax(0,1fr)}
.ahpc-core{position:relative;grid-column:2;grid-row:1;display:grid;justify-items:center;align-self:center;justify-self:center;width:min(100%,390px);min-width:0;z-index:1;pointer-events:none}
.ahpc-core-large{grid-column:1;width:min(100%,500px)}
.ahpc-core svg{display:block;width:100%;height:auto;filter:drop-shadow(0 0 20px #658cff73)}
.ahpc-orbit{fill:none;stroke:#7c86dc;stroke-opacity:.38;stroke-width:.65}
.ahpc-mesh{fill:none;stroke:#91adff;stroke-opacity:.39;stroke-width:.7}
.ahpc-bright{filter:drop-shadow(0 0 3px #a0e9ff)}
.ahpc-core-label{color:#e9f1ff;font-size:clamp(14px,1.5vw,20px);letter-spacing:.03em;margin-top:-8px;text-shadow:0 0 14px #a0a8ff}
.ahpc-wing{grid-row:1;grid-column:1;position:relative;min-width:0}
.ahpc-wing[data-side="1"]{grid-column:3}
.ahpc button{font:inherit;cursor:pointer;color:inherit}
.ahpc button:focus-visible{outline:2px solid #9decff;outline-offset:3px}
.ahpc-branch{position:relative;z-index:1;display:grid;gap:5px;text-align:left;width:100%;min-width:0;border:1px solid var(--ahpc-line);border-radius:11px;background:#141f38;padding:11px;overflow-wrap:anywhere}
.ahpc-branch:hover,.ahpc-branch[aria-pressed=true]{background:#202f53;border-color:#8cb7ff}
.ahpc-branch-id,.ahpc-run{font:12px/1.4 ui-monospace,Consolas,monospace;color:var(--ahpc-muted)}
.ahpc-branch-state{font-size:12px;color:var(--ahpc-muted)}
.ahpc-branch[data-status=active] .ahpc-branch-state{color:#a5eaff}
.ahpc-branch[data-status=returned] .ahpc-branch-state{color:#a3eac2}
.ahpc-branch:is([data-status=error],[data-status=launch_error],[data-status=blocked]) .ahpc-branch-state{color:#ffc4b6}
.ahpc-flow{position:absolute;top:50%;height:1px;left:100%;width:clamp(25px,9vw,145px);background:#5673a4;opacity:.52}
.ahpc-wing[data-side="1"] .ahpc-flow{left:auto;right:100%;transform:scaleX(-1)}
.ahpc-wing[data-status=active] .ahpc-flow{background:#70b8e0;opacity:.8}
.ahpc-wing[data-status=returned] .ahpc-flow{background:#64c698;opacity:.8}
.ahpc-wing[data-selected=true] .ahpc-flow{opacity:1}
.ahpc-wing[data-status=active] .ahpc-flow::after{content:"";position:absolute;inset:-1px 0;background:linear-gradient(90deg,transparent 5%,#9aedff 49%,transparent 85%);background-size:45% 100%;background-repeat:no-repeat;animation:ahpc-outgoing 2.8s linear infinite}
@keyframes ahpc-outgoing{from{background-position:160% 0}to{background-position:-75% 0}}
.ahpc-detail{min-width:0;padding:14px;border:1px solid var(--ahpc-line);border-radius:14px;background:#111b31;overflow-wrap:anywhere}
.ahpc-detail h3,.ahpc-extra h3{font-size:15px}
.ahpc-detail h4{font-size:13px}
.ahpc-detail dl{margin:12px 0;display:grid;grid-template-columns:minmax(96px,42%) minmax(0,1fr);gap:5px 9px;font-size:12px}
.ahpc-detail dt,.ahpc-timeline time{color:var(--ahpc-muted)}
.ahpc-detail dd{margin:0}
.ahpc-links{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px}
.ahpc-links button{border:1px solid #5d79a5;background:#1d2d4d;border-radius:6px;padding:4px 7px;font-size:12px}
.ahpc-links button:hover{background:#30486e}
.ahpc-timeline{margin:5px 0 0;padding-left:17px;font-size:12px}
.ahpc-extra{margin-top:14px}
.ahpc-extra-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:8px;margin-top:7px}
@media(max-width:1080px){.ahpc-work{grid-template-columns:minmax(0,1fr)}}
@media(max-width:680px){.ahpc-scene{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.ahpc-core{grid-column:1/-1;width:min(56%,260px)}.ahpc-core-large{width:min(100%,390px)}.ahpc-wing,.ahpc-wing[data-side="1"]{grid-row:2;grid-column:auto;align-self:stretch}.ahpc-wing button{height:100%}.ahpc-flow{display:none}.ahpc-branch{padding:8px}}

.ahpc-coverage{margin-top:10px!important;color:var(--ahpc-muted);font-size:12px}
.ahpc-scene{grid-template-columns:minmax(0,1fr) minmax(0,1.85fr) minmax(0,1fr);grid-template-rows:repeat(2,minmax(110px,auto));gap:12px 24px;min-height:360px}
.ahpc-work[data-branches="0"] .ahpc-scene{grid-template-rows:1fr;min-height:400px}
.ahpc-work[data-branches="1"] .ahpc-scene{grid-template-rows:1fr}
.ahpc-core{grid-row:1/-1;width:min(100%,390px)}
.ahpc-core-large{width:min(100%,500px)}
.ahpc-wing,.ahpc-wing[data-side="1"]{grid-column:1;grid-row:1}
.ahpc-wing[data-side="1"]{grid-row:2}
.ahpc-executor{grid-column:3;grid-row:1;position:relative;min-width:0}
.ahpc-executor[data-side="1"]{grid-row:2}
.ahpc-executor-card{position:relative;z-index:1;display:grid;gap:6px;text-align:left;width:100%;min-width:0;border:1px solid var(--ahpc-line);border-radius:11px;background:#141f38;padding:11px;overflow-wrap:anywhere}
.ahpc-executor-card:hover,.ahpc-executor-card[aria-pressed=true]{background:#202f53;border-color:#8cb7ff}
.ahpc-plan-title{font-size:12px;color:var(--ahpc-muted);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ahpc-result{color:#b4c4de;font-size:11px}
.ahpc-executor[data-status=returned] .ahpc-result{color:#a3eac2}
.ahpc-wing[data-side="1"] .ahpc-flow{left:100%;right:auto;transform:none}
.ahpc-executor .ahpc-flow{left:auto;right:100%;width:65px;background:#5673a4}
.ahpc-executor[data-status=active] .ahpc-flow{background:#70b8e0;opacity:1}
.ahpc-executor[data-status=active] .ahpc-flow::after{content:"";position:absolute;inset:-1px 0;background:linear-gradient(90deg,transparent 5%,#9aedff 49%,transparent 85%);background-size:45% 100%;background-repeat:no-repeat;animation:ahpc-outgoing 2.8s linear infinite reverse}
.ahpc-executor[data-status=returned] .ahpc-flow{background:#64c698;opacity:.8}
.ahpc-wing[data-status=active] .ahpc-flow::after{animation-direction:reverse}
.ahpc-wing[data-selected=false],.ahpc-executor[data-selected=false]{opacity:.8}
@media(max-width:680px){.ahpc-scene,.ahpc-work[data-branches="1"] .ahpc-scene{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-rows:auto auto auto;min-height:0;gap:8px}.ahpc-core{grid-column:1/-1;grid-row:1;width:min(76%,300px)}.ahpc-core-large{width:min(100%,390px)}.ahpc-wing,.ahpc-wing[data-side="1"]{grid-column:1;grid-row:2}.ahpc-executor,.ahpc-executor[data-side="1"]{grid-column:2;grid-row:2}.ahpc-wing[data-side="1"],.ahpc-executor[data-side="1"]{grid-row:3}.ahpc-executor-card{height:100%;padding:8px}.ahpc-flow{display:none}.ahpc-work[data-branches="0"] .ahpc-scene{min-height:280px}}
@media(prefers-reduced-motion:reduce){.ahpc .ahpc-flow::after{animation:none!important}}
`;
if (typeof document !== "undefined" && document.getElementById("root")) {
  ;
  (() => {
    const mode = matchMedia("(prefers-reduced-motion: no-preference)");
    let root, frame, canvas, broken = false;
    const css = document.createElement("style");
    css.textContent = `
.ahpc-scene:has(canvas){background:radial-gradient(ellipse at 50% 45%,#123242 0%,#101b27 38%,#0b1019 76%)!important}
.ahpc-scene .ahpc-core:has(canvas){width:min(100%,485px)}
.ahpc-core:has(canvas) svg{display:none}
.ahpc-core>canvas{display:block;width:100%;aspect-ratio:21/16;filter:none}
.ahpc-core:has(canvas) .ahpc-core-label{margin-top:0;font-weight:550;letter-spacing:.06em}
`;
    document.head.append(css);
    let dispose, resume, expiry;
    function stop() {
      clearTimeout(expiry);
      cancelAnimationFrame(frame);
      const old = canvas;
      root = canvas = resume = null;
      old?.remove();
      dispose?.();
      dispose = null;
    }
    function sync() {
      const next = document.querySelector(".ahpc-core");
      if (!mode.matches || broken) {
        stop();
        return;
      }
      if (!next || document.hidden) {
        if (root) {
          cancelAnimationFrame(frame);
          root = null;
          expiry = setTimeout(stop, 1e4);
        }
        return;
      }
      if (next === root && canvas?.parentNode === next) return;
      clearTimeout(expiry);
      cancelAnimationFrame(frame);
      root = next;
      if (canvas) {
        root.prepend(canvas);
        resume();
        return;
      }
      try {
        render();
      } catch (e) {
        console.warn("WebGL", e);
        broken = true;
        stop();
      }
    }
    window.addEventListener("pagehide", stop);
    window.addEventListener("pageshow", sync);
    function render() {
      const c = canvas = document.createElement("canvas");
      c.width = 420;
      c.height = 320;
      c.setAttribute("aria-hidden", "true");
      const g = c.getContext("webgl", { alpha: true, antialias: false, powerPreference: "low-power" });
      if (!g) throw Error("WebGL unavailable");
      c.addEventListener("webglcontextlost", () => {
        if (canvas === c) {
          broken = true;
          stop();
        }
      });
      const program = g.createProgram();
      const buffers = [], shaders = [];
      dispose = () => {
        if (g.isContextLost()) return;
        g.useProgram(null);
        buffers.forEach((b) => g.deleteBuffer(b));
        shaders.forEach((s) => {
          if (g.getAttachedShaders(program)?.includes(s)) g.detachShader(program, s);
          g.deleteShader(s);
        });
        g.deleteProgram(program);
        g.getExtension("WEBGL_lose_context")?.loseContext();
      };
      function shader(type, src) {
        const s = g.createShader(type);
        shaders.push(s);
        g.shaderSource(s, src);
        g.compileShader(s);
        if (!g.getShaderParameter(s, g.COMPILE_STATUS)) throw Error(g.getShaderInfoLog(s));
        g.attachShader(program, s);
      }
      shader(g.VERTEX_SHADER, `
 attribute vec3 pos,normal;
 uniform float layer,t,active,idle;
 varying vec3 p,info;
 mat2 rot(float a){return mat2(cos(a),sin(a),-sin(a),cos(a));}
 void main(){
  info=normal;
  if(layer==0.){p=pos*vec3(1.3125,1.,1.);gl_Position=vec4(pos,1.);gl_PointSize=1.;return;}
  p=pos;

   p.xy=rot(.07*t)*p.xy;
   p.xz=rot(.23*sin(.23*t))*p.xz;
   p+=.025*sin(6.*p.yzx+t*.46);
  float scale=(1.+.015*sin(t*1.3))/(1.-.21*p.z);
  vec2 drift=idle*vec2(.022*sin(t*.53),.028*sin(t*.71));
  gl_Position=vec4(p.xy*vec2(.7619,1.)*scale+drift,0.,1.);
  gl_PointSize=normal.x*scale*(layer==3.?4.5:1.);
 }`);
      shader(g.FRAGMENT_SHADER, `
 precision highp float;
 varying vec3 p,info;
 uniform float layer,t,active;
 float field(vec3 q){
  float f=0.;
  for(int i=0;i<5;i++){
   f+=abs(dot(sin(q),cos(q.zxy)))/exp2(float(i));
   q=vec3(.8*q.x-.6*q.y,.48*q.x+.64*q.y-.6*q.z,.36*q.x+.48*q.y+.8*q.z)*2.09+1.7;
  }
  return f;
 }
 void main(){
  float r=length(p.xy);
  float pulse=active*(.32+1.05*pow(.5+.5*cos(12.*r-4.*t),5.));
  if(layer==0.){
   vec3 col=vec3(.018,.043,.088)+vec3(.01,.085,.17)*exp(-3.*r*r);
   if(r<.96){
    float a=atan(p.y,p.x)-t*.07;
    float R=.525+smoothstep(.2,.52,r)*(.019*sin(5.*a+t*.41)+.013*cos(8.*a-.4*t));
    float d=r-R;
    float z=sqrt(max(.0,R*R-r*r));
    vec3 q=vec3(p.xy,z)*5.;
    q.xz=mat2(cos(t*.15),sin(t*.15),-sin(t*.15),cos(t*.15))*q.xz;
    q+=.64*sin(q.yzx*1.7+.34*t)+.19*cos(q.zxy*3.-.45*t);
    q+=.13*sin(q.zxy*6.+t*.4);
    float f=field(1.7*q+vec3(0.,0.,t*.15));
    float lace=pow(max(0.,1.-abs(f-1.04)),6.);
    float fire=exp(-abs(d+.025*(f-1.))*16.);
    float sun=(.045+.14*f+.73*lace)*(1.-smoothstep(-.05,.04,d));
    float power=sun+fire*(.42+lace)+1.12*exp(-22.*r*r)+.22*exp(-4.*r*r);
    power*=1.+.48*pulse;
    col+=vec3(.01,.42,.66)*power+vec3(.32,.53,.46)*power*power*power;
    col+=vec3(.85,.28,.045)*pow(max(0.,f-1.23),2.)*(fire+.34*sun);
    col+=vec3(.045,.31,.51)*exp(-abs(d)*8.)*(.3+lace);
    col=mix(1.-exp(-col*1.35),vec3(.018,.043,.088)+vec3(.01,.085,.17)*exp(-3.*r*r),smoothstep(.75,.955,r));
   }
   gl_FragColor=vec4(col,1.-smoothstep(.48,1.,length(p.xy*vec2(.762,1.))));return;
  }
  float depth=clamp(.65+p.z,.08,1.2);
  depth*=mix(.1,1.,smoothstep(.44,.56,r)+step(.48,p.z)*.35);
  float energy=depth*info.z*(1.+pulse);
  vec3 hue=vec3(.055,.69,1.);
  if(info.y>.5)hue=vec3(1.,.45,.11);
  if(layer==1.){gl_FragColor=vec4(hue,energy);return;}
  float dist=length(gl_PointCoord-.5)*2.;
  gl_FragColor=vec4(layer==2.?mix(hue,vec3(1.),.48):hue,energy*(layer==2.?1.-smoothstep(.12,1.,dist):.24*exp(-5.*dist*dist)));
 }`);
      g.linkProgram(program);
      if (!g.getProgramParameter(program, g.LINK_STATUS)) throw Error(g.getProgramInfoLog(program));
      g.useProgram(program);
      const time = g.getUniformLocation(program, "t"), layer = g.getUniformLocation(program, "layer");
      const mesh = [-1, -1, 0, 0, 0, 0, 3, -1, 0, 0, 0, 0, -1, 3, 0, 0, 0, 0], lines = [], points2 = [];
      const { sin, cos, PI } = Math;
      let seed = 347;
      const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
      for (let i = 0; i < 29; i++) {
        const a = rnd() * 6.28, b = 0.09 + 0.44 * rnd(), h2 = 0.09 + 0.33 * rnd(), z = rnd() - 0.5;
        for (let j = 0; j < 23; j++) {
          let last2;
          const w = rnd() - 0.5, hot = rnd() < 0.085 ? 1 : 0;
          for (let k = 0; k <= 44; k++) {
            const t = k / 44, l = sin(PI * t), v = a + b * cos(PI * t) + w * 0.175 + 0.13 * l * sin(5 * t + a);
            const r = 0.46 + (h2 + 0.16 * w) * l + 0.022 * sin(9 * t + a + w) + 0.035 * sin(v * 7);
            const p = [r * cos(v), r * sin(v), z * 0.62 + 0.11 * sin(t * 6 + w)];
            if (last2) lines.push(...last2, 0, hot, 0.1, ...p, 0, hot, 0.1);
            if (rnd() < 0.065) points2.push(...p, 1 + 3 * rnd() ** 4, hot, 0.82);
            last2 = p;
          }
        }
      }
      for (let i = 0; i < 1400; i++) {
        const r = 0.5 + 0.61 * rnd() ** 3, a = rnd() * 6.28;
        points2.push(r * cos(a), r * sin(a) * 0.86, rnd() - 0.5, 1 + 4 * rnd() ** 6, rnd() < 0.16 ? 1 : 0, 0.27 + rnd() * 0.6);
      }
      function batch(data, primitive) {
        const buffer = g.createBuffer();
        buffers.push(buffer);
        g.bindBuffer(g.ARRAY_BUFFER, buffer);
        g.bufferData(g.ARRAY_BUFFER, new Float32Array(data), g.STATIC_DRAW);
        const count = data.length / 6;
        return (l) => {
          g.uniform1f(layer, l);
          g.bindBuffer(g.ARRAY_BUFFER, buffer);
          for (const [name, offset] of [["pos", 0], ["normal", 12]]) {
            const id = attributes[offset ? 1 : 0];
            g.enableVertexAttribArray(id);
            g.vertexAttribPointer(id, 3, g.FLOAT, false, 24, offset);
          }
          g.drawArrays(primitive, 0, count);
        };
      }
      const shell = batch(mesh, g.TRIANGLES), fiber = batch(lines, g.LINES), stars = batch(points2, g.POINTS);
      g.enable(g.BLEND);
      const active = g.getUniformLocation(program, "active");
      const idle = g.getUniformLocation(program, "idle");
      const attributes = ["pos", "normal"].map((name) => g.getAttribLocation(program, name));
      const economy = navigator.hardwareConcurrency < 4 || navigator.connection?.saveData;
      let last = 0, elapsed = 0, frameBudget = economy ? 1e3 / 24 : 1e3 / 30, slow = 0, severe = 0, quality = 1;
      let cssWidth = 0;
      const resize = new ResizeObserver(([entry]) => {
        cssWidth = entry.contentRect.width;
      });
      resize.observe(c);
      const disposeGL = dispose;
      dispose = () => {
        resize.disconnect();
        disposeGL();
      };
      function draw(ms) {
        frame = requestAnimationFrame(draw);
        const dt = last ? ms - last : 0;
        if (dt && dt < frameBudget - 1) return;
        slow = dt > frameBudget * 1.8 ? slow + 1 : Math.max(0, slow - 1);
        severe = dt > 100 ? severe + 1 : 0;
        if ((slow >= 12 || severe >= 3) && quality === 1) {
          quality = 0.72;
          frameBudget = 1e3 / 24;
          severe = 0;
        }
        const dpr = Math.min(window.devicePixelRatio || 1, economy ? 1 : 1.5);
        const width = Math.max(1, Math.round(Math.min(840, cssWidth * dpr) * quality));
        const height = Math.max(1, Math.round(width * 16 / 21));
        if (cssWidth && (width !== c.width || height !== c.height)) {
          c.width = width;
          c.height = height;
          g.viewport(0, 0, width, height);
        }
        const resting = root.classList.contains("ahpc-core-large");
        elapsed += Math.min(100, dt) * (resting ? 0.62 : 1);
        g.uniform1f(active, root.classList.contains("ahpc-core-energized") ? 1 : 0);
        g.uniform1f(idle, resting ? 1 : 0);
        last = ms;
        g.uniform1f(time, elapsed * 1e-3);
        g.clear(g.COLOR_BUFFER_BIT | g.DEPTH_BUFFER_BIT);
        g.blendFunc(g.SRC_ALPHA, g.ONE_MINUS_SRC_ALPHA);
        shell(0);
        g.blendFuncSeparate(g.SRC_ALPHA, g.ONE, g.ONE, g.ONE_MINUS_SRC_ALPHA);
        fiber(1);
        stars(3);
        stars(2);
      }
      resume = () => {
        last = slow = severe = 0;
        draw(performance.now());
      };
      root.prepend(c);
      resume();
    }
    new MutationObserver(sync).observe(document.getElementById("root"), { childList: true, subtree: true });
    mode.addEventListener("change", sync);
    document.addEventListener("visibilitychange", sync);
    sync();
  })();
  (() => {
    const style = document.createElement("style");
    style.textContent = ` .ahpc .ahpc-scene{background:radial-gradient(ellipse at 50% 41%,#122f42,#0b1726 47%,#080f1c 88%)!important;border-color:#21415a}
.ahpc .ahpc-flow{display:none}
.ahpc .ahpc-wing,.ahpc .ahpc-executor{opacity:1!important;--strand:#65e7ff}
.ahpc [data-side="1"]{--strand:#abafff}
.ahpc :is(.ahpc-branch,.ahpc-executor-card,.ahpc-detail){
 --tone:var(--strand,#87bfe9);position:relative;min-width:0;overflow-wrap:anywhere;
 color:#edf7ff;background:radial-gradient(ellipse at 108% 50%,color-mix(in srgb,var(--tone) 11%,transparent),transparent 48%),linear-gradient(126deg,#162a41ed,#0c182bed 68%) padding-box;
 border:1px solid color-mix(in srgb,var(--tone) 37%,#152237);border-radius:18px 30px 30px 8px;
 padding:14px 18px;box-shadow:inset 0 1px 0 #defaff12,0 9px 25px #01091344;
 transition:border-color .2s,box-shadow .2s;line-height:1.4}
.ahpc .ahpc-executor-card{border-radius:30px 18px 8px 30px;padding-left:21px;background:radial-gradient(ellipse at -10% 50%,color-mix(in srgb,var(--tone) 13%,transparent),transparent 55%),linear-gradient(235deg,#182c42eb,#0b1729ee)}
.ahpc .ahpc-detail{border-radius:20px;background:linear-gradient(145deg,#11243a,#0b1526);padding:16px}
.ahpc .ahpc-links button{border-radius:14px;background:#15334b;border-color:#37647f;color:#e5f7ff}
.ahpc .ahpc-extra-grid .ahpc-branch{border-radius:16px 16px 16px 5px;border-color:#284763}
.ahpc .ahpc-branch-id,.ahpc .ahpc-executor-card>.ahpc-branch-state:first-child{font:600 12px/1.4 system-ui;letter-spacing:.04em;color:var(--tone)}
.ahpc .ahpc-branch-id:before,.ahpc .ahpc-executor-card>.ahpc-branch-state:first-child:before{content:"";display:inline-block;width:6px;height:6px;margin-right:8px;border:1px solid currentColor;transform:rotate(45deg);vertical-align:1px}
.ahpc button:is(.ahpc-branch,.ahpc-executor-card)>strong{color:#f5faff;line-height:1.35;white-space:normal;overflow-wrap:anywhere;display:block;overflow:visible;max-height:none}
.ahpc .ahpc-plan-title,.ahpc .ahpc-run{color:#afc9df}
.ahpc .ahpc-branch-state,.ahpc .ahpc-result{color:#c2d5eb}
.ahpc button:is(.ahpc-branch,.ahpc-executor-card):is(:hover,[aria-pressed=true]){border-color:var(--tone);box-shadow:inset 0 0 25px color-mix(in srgb,var(--tone) 10%,transparent),0 0 17px color-mix(in srgb,var(--tone) 13%,transparent)}
.ahpc button:focus-visible{outline:2px solid white;outline-offset:3px}
.ahpc button:is([data-status=unknown],[data-status=stale]) :is(.ahpc-result,.ahpc-branch-state:last-of-type),.ahpc button[data-status=stale] .ahpc-branch-state{color:#ffd598}
.ahpc button[data-status=active] :is(.ahpc-branch-state,.ahpc-result){color:#7affde;font-weight:600}
.ahpc button[data-status=active] :is(.ahpc-branch-id,.ahpc-branch-state:first-child):before{border-radius:50%;background:#78ffe4;color:#78ffe4;box-shadow:0 0 10px #64ffdc}
 .ahpc .threads{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:0;overflow:hidden}
.threads .beamGlow{opacity:.15;stroke-width:8;stroke-linecap:round}
.threads .beamMain{opacity:.74;stroke-width:2.1;stroke-linecap:round}
.threads .beamFine{opacity:.32;stroke-width:.7;stroke-linecap:round}
.threads .beamEdge[data-dim=yes] .beamGlow{opacity:.065;stroke-width:5}
.threads .beamEdge[data-dim=yes] .beamMain{opacity:.45;stroke-width:1.5}
.threads .beamEdge[data-dim=yes] .beamFine{opacity:.16}
.threads .signalTrail{stroke-dasharray:16 84;animation:travel 2.4s linear infinite;stroke-linecap:round;opacity:.50}
.threads .signal{stroke-dasharray:7 93;animation:travel 2.4s linear infinite;stroke-linecap:round;filter:brightness(1.85) drop-shadow(0 0 4px #b1f9ff)}
.threads .beamEdge[data-enter=yes] .beamLine{stroke-dasharray:100 100;animation:beam-grow 940ms cubic-bezier(.17,.71,.26,1) both}
.threads .beamEdge[data-enter=yes] :is(.signal,.signalTrail){opacity:0;animation:none}
 .threads .beamEdge[data-dot-staged=yes] :is(.signal,.signalTrail){opacity:0!important;animation:none!important}
 .threads .beamEdge[data-dot-staged=yes] .beamMain{opacity:.25}
 .mapNode[data-dot-stage=waiting] .ahpc-branch::after{animation:none!important;opacity:0!important}
 .mapNode[data-dot-stage=waiting] .mapNote{opacity:.68}
 @media(prefers-reduced-motion:reduce){.threads .beamEdge[data-dot-staged=yes] :is(.signal,.signalTrail){opacity:1!important}.mapNode[data-dot-stage=waiting] .mapNote{opacity:1}}
.threads .beamEdge[data-leave=yes]{animation:beam-return 900ms ease-in both}
 .threads .beamEdge[data-neural-return=yes]{animation:none}
 .threads .beamEdge[data-neural-return=yes] .beamLine{stroke-dasharray:100 100;animation:neural-tether-retract var(--neural-pull-ms,720ms) 250ms linear both}
 @keyframes neural-tether-retract{0%{stroke-dashoffset:0;opacity:.84}80%{opacity:.78}100%{stroke-dashoffset:100;opacity:0}}
 .threads .beamEdge[data-dim=no]:not([data-enter=yes]):not([data-leave=yes]) .beamFine{stroke-dasharray:1.3 5.7;stroke-width:1.25;opacity:.57}
 .threads .beamEdge[data-dim=no] .beamGlow{stroke-width:9.2;opacity:.20}
 .threads .beamEdge[data-dim=no] .beamMain{stroke-width:2.3;opacity:.88}
.threads .beamEdge[data-leave=yes] :is(.signal,.signalTrail){display:none}
 .threads .beamEdge[data-dot-edge=yes][data-enter=yes] .beamLine{animation:beam-grow 620ms 700ms cubic-bezier(.17,.71,.26,1) both}
 .threads .beamEdge[data-dot-edge=yes][data-enter=yes][data-dot-cycle=alt] .beamLine{animation-name:dot-beam-grow-alt}
 @keyframes dot-beam-grow-alt{0%{stroke-dashoffset:100}100%{stroke-dashoffset:0}}
 .threads .beamEdge[data-dot-edge=yes][data-leave=yes]{animation:beam-return 340ms ease-in both}
 .threads .beamEdge[data-dot-edge=yes][data-leave=yes] .beamLine{stroke-dasharray:100 100;animation:dot-beam-return 340ms ease-in both}
 @keyframes dot-beam-return{from{stroke-dashoffset:0}to{stroke-dashoffset:-100;opacity:0}}
@keyframes beam-grow{0%{stroke-dashoffset:100}100%{stroke-dashoffset:0}}
@keyframes beam-return{from{opacity:1}to{opacity:0}}
@keyframes travel{from{stroke-dashoffset:10}to{stroke-dashoffset:-90}}
.map-motion-paused .agentPlasma,.map-motion-paused .agentPlasma i,.map-motion-paused .threads :is(.signal,.signalTrail){animation-play-state:paused!important}
@media(prefers-reduced-motion:reduce){.threads .signal,.threads .signalTrail,.threads .beamLine,.threads .beamEdge{animation:none!important}.ahpc button{transition:none!important}}
@media(max-width:680px){.ahpc .ahpc-work .ahpc-scene{column-gap:28px;row-gap:16px;padding:10px 8px}.ahpc .ahpc-scene :is(.ahpc-branch,.ahpc-executor-card){border-radius:14px;padding:10px 9px}.ahpc .ahpc-core-label{background:#0c1827;position:relative;z-index:4}.ahpc .ahpc-branch-id{font-size:11px}}`;
    document.head.append(style);
    const ns = "http://www.w3.org/2000/svg";
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    let scene, svg, defs, frame = 0, followUntil = 0, serial = 0, initialized = false, wasReady = false;
    const edges2 = /* @__PURE__ */ new Map(), observed = /* @__PURE__ */ new Set();
    const queue = () => {
      if (!frame && !document.hidden) frame = requestAnimationFrame(draw);
    };
    const watch = new ResizeObserver(queue);
    const el = (name, attrs, parent) => {
      const e = document.createElementNS(ns, name);
      for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
      parent?.append(e);
      return e;
    };
    const observe = (e) => {
      if (!observed.has(e)) {
        observed.add(e);
        watch.observe(e);
      }
    };
    const stopEdge = (e) => {
      clearTimeout(e.timer);
      e.pulse.style.display = "none";
      e.trail.style.display = "none";
      e.group.remove();
      e.gradient.remove();
    };
    function reset() {
      watch.disconnect();
      observed.clear();
      for (const e of edges2.values()) stopEdge(e);
      edges2.clear();
      svg?.remove();
      svg = defs = null;
      initialized = false;
      wasReady = false;
    }
    function draw(ms) {
      frame = 0;
      const current = document.querySelector(".mapScene");
      if (scene !== current) {
        reset();
        scene = current;
      }
      if (!scene || document.hidden) return;
      const box = scene.getBoundingClientRect(), small = getComputedStyle(scene).display === "flex";
      if (!box.width || !box.height) return;
      const core = scene.querySelector(".ahpc-core canvas") || scene.querySelector(".ahpc-core > svg") || scene.querySelector(".ahpc-core svg");
      if (!core) return;
      const rect = (e) => {
        observe(e);
        const b = e.getBoundingClientRect();
        return { x: b.x - box.x - 1, y: b.y - box.y - 1, w: b.width, h: b.height };
      };
      const c = rect(core);
      observe(scene);
      for (const node of observed) if (!scene.contains(node) && node !== scene) {
        watch.unobserve(node);
        observed.delete(node);
      }
      if (!svg) {
        svg = el("svg", { class: "threads", "aria-hidden": "true", focusable: "false" }, scene);
        defs = el("defs", {}, svg);
      }
      const links = /* @__PURE__ */ new Map();
      const planEls = [...scene.querySelectorAll(".mapPlan[data-plan]")];
      const globalPlans = new Map(planEls.map((e) => [e.dataset.plan, rect(e)]));
      const dotPlans = new Set(planEls.filter((e) => e.dataset.dotPlan === "yes" && e.dataset.state !== "event-wait").map((e) => e.dataset.plan));
      const rolePlans = new Set(planEls.filter((e) => e.dataset.rolePlan === "yes" && e.dataset.state !== "event-wait").map((e) => e.dataset.plan));
      const dock = scene.querySelector(".coreDotDock");
      if (dock) {
        const orb = dock.querySelector?.(".dotLivingSphere");
        const r = rect(orb || dock);
        const slot = dock.closest?.(".coreDotSlot");
        const streams = dock.dataset.dotStreams?.split(",").filter(Boolean) || [];
        const lanes = dock.dataset.dotIndependent === "yes" ? [] : streams.length ? streams.slice(0, 16) : [""];
        const streamEpochs = new Map((dock.dataset.dotStreamEpochs || "").split(",").filter(Boolean).map((x) => x.split(":")));
        if (r.w && r.h) for (const [i, key] of lanes.entries()) {
          const spread = lanes.length > 1 ? (i - (lanes.length - 1) / 2) * Math.min(13, 105 / lanes.length) : 0;
          const epoch = key ? streamEpochs.get(key) : slot?.dataset.dotEpoch;
          if (key && !epoch) continue;
          links.set(key ? "dot:core:" + key : "dot:core", { a: [r.x + r.w / 2 + spread * 0.45, r.y + r.h * (orb?.nodeType === 1 ? 0.83 : 1)], b: [c.x + c.w / 2 + spread, c.y + c.h * 0.34], side: 1, kind: 1, dim: false, small: false, lane: 0, dot: true, source: false, born: !!slot?.classList.contains?.("dotBorn"), epoch });
        }
      }
      const quiet = scene.querySelector(".dotUnconfirmed[data-last-dot-tasks]");
      if (quiet) {
        const r = rect(quiet.querySelector?.(".dotUnconfirmedArt") || quiet);
        if (r.w && r.h) links.set("dot:last:core", { a: [r.x + r.w / 2, r.y + r.h * 0.86], b: [c.x + c.w / 2, c.y + c.h * 0.34], side: 1, kind: 0, dim: true, small: false, lane: 0, quietDot: true, source: false });
      }
      const signal = (e) => ["active", "running", "checking"].includes(e.dataset.state) ? 1 : ["returned", "completed", "result_ready"].includes(e.dataset.state) ? -1 : 0;
      const observedDot = (k) => k.dataset.dotTask === "yes" && k.dataset.state !== "wait";
      const observedRole = (k) => k.dataset.roleTask === "yes" && k.dataset.state !== "wait";
      const actualOwn = (k) => signal(k) === 1 && (observedDot(k) || observedRole(k)) && k.dataset.providerActive !== "yes" ? 0 : signal(k);
      const exactDotPlan = (k, id) => observedDot(k) && dotPlans.has(id) && (k.dataset.dotPlans === void 0 || k.dataset.dotPlans.split(",").includes(id));
      const exactRolePlan = (k, id) => observedRole(k) && rolePlans.has(id) && (k.dataset.rolePlans || "").split(",").includes(id);
      const mapKids = [...scene.querySelectorAll(".mapNode[data-id]")], contributorsByPlan = /* @__PURE__ */ new Map();
      for (const k of mapKids) {
        if (k.dataset.state === "wait") continue;
        const own = actualOwn(k) !== 0;
        for (const id of new Set((k.dataset.plans || "").split(","))) {
          if (!id || !(own || exactDotPlan(k, id) || exactRolePlan(k, id))) continue;
          if (!contributorsByPlan.has(id)) contributorsByPlan.set(id, []);
          contributorsByPlan.get(id).push(k);
        }
      }
      for (const group of scene.querySelectorAll(".mapGroup")) {
        const side = group.closest(".side0") ? -1 : 1;
        const from = [c.x + c.w * (small ? 0.35 : 0.5 + side * 0.11), c.y + c.h * 0.49];
        const connect = (id, a, b, kind, dim, inside, source, dotRoute, targetId, parentId) => {
          if (!b || !b.w || !b.h) return;
          const end = [b.x + (small ? 0 : side < 0 ? b.w : 0), b.y + b.h / 2];
          const lane = inside ? Math.max(6, b.x - 13) : 12 + (side + 1) * 4;
          links.set(id, { a, b: end, side, kind, dim, small, lane, source, dotRoute, targetId, parentId });
        };
        for (const node of group.querySelectorAll(".mapPlan[data-plan]")) {
          const id = node.dataset.plan;
          const live2 = node.dataset.state === "active" || dotPlans.has(id) || rolePlans.has(id);
          const contributors = contributorsByPlan.get(id) || [];
          const soleDot = dotPlans.has(id) && !rolePlans.has(id) && contributors.length > 0 && contributors.every((k) => actualOwn(k) === 0 && exactDotPlan(k, id) && !exactRolePlan(k, id));
          connect("core:" + id, from, globalPlans.get(id), live2 ? 1 : 0, !live2, false, true, soleDot ? contributors.map((k) => k.dataset.id) : null, id);
        }
        for (const kid of group.querySelectorAll(".mapNode[data-id]")) {
          const branch = kid.querySelector(".ahpc-branch");
          if (!branch) continue;
          const b = rect(branch), id = kid.dataset.id;
          const related = (kid.dataset.plans || "").split(",").filter((id2) => globalPlans.has(id2));
          const own = actualOwn(kid), dot = observedDot(kid), role = observedRole(kid);
          const dotEligible = (pid) => exactDotPlan(kid, pid);
          const roleEligible = (pid) => exactRolePlan(kid, pid);
          const dotRoute = dot && !role && kid.dataset.providerActive !== "yes" ? id : null;
          if (!related.length) connect("core:" + id, from, b, own || (dot || role ? 1 : 0), !(own || dot || role), false, true, dotRoute, id);
          for (const pid of related) {
            const q = globalPlans.get(pid), linked = own || (dotEligible(pid) || roleEligible(pid) ? 1 : 0);
            connect(pid + ":" + id, [q.x + (small ? 12 : side < 0 ? 0 : q.w), q.y + (small ? q.h : q.h / 2)], b, linked, !linked, true, false, dotEligible(pid) && !roleEligible(pid) && !own ? id : null, id, pid);
          }
          if ((dot || role) && related.length && !related.some((pid) => dotEligible(pid) || roleEligible(pid)) && !own) connect("core:observed-role-task:" + id, from, b, 1, false, false, true, dotRoute, id);
        }
      }
      const ready = scene.dataset.motionReady === "yes";
      const dotReady = scene.dataset.dotObservation === void 0 ? ready : scene.dataset.dotObservation === "active";
      const animate = initialized && wasReady && ready && !motion.matches;
      const delta = connectorDelta(edges2, links, animate);
      const entering = new Set(delta.added), leaving = new Set(delta.removed);
      const dotEdge = (id) => id === "dot:core" || id.startsWith("dot:core:");
      const dotProof = new Map((scene.dataset.dotProof || "").split(",").filter(Boolean).map((x) => x.split(":")));
      const ended = (id, e) => id === "dot:core" ? ["terminal", "expired"].includes(scene.dataset.dotObservation) : ["terminal", "expired"].includes(dotProof.get(e.dotEpoch));
      for (const [id, e] of edges2) if (!links.has(id) && dotEdge(id) && ended(id, e) && initialized && !motion.matches) leaving.add(id);
      for (const [id, e] of edges2) if (!links.has(id) && (!e.leaving || !animate && !(dotEdge(id) && ended(id, e) && initialized && !motion.matches) || dotEdge(id) && !ended(id, e))) {
        if (!leaving.has(id) || dotEdge(id) && !ended(id, e)) {
          stopEdge(e);
          edges2.delete(id);
          continue;
        }
        clearTimeout(e.timer);
        e.leaving = true;
        e.pulse.style.display = "none";
        e.trail.style.display = "none";
        e.pulseKey = "off";
        e.group.removeAttribute("data-enter");
        e.group.setAttribute("data-leave", "yes");
        const endpoint = e.targetId, verified = endpoint && [...document.querySelectorAll?.(".mapDissolve[data-return-id]") || []].find((g) => g.dataset.returnId === endpoint && g.dataset.returnToCore === "yes");
        if (verified) {
          e.group.setAttribute("data-neural-return", "yes");
          e.group.style.setProperty?.("--neural-pull-ms", (Number(verified.dataset.pullMs) || 720) + "ms");
        } else e.group.removeAttribute("data-neural-return");
        e.timer = setTimeout(() => {
          if (edges2.get(id) === e && e.leaving) {
            stopEdge(e);
            edges2.delete(id);
          }
        }, id.startsWith("dot:core:") ? 350 : id === "dot:core" ? 350 : verified ? 1300 : 910);
      }
      let live = 0;
      const staged = /* @__PURE__ */ new Set();
      const enter = (e, ms2, dot) => {
        e.group.setAttribute("data-enter", "yes");
        if (dot) e.revealUntil = ms2 + 1330;
        clearTimeout(e.timer);
        e.timer = setTimeout(() => {
          e.group.removeAttribute("data-enter");
          e.revealUntil = 0;
          e.timer = null;
          queue();
        }, dot ? 1330 : 950);
      };
      for (const [id, l] of links) {
        let e = edges2.get(id);
        const dotAnimate = l.dot && dotReady && initialized && !motion.matches;
        const actualBirth = l.dot && l.born && dotReady && !motion.matches;
        if (!e) {
          const gid = "mapRay" + ++serial, gradient = el("linearGradient", { id: gid, gradientUnits: "userSpaceOnUse" }, defs);
          const stops = [el("stop", { offset: "0%" }, gradient), el("stop", { offset: "32%" }, gradient), el("stop", { offset: "100%" }, gradient)];
          const group = el("g", { class: "beamEdge" }, svg);
          if (l.dot) group.setAttribute("data-dot-edge", "yes");
          if (l.quietDot) group.setAttribute("data-last-dot-edge", "yes");
          if (l.targetId) group.setAttribute("data-edge-target", l.targetId);
          if (l.parentId) group.setAttribute("data-edge-parent", l.parentId);
          const layers = ["beamGlow", "beamMain", "beamFine"].map((cls) => el("path", { class: "beamLine " + cls, fill: "none", stroke: "url(#" + gid + ")", pathLength: "100" }, group));
          const trail = el("path", { fill: "none", class: "signalTrail", stroke: "url(#" + gid + ")", "stroke-width": "8", pathLength: "100" }, group);
          const pulse = el("path", { fill: "none", class: "signal", stroke: "url(#" + gid + ")", "stroke-width": "3.8", pathLength: "100" }, group);
          e = { group, gradient, stops, layers, pulse, trail, dotEpoch: l.epoch };
          edges2.set(id, e);
          if (entering.has(id) || actualBirth) {
            enter(e, ms, l.dot);
          }
        }
        if (e.leaving) {
          clearTimeout(e.timer);
          e.leaving = false;
          e.group.removeAttribute("data-leave");
          e.group.removeAttribute("data-neural-return");
          if (l.dot && (animate || dotAnimate)) {
            enter(e, ms, true);
          }
        }
        if (l.dot && (actualBirth || (animate || dotAnimate) && id.startsWith("dot:core:")) && e.dotEpoch !== l.epoch) {
          clearTimeout(e.timer);
          e.dotCycle = !e.dotCycle;
          e.group.setAttribute("data-dot-cycle", e.dotCycle ? "alt" : "base");
          enter(e, ms, true);
        }
        if (l.dot) e.dotEpoch = l.epoch;
        e.targetId = l.targetId;
        if (!animate && !actualBirth && !dotAnimate) {
          clearTimeout(e.timer);
          e.revealUntil = 0;
          e.group.removeAttribute("data-enter");
        }
        if (l.dot && id.startsWith("dot:core:") && !motion.matches && e.revealUntil > ms) staged.add(id.slice("dot:core:".length));
        const isStaged = Boolean(l.dotRoute && (Array.isArray(l.dotRoute) ? l.dotRoute.length > 0 && l.dotRoute.every((key2) => staged.has(key2)) : staged.has(l.dotRoute)));
        if (e.staged !== isStaged) {
          e.staged = isStaged;
          if (isStaged) e.group.setAttribute("data-dot-staged", "yes");
          else e.group.removeAttribute("data-dot-staged");
        }
        const hue = l.dot ? "#93f0cd" : l.dim ? "#9889d6" : l.side === 1 ? "#adafff" : "#67daff";
        if (e.dim !== l.dim) {
          e.dim = l.dim;
          e.group.setAttribute("data-dim", l.dim ? "yes" : "no");
        }
        const d = l.dot || l.quietDot ? dotBeamPath(l.a, l.b) : connectorPath(l.a, l.b, l.side, l.small, l.lane);
        const coords = { x1: l.a[0], y1: l.a[1], x2: l.b[0], y2: l.b[1] };
        const key = JSON.stringify([d, hue, l.source, l.dot, coords]);
        if (e.key !== key) {
          e.key = key;
          for (const [k, v] of Object.entries(coords)) e.gradient.setAttribute(k, v);
          e.stops.forEach((st, i) => {
            st.setAttribute("stop-color", hue);
            st.setAttribute("stop-opacity", i === 0 && (l.source || l.dot) || i === 2 && l.dot ? "0" : i === 1 ? "0.92" : "1");
          });
          for (const path of [...e.layers, e.trail, e.pulse]) path.setAttribute("d", d);
        }
        const visible = l.kind !== 0 && (l.dot ? dotReady : ready) && !l.dim && live++ < 16;
        const pulseKey = visible ? String(l.kind) : "off";
        if (e.pulseKey !== pulseKey) {
          e.pulseKey = pulseKey;
          for (const packet of [e.trail, e.pulse]) {
            packet.style.display = visible ? "" : "none";
            packet.style.animationDirection = l.kind < 0 ? "reverse" : "normal";
          }
        }
      }
      for (const n of mapKids) {
        const waiting = n.dataset.dotTask === "yes" && staged.has(n.dataset.id) && n.dataset.providerActive !== "yes" && n.dataset.roleTask !== "yes";
        if (waiting && n.dataset.dotStage !== "waiting") n.dataset.dotStage = "waiting";
        else if (!waiting && n.dataset.dotStage !== void 0) delete n.dataset.dotStage;
      }
      initialized = true;
      wasReady = ready;
      if (ms < followUntil && !motion.matches) queue();
    }
    new MutationObserver((records) => {
      if (!motion.matches && records.some((r) => r.type === "attributes" && ["data-state", "data-depth", "data-dot-task", "data-dot-plan", "data-dot-plans", "data-dot-streams", "data-dot-independent", "data-dot-stream-epochs", "data-dot-proof", "data-role-task", "data-role-plan", "data-role-plans", "data-provider-active"].includes(r.attributeName))) followUntil = performance.now() + 720;
      queue();
    }).observe(document.getElementById("root"), { childList: true, subtree: true, attributes: true, attributeFilter: ["data-state", "data-depth", "data-dot-task", "data-dot-plan", "data-dot-plans", "data-dot-streams", "data-dot-independent", "data-dot-stream-epochs", "data-dot-proof", "data-role-task", "data-role-plan", "data-role-plans", "data-provider-active", "data-plans", "data-motion-ready", "data-dot-observation"] });
    window.addEventListener("resize", queue);
    const depthMotion = (event) => {
      const card = event.target?.closest?.(".mapNode,.mapPlan");
      if (!card || !scene?.contains(card) || event.relatedTarget?.nodeType === 1 && card.contains(event.relatedTarget) || motion.matches || document.hidden) return;
      followUntil = performance.now() + 720;
      queue();
    };
    for (const type of ["pointerover", "pointerout", "focusin", "focusout"]) document.addEventListener(type, depthMotion);
    document.addEventListener("map-geometry-motion", () => {
      if (!motion.matches && !document.hidden) {
        followUntil = performance.now() + 1260;
        queue();
      }
    });
    const visibility = () => {
      document.querySelector(".ahpc.mapped")?.classList.toggle("map-motion-paused", document.hidden);
      if (document.hidden) {
        cancelAnimationFrame(frame);
        frame = 0;
        followUntil = 0;
        reset();
      } else {
        initialized = false;
        wasReady = false;
        queue();
      }
    };
    document.addEventListener("visibilitychange", visibility);
    motion.addEventListener("change", () => {
      followUntil = 0;
      reset();
      queue();
    });
    window.addEventListener("pagehide", () => {
      cancelAnimationFrame(frame);
      frame = 0;
      reset();
    });
    window.addEventListener("pageshow", queue);
    queue();
  })();
}
// Annotate the CommonJS export names for ESM import in node:
0 && (module.exports = {
  Coordination,
  Core,
  CoreRoleNodes,
  DotCoordinatorNode,
  MapRoleNode,
  RoleStrip,
  RoleView,
  TaskRoleNodes,
  buildCoordination,
  buildMapModel,
  completeMotionSnapshot,
  completeOpenSnapshot,
  completePlanSnapshot,
  connectorDelta,
  connectorPath,
  dotAttemptRows,
  dotBeamPath,
  dotMembersEnded,
  dotObservationState,
  eligibleRolePlanIds,
  flipVector,
  lastConfirmedDotTasks,
  mapTaskState,
  nestedRoleExecutions,
  partitionPlanCards,
  pollVisible,
  projectDotEpochs,
  resolveDotObservation,
  selectMapRoles,
  staleDotNotice,
  transitionDelta,
  useDotPresence
});
