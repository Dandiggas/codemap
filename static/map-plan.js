/* CodeMap hybrid (EST-296 plan-first, hybrid UI): the Plan view.

   The server sends every plan of the project in the snapshot (snap.plans):
   numbered steps, the hops between them, the legend and the changes list,
   each step with a live state (planned, building, built, tested, done), its
   col and row, and the plan's source version, drift, branch, head and agent.
   This file draws one plan as the approved hybrid design: a light page, a 3D
   floor with raised slabs, four lamps per step (PLAN, BUILD, TEST, DONE), a
   header with the source chip and counters, and a bottom sheet with Code,
   Diff, Review and Proof side by side.

   Truth first (D13): a snapshot changes data-state at once. The slab lift,
   the lamp fill and the token travel are decoration that follows. During
   Play build the snapshots are held and applied on Back to live.

   Classic script, loaded after changes-panes.js and before the page's own
   script. It uses the page's globals at call time ($, snap, ui,
   serverNow, closePanel, recHead, toast, plural, fillSelect, render,
   writeUrl) and the shared renderers (esc, proofRef, proofUrl, thumbUrl,
   isShot, isDrawing, isClip, isUrl). map.html calls Plan.take(d)
   from render(): true means the plan view drew the page. */
const Plan = (() => {
  const LADDER = ["planned", "building", "built", "tested", "done"];
  const LAMPS = [["planned", "Plan"], ["building", "Build"], ["tested", "Test"], ["done", "Done"]];
  const WORD = {planned: "Planned", building: "Building", built: "Built", tested: "Tested", done: "Done"};
  const RUNS = ["blue", "purple", "grey", "green", "yellow", "red"];
  const SLAB_MIN = 200, HOP_W = 62, WORLD_PAD = 50;
  const ENTRY = [0, 55, 100, 150, 190, 235, 120, 210, 270];
  const RM = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const FINE = window.matchMedia && matchMedia("(hover:hover) and (pointer:fine)").matches;
  const Q = new URLSearchParams(location.search);
  const SETTLE = Q.has("static") || RM;
  const BASE_RX = 26;
  const ICON = {
    out: '<svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.3"><path d="M4.5 2.5h5v5M9.5 2.5 3 9"/></svg>',
    pen: '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3"><path d="M10.6 2.6 13.4 5.4 6 12.8l-3.4.6.6-3.4z"/><path d="M9.2 4l2.8 2.8"/></svg>',
    doc: '<svg width="14" height="15" viewBox="0 0 14 15" fill="none" stroke="currentColor" stroke-width="1.3"><path d="M3 1.5h5l3 3v9H3z"/><path d="M8 1.5v3h3M5 8h4M5 10.5h4"/></svg>',
    lock: '<svg class="lock" width="13" height="14" viewBox="0 0 13 14" fill="none" stroke="currentColor" stroke-width="1.4"><path class="shackle" d="M3.5 6.5V4.5a3 3 0 0 1 6 0v2"/><rect x="1.5" y="6.5" width="10" height="6.5" rx="1.2"/></svg>',
    drift: '<svg width="15" height="14" viewBox="0 0 15 14" fill="none" stroke="currentColor" stroke-width="1.2"><rect x="1" y="1" width="9" height="8" rx="1" stroke-dasharray="2 1.6"/><rect x="5" y="5" width="9" height="8" rx="1" fill="var(--face)"/></svg>',
    play: '<svg width="11" height="12" viewBox="0 0 11 12" fill="currentColor"><path d="M1.5 1.2v9.6c0 .5.5.8.9.5l7.6-4.8c.4-.2.4-.8 0-1L2.4.7c-.4-.3-.9 0-.9.5z"/></svg>',
    stop: '<svg width="11" height="11" viewBox="0 0 11 11" fill="currentColor"><rect x="1" y="1" width="9" height="9" rx="1.5"/></svg>',
    back: '<svg width="13" height="12" viewBox="0 0 13 12" fill="none" stroke="currentColor" stroke-width="1.4"><path d="M5 2 1.5 5.5 5 9M1.5 5.5H8a3.5 3.5 0 0 1 0 7"/></svg>',
    x: '<svg width="12" height="12" viewBox="0 0 12 12" stroke="currentColor" stroke-width="1.4"><path d="M2 2l8 8M10 2 2 10"/></svg>',
    check: '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M1.8 5.2 4 7.4l4.2-4.8"/></svg>',
    skip: '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M2.5 5h5"/></svg>',
    cross: '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M2.5 2.5l5 5M7.5 2.5l-5 5"/></svg>',
    folder: '<svg width="13" height="12" viewBox="0 0 13 12" fill="none" stroke="currentColor" stroke-width="1.2"><path d="M1 2.5c0-.6.4-1 1-1h3l1.2 1.4H11c.6 0 1 .4 1 1V10c0 .6-.4 1-1 1H2c-.6 0-1-.4-1-1z"/></svg>',
    chev: '<svg width="7" height="10" viewBox="0 0 7 10" fill="none" stroke="var(--ink-3)" stroke-width="1.4"><path d="M1.5 1.5 5 5 1.5 8.5"/></svg>',
    cube: '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.3"><path d="M7 1.5 12.5 4.5v5L7 12.5 1.5 9.5v-5z"/><path d="M1.5 4.5 7 7.5l5.5-3M7 7.5v5"/></svg>',
    square: '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.3"><rect x="2" y="2" width="10" height="10" rx="1"/></svg>',
  };

  /* ── pure helpers (tests/map-plan-logic.cjs runs these in a VM) ──── */
  function pad(n){ return String(n).padStart(2, "0"); }
  /* HH:MM when the time is today (local), else "19 Nov, 22:04" */
  function fmtTime(iso, now){
    const d = new Date(iso); if (isNaN(d)) return "";
    const n = now ? new Date(now) : new Date();
    const hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
    if (d.toDateString() === n.toDateString()) return hm;
    return d.getDate() + " " + ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getMonth()] + ", " + hm;
  }
  /* which of the four lamps a state lights; b = the orange, breathing BUILD (D4) */
  function lampOf(state){
    const i = {planned: 0, building: 1, built: 1, tested: 2, done: 3}[state];
    return {i: i === undefined ? 0 : i, b: state === "building"};
  }
  /* the counters: changed steps only (every step when none changes); built counts as Building */
  function countsOf(plan){
    const changed = plan.steps.filter(s => (s.changes || []).length);
    const set = changed.length ? changed : plan.steps;
    const by = states => set.filter(s => states.includes(s.state)).length;
    return {done: by(["done"]), tested: by(["tested"]), building: by(["building", "built"]), planned: by(["planned"]),
            total: set.length, changed: changed.length > 0};
  }
  /* the lowest state over the changed steps (every step when none changes), as the server's plan_state */
  function planStateOf(plan){
    const ladder = ["planned", "building", "built", "tested", "done"];
    const changed = plan.steps.filter(s => (s.changes || []).length);
    const set = changed.length ? changed : plan.steps;
    if (!set.length) return "planned";
    return set.map(s => s.state).reduce((a, b) => ladder.indexOf(a) <= ladder.indexOf(b) ? a : b);
  }
  /* where the build is, for the life strip and the notice: planned until any
     changed step has started, done once all are done, building while any is
     building, else the lowest state (built or tested). plan_state alone (the
     lowest) said "No step has started" while two steps were building.
     Started steps all done with others still planned is mid-build, never
     done (review 1: it said "All steps done" with a step not started). */
  function stageOf(plan){
    const ladder = ["planned", "building", "built", "tested", "done"];
    const changed = plan.steps.filter(s => (s.changes || []).length);
    const set = changed.length ? changed : plan.steps;
    if (!set.length || set.every(s => s.state === "planned")) return "planned";
    if (set.every(s => s.state === "done")) return "done";
    if (set.some(s => s.state === "building")) return "building";
    const started = set.filter(s => s.state !== "planned").map(s => s.state);
    const low = started.reduce((a, b) => ladder.indexOf(a) <= ladder.indexOf(b) ? a : b);
    return low === "done" ? "building" : low;
  }
  /* the life strip's lit item for a plan state */
  function lifeOf(state){
    return state === "planned" ? "locked" : state === "done" ? "done" : "build";
  }
  function driftCount(plan){
    return plan.steps.filter(s => s.drift).length + (plan.unplanned || []).length + (plan.unplanned_more || 0);
  }
  function stepLabel(s){ return s.n != null ? String(s.n).padStart(2, "0") : "side step"; }
  /* the notice sentence (HTML) for a plan, from its display states */
  function noticeOf(plan){
    const v = (plan.source || {}).version || 1, st = stageOf(plan), c = countsOf(plan);
    const lbl = s => s.n != null ? String(s.n).padStart(2, "0") : "side step";
    if (st === "planned") return "Plan v" + v + " is locked. No step has started.";
    if (st === "building") {
      const b = plan.steps.filter(s => s.state === "building").sort((a, z) => (z.last_touch || 0) - (a.last_touch || 0))[0];
      return b ? "The agent is building step <b>" + lbl(b) + "</b> · " + esc(b.title)
               : c.done + " of " + c.total + " changed steps done against plan v" + v + ".";
    }
    if (st === "built" || st === "tested") {
      const changed = plan.steps.filter(s => (s.changes || []).length);
      const at = (changed.length ? changed : plan.steps).find(s => s.state === st);
      return "Step <b>" + (at ? lbl(at) : "") + "</b> is " + st + ". " + c.done + " of " + c.total + " changed steps done.";
    }
    /* the counters' count: the changed steps (every step when none changes);
       a context step still planned is not done (review 2: "All 9 steps done" with 6 done) */
    const k = plan.steps.filter(s => s.drift).length + (plan.unplanned || []).length + (plan.unplanned_more || 0);
    const every = plan.steps.every(s => s.state === "done");
    return "<b>All " + (every ? plan.steps.length : c.total) + (every ? "" : " changed") + " steps done</b> against plan v" + v + "." +
      (k ? " " + k + " drift to review." : "");
  }
  /* how a hop is drawn: main (between adjacent main steps, left to right),
     side-down / side-up (a side step and its parent, or the slab right above
     it in its column), or x (a path over the floor) */
  function hopKind(plan, hop){
    const a = plan.steps.find(s => s.id === hop.from), b = plan.steps.find(s => s.id === hop.to);
    if (!a || !b) return "x";
    if (a.row === 0 && b.row === 0 && b.col === a.col + 1) return "main";
    const pair = (side, other) => side.row > 0 && (side.under === other.id && other.row === 0 && side.row === 1 ||
                                                   other.col === side.col && other.row === side.row - 1);
    if (pair(b, a)) return "side-down";
    if (pair(a, b)) return "side-up";
    return "x";
  }
  /* Play build's order: main steps by n, each side step right after its parent */
  function playOrder(plan){
    const main = plan.steps.filter(s => s.n != null).sort((a, b) => a.n - b.n);
    const out = [];
    for (const m of main) {
      out.push(m.id);
      plan.steps.filter(s => s.n == null && s.under === m.id).forEach(s => out.push(s.id));
    }
    plan.steps.filter(s => !out.includes(s.id)).forEach(s => out.push(s.id));
    return out;
  }
  /* "Proven at <sha>" against the plan's head; the time when the proof has no commit (D9) */
  function proofFooter(rec, plan, step){
    const proof = rec.proof || {}, at = proof.at_commit, when = proof.verified_at, head = plan.head || "";
    const t = when ? fmtTime(when) : (rec.date || "");
    if (!at) return '<span>Proven at</span><span class="sha-t">' + esc(t || "time not stamped") + '</span>';
    const short = at.slice(0, 7);
    const differ = !!head && !head.startsWith(short) && !short.startsWith(head);
    const old = !!step.edited_after_proof && differ;
    return '<span>Proven at</span><span class="sha' + (old ? ' old' : '') + '" data-sha="' + esc(short) + '" title="Commit the tests ran against">' + esc(short) + '</span>' +
      (differ ? '<span>head is</span><span class="sha" data-sha="' + esc(head) + '" title="The checkout\'s commit now">' + esc(head) + '</span>'
              : (t ? '<span>' + esc(t) + '</span>' : ''));
  }
  /* a captured payload with its secrets shown as chips: [REDACTED:x], <REDACTED:x>, [redacted: x] */
  function redactHtml(text){
    const chip = w => '<span class="red" title="Secret removed before saving">redacted · ' + w.trim() + '</span>';
    return esc(text)
      .replace(/\[REDACTED:([^\]]+)\]/g, (m, w) => chip(w))
      .replace(/&lt;REDACTED:(.+?)&gt;/g, (m, w) => chip(w))
      .replace(/\[redacted:([^\]]+)\]/gi, (m, w) => chip(w));
  }

  /* ── state ──────────────────────────────────────────── */
  let structSig = "", drawnTicket = null, pulseTimer = null, flat = Q.get("flat") === "1";
  let openId = null, highlight = false, playing = false, playGen = 0, firstOpenDone = false, playStarted = false;
  const cur = {};           /* the display state per step: the snapshot's, or Play build's */
  let prev = {};            /* the last snapshot's state per step, to see an advance */
  let held = null;          /* Play build's frozen {plan, records, invalid}: the floor, top bar and sheet read it
                               until Back to live applies the newest snapshot (D13, review 3) */

  const plan = () => held ? held.plan : snap && (snap.plans || []).find(p => p.ticket === ui.plan);
  const snapRecords = () => (held ? held.records : snap && snap.records) || [];
  const stepOf = id => { const p = plan(); return p && p.steps.find(s => s.id === id); };
  const runOf = (p, s) => (p.legend.runs || []).find(r => r.id === s.runs) || {colour: "grey", label: s.runs};
  const runVar = c => "var(--run-" + (RUNS.includes(c) ? c : "grey") + ")";
  /* a listed file owns itself, a listed folder the files under it; never a sibling (sources/map_plan.owns) */
  const owns = (f, path) => { f = String(f).replace(/^\/+|\/+$/g, ""); path = String(path).replace(/^\/+|\/+$/g, ""); return !!f && (path === f || path.startsWith(f + "/")); };
  const pulsingStep = s => s.last_touch != null && serverNow() - s.last_touch < (snap.pulse_seconds || 8);
  const shown = p => ({...p, steps: p.steps.map(s => ({...s, state: cur[s.id] || s.state}))});
  const version = p => (p.source || {}).version || 1;
  const wait = (ms, gen) => new Promise(r => setTimeout(r, RM ? Math.min(ms, 160) : ms)).then(() => { if (gen !== playGen) throw "stopped"; });

  /* real spring curves as CSS linear(): transitions stay interruptible and still feel physical */
  function springCurve(zeta, w, n = 56){
    const wd = w * Math.sqrt(1 - zeta * zeta), pts = [];
    for (let i = 0; i <= n; i++) { const t = i / n; pts.push((1 - Math.exp(-zeta * w * t) * (Math.cos(wd * t) + (zeta * w / wd) * Math.sin(wd * t))).toFixed(4)); }
    pts[n] = "1"; return "linear(" + pts.join(",") + ")";
  }
  if (CSS.supports && CSS.supports("transition-timing-function", "linear(0, 1)")) {
    document.body.style.setProperty("--spring-slab", springCurve(.62, 9.5));
    document.body.style.setProperty("--spring-sheet", springCurve(.78, 8.5));
  }

  /* ── the view ───────────────────────────────────────── */
  /* Modules when the developer chose it or the project has no plan; else Plan, on the plan in the URL or the newest */
  const projectViews=["brief","system","infra","journeys","ci","history"];
  function resolve(d){
    const plans = d.plans || [];
    if (ui.plan && !plans.some(p => p.ticket === ui.plan)) ui.plan = "";
    if (!ui.plan && plans.length) ui.plan = plans[0].ticket;
    if (projectViews.includes(ui.view)) return ui.view;
    return ui.view !== "modules" && plans.length ? "plan" : "modules";
  }
  function controls(d, view){
    const plans = d.plans || [];
    document.body.classList.toggle("view-plan", view === "plan");
    document.body.classList.toggle("view-modules", view === "modules");
    const overview = projectViews.includes(view);
    document.body.classList.toggle("view-overview", overview);
    $("#overview").hidden = !overview;
    const tab = view === "modules" ? (ui.step && !ui.locate ? "plan" : "system") : view;
    document.documentElement.classList.toggle("view-plan", view === "plan");
    document.querySelectorAll("#m-view button[data-view]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.view === tab)));
    fillSelect($("#m-plan"), plans.map(p => [p.ticket, p.ticket + " · " + p.title + " · " + p.plan_state]), ui.plan);
    $("#m-plan").disabled = plans.length < 2;
    $("#m-plan-wrap").hidden = plans.length < 2;
  }

  /* render() hands every snapshot here first */
  function take(d, first){
    init();
    if (first) { structSig = ""; drawnTicket = null; prev = {}; closeSheet(true); stopPlay(); resetCam(); }
    if (playing) return true;                         /* held, plan list and view included: Back to live applies the newest snapshot (D13) */
    const view = resolve(d);
    controls(d, view);
    if (projectViews.includes(view)) {
      clear(); closePanel();
      ProjectViews.render(d, view);
      return true;
    }
    ProjectViews.reset();
    if (view !== "plan") { clear(); return false; }
    closePanel();
    $("#empty").hidden = true; $("#empty").dataset.kind = "";
    const p = plan();
    topBar(p, d);
    draw(p);
    if (openId) { if (stepOf(openId)) fillSheet(false); else closeSheet(true); }
    afterFirst(p);
    if (typeof PlanChecks !== "undefined") PlanChecks.sync(d,p);
    return true;
  }
  /* the plan's branch, agent, count and read errors: the snapshot's, or the held one's during Play build */
  function topBar(p, d){
    $("#m-branch").textContent = p.branch || "detached";
    $("#m-agent").textContent = p.agent || "none yet";
    $("#m-count").textContent = plural(p.steps.length, "step", "steps") + " · " + p.plan_state;
    $("#plan-notes").innerHTML = (d.invalid || []).filter(i => i.kind === "plan").map(i => '<div class="note" data-invalid="plan">Plan ' +
      esc(i.file) + " could not be read: " + esc((i.errors || []).slice(0, 2).join("; ")) + "</div>").join("");
  }
  /* after the module view drew: say when the project has no plan */
  function after(d){
    $("#empty").dataset.kind = "";
    if ((d.plans || []).length || !d.modules.length) return;
    $("#empty").hidden = false; $("#empty").dataset.kind = "noplan";
    $("#empty").textContent = "No plan yet: scripts/map-plan.py new --ticket <TICKET> --from-md <plan.md>";
  }
  function clear(){
    closeSheet(true); stopPlay(); stopLoop();
    if (structSig === "") return;
    structSig = ""; drawnTicket = null; prev = {};
    $("#world3d").innerHTML = ""; clearTimeout(pulseTimer);
  }
  function choose(name){
    const step = openId || (ui.stepPlan === ui.plan && stepOf(ui.step) ? ui.step : "");
    const back = name === "plan" && step;
    ui.view = [...projectViews,"modules"].includes(name) ? name : "";
    ui.step = ui.view ? step : "";
    ui.stepPlan = ui.step ? ui.plan : "";
    ui.locate = false;
    if (step) ui.ticket = "";
    closePanel(); closeSheet(true); stopPlay();
    structSig = ""; drawnTicket = null;
    if (snap) {
      const d = snap; snap = null; render(d);
      if (back && stepOf(back)) openSheet(back);
    }
  }
  function pick(ticket){
    if (ticket !== ui.plan) { ui.step = ""; ui.stepPlan = ""; ui.locate = false; }
    ui.plan = ticket; closeSheet(true); stopPlay();
    if (snap) { const d = snap; snap = null; render(d); }
  }
  /* ?open=, ?play=1 once, after the first draw */
  function afterFirst(p){
    if (!firstOpenDone && Q.get("open")) {
      firstOpenDone = true;
      const id = Q.get("open");
      setTimeout(() => {
        if (plan()?.ticket !== p.ticket || !stepOf(id)) return;
        openSheet(id, {proof: Q.get("col") === "proof"});
        if (Q.get("col") === "history") showHistory();
      }, SETTLE ? 0 : 900);
    }
    if (!playStarted && Q.get("play") === "1") { playStarted = true; setTimeout(play, 600); }
  }

  /* ── drawing ────────────────────────────────────────── */
  /* the grid's shape: a step added, removed or moved, or new text, rebuilds it */
  function structOf(p){
    return JSON.stringify([p.ticket, p.steps.map(s => [s.id, s.n, s.under, s.col, s.row, s.title, s.does, s.payload, s.runs, s.changes]),
                           p.hops, p.legend]);
  }
  /* rebuild the grid when its shape changed. A new ticket gets the entrance;
     the same ticket rebuilt (a live edit, Back to live) stands at once: its
     slabs leave .pre now, or they would stay flat at --z 1 (review 1). */
  function ensureGrid(p){
    const sig = structOf(p);
    if (sig === structSig) return false;
    const fresh = drawnTicket !== p.ticket;
    build(p); structSig = sig; drawnTicket = p.ticket;
    if (fresh) entrance(p);
    else $("#world3d").querySelectorAll(".node.pre").forEach(n => n.classList.remove("pre"));
    return true;
  }
  function draw(p){
    const fresh = drawnTicket !== p.ticket;
    ensureGrid(p);
    const advanced = [];
    p.steps.forEach(s => {
      if (prev[s.id] && LADDER.indexOf(s.state) > LADDER.indexOf(prev[s.id])) advanced.push(s);
      cur[s.id] = s.state;
    });
    paint(p);
    if (!fresh && advanced.length && !RM) travel(advanced[advanced.length - 1]).then(startLoop);
    else if (fresh) { if (SETTLE) startLoop(); else setTimeout(startLoop, 700); }
    else startLoop(true);
    prev = Object.fromEntries(p.steps.map(s => [s.id, s.state]));
    schedule();
  }

  const mainSteps = p => p.steps.filter(s => s.row === 0).sort((a, b) => a.col - b.col);
  function columns(p){ return Math.max(1, ...p.steps.map(s => s.col + 1)); }
  function template(cols){
    return cols > 1 ? "repeat(" + (cols - 1) + ", minmax(" + SLAB_MIN + "px, 1fr) " + HOP_W + "px) minmax(" + SLAB_MIN + "px, 1fr)" : "minmax(" + SLAB_MIN + "px, 1fr)";
  }
  function lampsHtml(){
    return '<div class="meter" role="img" aria-label="State">' + LAMPS.map(([k, l]) => '<span class="lamp" data-k="' + k + '"><span>' + l + '</span></span>').join("") + '</div>';
  }
  function slabHtml(p, s){
    const run = runOf(p, s), chg = s.changes.length > 0;
    const pay = String(s.payload || "").split("\n").slice(0, 8).join("\n");
    const sample = pay.split("\n").map(line => line.trim()).find(line => /[^{}[\]\s,]/.test(line));
    const st = LADDER.includes(s.state) ? s.state : "planned";      /* a rebuild starts at the live state, never re-rises */
    return '<div class="node' + (SETTLE ? '' : ' pre') + '" data-step="' + esc(s.id) + '" data-row="' + s.row + '" data-col="' + s.col + '" style="grid-row:1;grid-column:' + (s.col * 2 + 1) + '">' +
      '<div class="foot"><span class="fl"></span></div>' +
      '<div class="slab ' + st + (chg ? ' chg' : '') + '" data-step="' + esc(s.id) + '" data-state="' + st + '" role="button" tabindex="0" aria-label="Open ' + esc(s.title) + '">' +
      '<span class="shadow"></span><span class="side s-b"></span><span class="side s-l"></span><span class="side s-r"></span><span class="side s-f"></span>' +
      '<span class="pf" title="Open the proof">' + ICON.check + '<span>Proof</span></span>' +
      '<div class="top">' + (s.n != null ? '<span class="num">' + pad(s.n) + '</span>' : '') +
      '<span class="where" title="' + esc(run.label) + '" style="--c:' + runVar(run.colour) + '"><i></i><span>' + esc(String(run.label || "").split(" (")[0]) + '</span></span>' +
      (chg ? '<span class="delta">Δ ' + esc(s.changes.join(", ")) + '</span>' : '') + '</div>' +
      '<div class="title">' + esc(s.title) + '</div>' +
      (s.does ? '<div class="does">' + esc(s.does) + '</div>' : '') +
      (sample ? '<code class="sample" dir="auto">' + esc(sample) + '</code>' : '') +
      (pay ? '<pre class="pay">' + esc(pay) + '</pre>' : '') +
      lampsHtml() + '<div class="flags"></div></div></div>';
  }
  function hopAttrs(h){ return ' data-hop="' + esc(h.from + ">" + h.to) + '" data-from="' + esc(h.from) + '" data-to="' + esc(h.to) + '" data-label="' + esc(h.label) + '"'; }

  function build(p){
    const choices = $("#history-step div");
    const items = p.steps.map(s => '<button type="button" data-history="' + esc(s.id) + '">' +
      esc(stepLabel(s)) + ' · ' + esc(s.title) + '</button>').join("");
    if (choices.dataset.items !== items) {
      const focused = choices.contains(document.activeElement) && document.activeElement.dataset.history;
      choices.innerHTML = items;
      choices.dataset.items = items;
      if (focused) (choices.querySelector('[data-history="' + CSS.escape(focused) + '"]') ||
        $("#history-step summary")).focus({preventScroll:true});
    }
    const main = mainSteps(p), cols = columns(p), tpl = template(cols);
    const byId = Object.fromEntries(p.steps.map(s => [s.id, s]));
    const used = new Set();
    let h = '<div class="grid main-row" id="mainRow" style="grid-template-columns:' + tpl + '">' +
      '<div class="chan" id="chan"><div class="groove"></div><div class="lit" id="lit"></div><div class="tok" id="tok"></div></div>';
    main.forEach(s => { h += slabHtml(p, s); });
    for (const s of main) {
      const hop = p.hops.find(x => !used.has(x) && x.from === s.id && hopKind(p, x) === "main");
      if (!hop) continue;
      used.add(hop);
      h += '<div class="hop"' + hopAttrs(hop) + ' style="grid-row:1;grid-column:' + (s.col * 2 + 2) + '"><span class="lab">' + esc(hop.label) + '</span>' + ICON.chev + '</div>';
    }
    h += '</div>';
    const rows = [...new Set(p.steps.filter(s => s.row > 0).map(s => s.row))].sort((a, b) => a - b);
    for (const r of rows) {
      const side = p.steps.filter(s => s.row === r).sort((a, b) => a.col - b.col);
      h += '<div class="grid vhop-row" data-row="' + r + '" style="grid-template-columns:' + tpl + '">';
      for (const s of side) {
        const hop = p.hops.find(x => !used.has(x) && (x.from === s.id || x.to === s.id) && hopKind(p, x).startsWith("side") &&
                                    (x.to === s.id ? hopKind(p, x) === "side-down" : hopKind(p, x) === "side-up"));
        if (hop) used.add(hop);
        const kind = hop ? (hopKind(p, hop) === "side-down" ? "down" : "up") : "none";
        h += '<div class="vhop ' + kind + '"' + (hop ? hopAttrs(hop) : '') + ' style="grid-row:1;grid-column:' + (s.col * 2 + 1) + '"><div class="v"></div>' +
          (hop ? '<span>' + esc(hop.label) + '</span>' : '') + '</div>';
      }
      h += '</div><div class="grid side-row" data-row="' + r + '" style="grid-template-columns:' + tpl + '">' + side.map(s => slabHtml(p, s)).join("") + '</div>';
    }
    const rest = p.hops.filter(x => !used.has(x) && byId[x.from] && byId[x.to]);
    h += '<svg class="xhops" id="xhops" aria-hidden="true">' + rest.map(x => '<g class="xh"' + hopAttrs(x) + '><path class="xhop"' + hopAttrs(x) + '/>' +
      '<g class="xlab"><rect rx="3"/><text text-anchor="middle">' + esc(x.label) + '</text></g></g>').join("") + '</svg>';
    const world = $("#world3d");
    world.innerHTML = h;
    world.style.width = "max(100%, " + (cols * SLAB_MIN + (cols - 1) * HOP_W + WORLD_PAD) + "px)";
    layoutX();
  }
  /* a box in world coordinates, from offsets (the 3D transform never moves them) */
  function boxIn(el){
    const world = $("#world3d"); let x = 0, y = 0, e = el;
    while (e && e !== world) { x += e.offsetLeft; y += e.offsetTop; e = e.offsetParent; }
    return {x, y, w: el.offsetWidth, h: el.offsetHeight};
  }
  function edge(a, toward){
    const cx = a.x + a.w / 2, cy = a.y + a.h / 2, dx = toward.x - cx, dy = toward.y - cy;
    if (!dx && !dy) return {x: cx, y: cy};
    const k = Math.min(Math.abs((a.w / 2 + 6) / (dx || 1e-9)), Math.abs((a.h / 2 + 6) / (dy || 1e-9)));
    return {x: cx + dx * k, y: cy + dy * k};
  }
  /* the hops that are neither main nor side: paths over the floor, labels at the middle */
  function layoutX(){
    const svg = $("#xhops"), world = $("#world3d"); if (!svg) return;
    svg.setAttribute("width", world.scrollWidth); svg.setAttribute("height", world.scrollHeight);
    svg.querySelectorAll("g.xh").forEach(g => {
      const a = world.querySelector('.node[data-step="' + CSS.escape(g.dataset.from) + '"]'), b = world.querySelector('.node[data-step="' + CSS.escape(g.dataset.to) + '"]');
      if (!a || !b) return;
      const ra = boxIn(a), rb = boxIn(b);
      const p1 = edge(ra, {x: rb.x + rb.w / 2, y: rb.y + rb.h / 2}), p2 = edge(rb, {x: ra.x + ra.w / 2, y: ra.y + ra.h / 2});
      const ang = Math.atan2(p2.y - p1.y, p2.x - p1.x), hx = p2.x - 7 * Math.cos(ang), hy = p2.y - 7 * Math.sin(ang);
      g.querySelector("path").setAttribute("d", "M" + p1.x + " " + p1.y + " L" + p2.x + " " + p2.y +
        " M" + (hx - 4 * Math.sin(ang)) + " " + (hy + 4 * Math.cos(ang)) + " L" + p2.x + " " + p2.y + " L" + (hx + 4 * Math.sin(ang)) + " " + (hy - 4 * Math.cos(ang)));
      const t = g.querySelector("text"), mx = (p1.x + p2.x) / 2, my = (p1.y + p2.y) / 2;
      t.setAttribute("x", mx); t.setAttribute("y", my + 4);
      const w = t.getComputedTextLength ? t.getComputedTextLength() + 12 : 60;
      const r = g.querySelector("rect");
      r.setAttribute("x", mx - w / 2); r.setAttribute("y", my - 9); r.setAttribute("width", w); r.setAttribute("height", 18);
    });
  }

  /* ── painting: states, lamps, flags, the summary ────── */
  function paintStep(p, s, st, delay){
    const node = $("#world3d").querySelector('.node[data-step="' + CSS.escape(s.id) + '"]'); if (!node) return;
    const slab = node.querySelector(".slab"), v = version(p);
    slab.style.transitionDelay = delay && !RM ? delay + "ms" : "";
    if (delay && !RM) setTimeout(() => { slab.style.transitionDelay = ""; }, delay + 700);
    slab.classList.remove(...LADDER); slab.classList.add(st);
    slab.dataset.state = st;
    slab.classList.toggle("sel", openId === s.id);
    paintMeter(slab.querySelector(".meter"), st);
    const drifted = !!s.drift && st !== "planned";
    node.classList.toggle("drifted", drifted);
    node.querySelector(".foot .fl").textContent = "Plan v" + v;
    const f = [];
    if (s.pulse !== false && pulsingStep(s) && st === "building" && !playing) f.push('<span class="flag agent">✎ ' + esc(s.pulse_agent || "an agent") + '</span>');
    if (s.edited_after_proof && !playing) f.push('<span class="flag warn">Edited since proof</span>');
    if (drifted) f.push('<span class="flag dr">' + ICON.drift + 'Drifts from plan v' + v + '</span>');
    const flags = slab.querySelector(".flags"), html = f.join("");
    if (flags.dataset.html !== html) { flags.innerHTML = html; flags.dataset.html = html; }
    const pf = slab.querySelector(".pf"), on = !playing && (st === "tested" || st === "done"), stale = on && !!s.edited_after_proof && !playing;
    pf.classList.toggle("on", on); pf.classList.toggle("stale", stale);
    pf.lastElementChild.textContent = stale ? "Proof · stale" : "Proof";
    slab.setAttribute("aria-label", "Open " + s.title + " (" + st + (on ? stale ? ", proof is stale" : ", has proof" : "") + ")");
  }
  function paintMeter(m, st){
    if (!m) return;
    const {i, b} = lampOf(st);
    m.setAttribute("aria-label", "State: " + WORD[st]);
    m.querySelectorAll(".lamp").forEach((l, k) => { l.classList.toggle("on", k === i); l.classList.toggle("past", k < i); l.classList.toggle("b", k === i && b); });
  }
  function setCount(k, v){
    const box = $("#ro-" + k); if (!box) return;
    const old = box.lastElementChild, txt = pad(v);
    box.dataset.v = txt; box.closest(".ro").classList.toggle("on", v > 0);
    if (old && old.textContent === txt) return;
    const nu = document.createElement("span"); nu.textContent = txt;
    if (RM || !old) { box.textContent = ""; box.appendChild(nu); return; }
    nu.className = "in"; box.appendChild(nu);
    requestAnimationFrame(() => requestAnimationFrame(() => { nu.className = ""; old.className = "out"; setTimeout(() => old.remove(), 260); }));
  }
  function notice(html){
    const sp = $("#notice span");
    if (sp.dataset.html === html) return;
    sp.dataset.html = html;
    if (RM || !sp.innerHTML) { sp.innerHTML = html; return; }
    sp.classList.add("swap"); clearTimeout(notice.t);
    notice.t = setTimeout(() => { sp.innerHTML = html; sp.classList.remove("swap"); }, 170);
  }
  function setLife(k, p){
    const at = ["sketch", "locked", "build", "done"].indexOf(k);
    document.querySelectorAll("#life li").forEach((li, i) => { li.classList.toggle("on", i === at); li.classList.toggle("past", i < at); li.classList.toggle("b", i === at && k === "build"); });
    const lock = $("#life .lock"); if (lock) lock.classList.toggle("open", at < 1);
    if (p) { const c = countsOf(shown(p)); $('#life li[data-k="build"] small').textContent = (c.done + c.tested) + " of " + c.total; }
  }

  function paint(p, opts = {}){
    const view = shown(p);
    p.steps.forEach((s, i) => paintStep(p, s, cur[s.id] || s.state, opts.stagger ? i * opts.stagger : 0));
    paintHead(p);
    paintSummary(p, opts);
    paintLower(p);
  }
  function paintSummary(p, opts = {}){
    const view = shown(p), c = countsOf(view);
    $("#plan-cap").textContent = (c.changed ? "Changed steps · " : "Steps · ") + c.total;
    for (const k of ["done", "tested", "building", "planned"]) {
      setCount(k, c[k]);
      const part = $("#progress ." + k);
      part.style.flexGrow = c[k];
      part.hidden = !c[k];
    }
    if (!opts.keepLife) setLife(lifeOf(stageOf(view)), p);
    else $('#life li[data-k="build"] small').textContent = (c.done + c.tested) + " of " + c.total;
    if (!opts.keepNotice) notice(noticeOf(view));
    const d = p.steps.filter(s => s.drift).length, u = (p.unplanned || []).length + (p.unplanned_more || 0), btn = $("#driftBtn");
    btn.hidden = !d && !u;
    btn.dataset.steps = d; btn.dataset.files = u;
    btn.innerHTML = ICON.drift + '<span>' + (d ? '<u>' + d + ' step' + (d === 1 ? '' : 's') + '</u> ' + (d === 1 ? 'drifts' : 'drift') + ' from plan v' + version(p) : '') +
      (u ? (d ? ' · ' : '') + '<u>' + u + ' file' + (u === 1 ? '' : 's') + '</u> outside the plan' : '') + '</span>';
    const rows = p.changes.map(ch => {
      const states = view.steps.filter(s => s.changes.includes(ch.n)).map(s => s.state);
      const st = states.length ? states.reduce((a, b) => LADDER.indexOf(a) <= LADDER.indexOf(b) ? a : b) : "planned";
      return '<tr data-n="' + esc(ch.n) + '" data-state="' + st + '"><td class="n"><span>Δ ' + esc(ch.n) + '</span></td><td class="t"><b>' + esc(ch.text) + '</b>' +
        (ch.benefit ? '<div>Who benefits: ' + esc(ch.benefit) + '</div>' : '') + '</td><td class="s ' + st + '"><i></i>' + st + '</td></tr>';
    }).join("");
    const t = $("#changes");
    if (t.dataset.html !== rows) { t.innerHTML = rows; t.dataset.html = rows; }
  }
  function sourceChip(p){
    const s = p.source || {}, v = version(p), t = fmtTime(s.committed_at || p.written_at);
    if (s.kind === "excalidraw") {
      const href = "/api/map/drawing?repo=" + encodeURIComponent(p._source.repo) + "&ticket=" + encodeURIComponent(p.ticket);
      return '<a class="src press" id="plan-src" href="' + esc(href) + '" target="_blank" rel="noopener" title="Open ' + esc(s.file) + ' in Excalidraw">' + ICON.pen +
        '<span>Plan committed from Excalidraw</span><b>' + esc(s.file) + '</b><span class="sep"></span><span class="v">v' + v + '</span><span class="sep"></span><span>committed ' + esc(t) + '</span>' + ICON.out + '</a>';
    }
    if (s.kind === "plan_md")
      return '<span class="src" id="plan-src" title="' + esc(s.plan_md) + '">' + ICON.doc + '<span>Plan committed from plan.md</span><b>' + esc(s.file) + '</b><span class="sep"></span><span class="v">v' + v +
        '</span><span class="sep"></span><span>committed ' + esc(t) + '</span></span>';
    return '<span class="src" id="plan-src">' + ICON.doc + '<span>Plan written with map-plan.py</span><span class="sep"></span><span class="v">v' + v + '</span><span class="sep"></span><span>written ' + esc(t) + '</span></span>';
  }
  function paintHead(p){
    const s = p.source || {};
    const by = String(s.committed_by || p.written_by || "").replace(/\s*\((Excalidraw|plan\.md|CLI)\)$/i, "");
    const tool = s.kind === "excalidraw" ? "Excalidraw" : s.kind === "plan_md" ? "plan.md" : "map-plan.py";
    const meta = [(s.kind === "excalidraw" ? "Sketched" : "Written") + (by ? " by " + by : "") + (s.kind === "cli" ? " with " : " in ") + tool,
      "locked " + fmtTime(s.committed_at || p.written_at),
      ...(p.agent ? ["built by " + p.agent] : []),
      plural(p.steps.filter(x => x.n != null).length, "step", "steps"), plural(p.steps.filter(x => x.n == null).length, "side step", "side steps"),
      plural(p.hops.length, "hop", "hops"), plural(p.changes.length, "change", "changes")].join(" · ");
    const sig = JSON.stringify([p.ticket, p.title, p.subtitle, s, meta]);
    const head = $("#plan .head");
    if (head.dataset.sig === sig) return;
    head.dataset.sig = sig;
    $("#plan-ticket").textContent = p.ticket;
    $("#plan-src").outerHTML = sourceChip(p);
    $("#plan-title").textContent = p.title;
    $("#plan-sub").textContent = p.subtitle || "";
    $("#plan-meta").textContent = meta;
    const v = version(p);
    $('#life li[data-k="sketch"] small').textContent = s.kind === "excalidraw" ? "Excalidraw" : s.kind === "plan_md" ? "plan.md" : "CLI";
    $('#life li[data-k="locked"] small').textContent = "v" + v + " · " + fmtTime(s.committed_at || p.written_at).replace(/^.*, /, "");
    $("#mark-drift").textContent = "Off its outline: drifts from plan v" + v;
  }
  function paintLower(p){
    const sig = JSON.stringify([p.legend, p.sources, p.unplanned, p.unplanned_more]);
    const lower = $("#plan .lower");
    if (lower.dataset.sig === sig) return;
    lower.dataset.sig = sig;
    $("#legend-title").textContent = (p.legend.title || "Where it runs").replace(/^Colour = /i, "");
    $("#legend").innerHTML = (p.legend.runs || []).map(r => '<li class="swatch" data-run="' + esc(r.id) + '"><span class="sq" style="--c:' + runVar(r.colour) + '"></span>' + esc(r.label) + '</li>').join("");
    $("#legend-note").textContent = p.legend.note || "";
    const un = p.unplanned || [], u = $("#unplanned");
    u.hidden = !un.length;
    const row = r => '<tr data-file="' + esc(r.file) + '"><td class="p">' + esc(r.file) + '</td><td class="c">' + esc(r.change || "listed") +
      '</td><td class="t"><div>' + esc(r.reason) + (r.checkout ? ' · in ' + esc(r.checkout) : '') + '</div></td></tr>';
    /* the first 8 rows show; the rest fold, so a big record never buries the change list */
    u.innerHTML = un.length ? '<h2>Outside the plan · ' + (un.length + (p.unplanned_more || 0)) + '</h2><table>' + un.slice(0, 8).map(row).join("") + '</table>' +
      (un.length > 8 ? '<details class="fold"><summary>Show ' + (un.length - 8) + ' more</summary><table>' + un.slice(8).map(row).join("") + '</table></details>' : '') +
      (p.unplanned_more ? '<p class="more">+' + p.unplanned_more + ' more</p>' : '') : "";
    $("#plan-sources").textContent = p.sources ? "Sources: " + p.sources : "";
  }
  /* a building step says who is editing only while the edit is fresh */
  function schedule(){
    clearTimeout(pulseTimer);
    const p = plan(); if (!p) return;
    const ends = p.steps.filter(pulsingStep).map(s => s.last_touch + (snap.pulse_seconds || 8) - serverNow());
    if (!ends.length) return;
    pulseTimer = setTimeout(() => { const q = plan(); if (q && document.body.classList.contains("view-plan") && !playing) { q.steps.forEach(s => paintStep(q, s, cur[s.id] || s.state)); schedule(); } },
      Math.max(50, Math.min(...ends) * 1000 + 30));
  }

  /* first paint of a plan: footprints first, then the slabs rise in a short, uneven stagger */
  function entrance(p){
    const nodes = [...$("#world3d").querySelectorAll(".node")];
    if (SETTLE) { nodes.forEach(n => n.classList.remove("pre")); for (const k in cam) { cam[k][0] = targets()[k]; cam[k][1] = 0; } paintCam(); return; }
    nodes.forEach((n, i) => {
      const sl = n.querySelector(".slab");
      sl.style.transitionDelay = (280 + (ENTRY[i] !== undefined ? ENTRY[i] : 120 + (i * 37) % 200)) + "ms";
      requestAnimationFrame(() => requestAnimationFrame(() => n.classList.remove("pre")));
      setTimeout(() => { sl.style.transitionDelay = ""; }, 1500);
    });
    cam.rx[0] = BASE_RX + 16; cam.z[0] = -160; kick();
  }

  /* ── channel and token ──────────────────────────────── */
  let tokX = 0, loopAnim = null, litAnim = null, loopKey = "";
  const centerX = id => { const n = $("#world3d").querySelector('.node[data-step="' + CSS.escape(id) + '"]'); return n ? n.offsetLeft + n.offsetWidth / 2 : 0; };
  function litX(view){
    const lit = view.steps.filter(s => s.row === 0 && s.state !== "planned").sort((a, b) => b.col - a.col)[0];
    return lit ? centerX(lit.id) : 0;
  }
  function setLit(x, ms){
    const chan = $("#chan"), lit = $("#lit"); if (!chan || !lit) return;
    const to = "scaleX(" + (Math.max(0, x) / (chan.offsetWidth || 1)) + ")";
    if (litAnim) { litAnim.cancel(); litAnim = null; }
    if (!ms || RM || !lit.animate) { lit.style.transform = to; return; }
    const from = getComputedStyle(lit).transform;
    const a = litAnim = lit.animate([{transform: from}, {transform: to}], {duration: ms, easing: "cubic-bezier(.77,0,.175,1)", fill: "forwards"});
    a.finished.then(() => { lit.style.transform = to; a.cancel(); }).catch(() => {});
  }
  function travel(s){
    const p = plan(); if (!p) return Promise.resolve();
    const target = s.row === 0 ? s.id : (s.under || (mainSteps(p).find(m => m.col === s.col) || {}).id);
    const x = centerX(target), tok = $("#tok"); if (!tok) return Promise.resolve();
    const ms = Math.min(760, 180 + Math.abs(x - tokX) * 0.55);
    stopLoop();
    if (RM || !tok.animate) { tokX = x; tok.style.transform = "translate3d(" + x + "px,0,3px)"; setLit(x); return Promise.resolve(); }
    const a = tok.animate([{transform: "translate3d(" + tokX + "px,0,3px)", opacity: 1}, {transform: "translate3d(" + x + "px,0,3px)", opacity: 1}],
      {duration: ms, easing: "cubic-bezier(.77,0,.175,1)", fill: "forwards"});
    setLit(Math.max(x, litX(shown(p))), ms); tokX = x;
    return a.finished.then(() => { tok.style.transform = "translate3d(" + x + "px,0,3px)"; a.cancel(); }).catch(() => {});
  }
  function startLoop(keep){
    const p = plan(), tok = $("#tok"); if (!p || !tok || playing) return;
    const view = shown(p), main = mainSteps(view); if (!main.length) return;
    const b = main.find(s => s.state === "building") || main.filter(s => s.state !== "planned").pop() || main[0];
    const x0 = centerX(main[0].id), x1 = centerX(b.id), key = x0 + ":" + x1;
    setLit(litX(view), keep === true ? 0 : 500);
    if (keep === true && loopAnim && key === loopKey) return;
    stopLoop(); loopKey = key;
    if (RM || SETTLE || !tok.animate) { tok.style.transform = "translate3d(" + x1 + "px,0,3px)"; tokX = x1; return; }
    loopAnim = tok.animate([
      {transform: "translate3d(" + x0 + "px,0,3px)", opacity: 0, offset: 0},
      {transform: "translate3d(" + x0 + "px,0,3px)", opacity: 1, offset: .08},
      {transform: "translate3d(" + x1 + "px,0,3px)", opacity: 1, offset: .72},
      {transform: "translate3d(" + x1 + "px,0,3px)", opacity: 0, offset: .86},
      {transform: "translate3d(" + x1 + "px,0,3px)", opacity: 0, offset: 1}],
      {duration: 3600, iterations: Infinity, easing: "cubic-bezier(.65,0,.35,1)"});
    tokX = x1;
  }
  function stopLoop(){
    if (!loopAnim) return;
    loopAnim.cancel(); loopAnim = null; loopKey = "";
    const tok = $("#tok"); if (tok) { tok.style.opacity = 1; tok.style.transform = "translate3d(" + tokX + "px,0,3px)"; }
  }

  /* ── camera: one spring per axis for tilt, orbit, flat and recede ── */
  const cam = {rx: [BASE_RX, 0], ry: [0, 0], rz: [0, 0], z: [0, 0]};
  const orbit = {rx: 0, rz: 0}, par = {rx: 0, ry: 0};
  let raf = 0, lastT = 0;
  const sheetOpen = () => document.body.classList.contains("open");
  const targets = () => ({rx: flat ? 0 : BASE_RX + orbit.rx + par.rx + (sheetOpen() ? 9 : 0), ry: flat ? 0 : par.ry, rz: flat ? 0 : orbit.rz, z: sheetOpen() ? -210 : 0});
  function paintCam(){
    const w = $("#world3d");
    if (w) w.style.transform = "translateZ(" + cam.z[0].toFixed(2) + "px) rotateX(" + cam.rx[0].toFixed(3) + "deg) rotateY(" + cam.ry[0].toFixed(3) + "deg) rotateZ(" + cam.rz[0].toFixed(3) + "deg)";
    window.__cam = {rx: cam.rx[0], ry: cam.ry[0], rz: cam.rz[0], z: cam.z[0], flat};
  }
  function tick(t){
    const dt = Math.min(.032, (t - (lastT || t)) / 1000) || .016; lastT = t;
    const T = targets(); let moving = false;
    for (const k in cam) {
      const s = cam[k], K = k === "z" ? 150 : 170, C = 2 * Math.sqrt(K) * .82;
      const a = (T[k] - s[0]) * K - s[1] * C; s[1] += a * dt; s[0] += s[1] * dt;
      if (Math.abs(T[k] - s[0]) > .005 || Math.abs(s[1]) > .005) moving = true; else { s[0] = T[k]; s[1] = 0; }
    }
    paintCam();
    raf = moving ? requestAnimationFrame(tick) : 0; if (!raf) lastT = 0;
  }
  function kick(){
    if (RM) { const T = targets(); for (const k in cam) { cam[k][0] = T[k]; cam[k][1] = 0; } paintCam(); return; }
    if (!raf) raf = requestAnimationFrame(tick);
  }
  function resetCam(){ orbit.rx = orbit.rz = 0; par.rx = par.ry = 0; kick(); }
  function setFlat(v, quiet){
    flat = v;
    $("#v3d").setAttribute("aria-pressed", String(!v)); $("#v2d").setAttribute("aria-pressed", String(v));
    par.rx = par.ry = 0; kick();
    if (!quiet) writeUrl();
  }

  let drag = null, suppressClick = false;
  const band = (v, lo, hi) => v > hi ? hi + (v - hi) * .22 : v < lo ? lo + (v - lo) * .22 : v;
  function bindStage(){
    const stage = $("#stage3d");
    stage.addEventListener("pointermove", e => {
      if (drag) {
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        if (!drag.moved && Math.hypot(dx, dy) > 5) { drag.moved = true; try { stage.setPointerCapture(e.pointerId); } catch (_) {} stage.classList.add("dragging"); }
        if (drag.moved && !RM) { orbit.rz = band(drag.rz + dx * .045, -16, 16); orbit.rx = band(drag.rx - dy * .06, -18, 14); kick(); }
        return;
      }
      if (!FINE || flat || RM) return;
      const r = stage.getBoundingClientRect(), px = (e.clientX - r.left) / r.width - .5, py = (e.clientY - r.top) / r.height - .5;
      par.ry = px * 3.2; par.rx = -py * 2.4; kick();
    });
    stage.addEventListener("pointerleave", () => { if (!drag) { par.rx = 0; par.ry = 0; kick(); } });
    stage.addEventListener("pointerdown", e => {
      /* a finger pans the stage (touch-action), a mouse or pen tilts it */
      if (e.button !== 0 || flat || e.pointerType === "touch" || e.target.closest(".slab")) return;
      drag = {x: e.clientX, y: e.clientY, rx: orbit.rx, rz: orbit.rz, moved: false};
    });
    const endDrag = () => {
      if (!drag) return;
      suppressClick = drag.moved;
      orbit.rz = Math.max(-16, Math.min(16, orbit.rz)); orbit.rx = Math.max(-18, Math.min(14, orbit.rx));
      drag = null; stage.classList.remove("dragging"); kick();
      setTimeout(() => { suppressClick = false; }, 0);
    };
    stage.addEventListener("pointerup", endDrag); stage.addEventListener("pointercancel", endDrag);
    stage.addEventListener("dblclick", e => { if (e.target.closest(".slab")) return; orbit.rx = 0; orbit.rz = 0; kick(); });
    stage.addEventListener("click", e => {
      if (suppressClick) return;
      const slab = e.target.closest(".slab"); if (!slab) return;
      openSheet(slab.dataset.step, {proof: !!e.target.closest(".pf.on")});
    });
    stage.addEventListener("keydown", e => {
      const slab = e.target.closest && e.target.closest(".slab");
      if (slab && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openSheet(slab.dataset.step); }
    });
    if (window.ResizeObserver) new ResizeObserver(() => { layoutX(); const p = plan(); if (p && !playing) setLit(litX(shown(p)), 0); }).observe($("#world3d"));
  }

  /* ── the bottom sheet ───────────────────────────────── */
  function stepRecs(s){
    return (s.records || []).map(ref => ({ref, rec: snapRecords().find(r => r._source.file === ref.file && r._source.repo === ref.repo)})).filter(x => x.rec);
  }
  const inCheckoutRef = ref => !!ref && !/^[\/~:]/.test(ref) && !ref.includes("\0") && !ref.split("/").some(x => x === "" || x === "." || x === "..");
  const sourceUrl = (p, s, path, checkout) => "/api/map/source?repo=" + encodeURIComponent(p._source.repo) + "&ticket=" + encodeURIComponent(p.ticket) +
    "&step=" + encodeURIComponent(s.id) + "&path=" + encodeURIComponent(path) + (checkout ? "&checkout=" + encodeURIComponent(checkout) : "");
  /* s.edited has one row per edited path (the checkout of its newest edit), apart from the 20 touch rows */
  const editedRows = s => s.edited || s.touches || [];
  const editedIn = (s, path) => editedRows(s).find(t => t.file === path && t.repo) || null;
  const olderCount = (s, f) => Object.entries(s.edited_more || {}).reduce((n, [k, v]) => n + (owns(f, k) ? v : 0), 0);
  const editedUrl = (p, s, folder) => "/api/map/edited?repo=" + encodeURIComponent(p._source.repo) + "&ticket=" + encodeURIComponent(p.ticket) +
    "&step=" + encodeURIComponent(s.id) + "&folder=" + encodeURIComponent(folder);
  function freshFile(p, s, path, t){
    return '<div class="file" data-path="' + esc(path) + '"><div class="fh">' + esc(path) +
      (t && t.checkout ? ' <span class="eyebrow">in ' + esc(t.checkout) + '</span>' : '') + '</div>' +
      '<pre class="source" data-kind="source" data-no-cache="1" data-diff-src="' + esc(sourceUrl(p, s, path, t && t.repo)) + '">Loading the file…</pre></div>';
  }
  /* the files to show for one listed path: the path itself, or, for a folder,
     each file under it that an edit or a record named */
  function ownedFiles(s, f, recorded){
    const base = String(f).replace(/^\/+|\/+$/g, "");
    const kids = [...new Set([...editedRows(s).map(t => t.file), ...recorded].filter(x => x !== base && owns(base, x)))].sort();
    return kids.length || /\/$/.test(f) ? kids : [base];
  }
  function touchesOf(s, f){
    const mine = (s.touches || []).filter(t => owns(f, t.file));
    if (!mine.length && (editedRows(s).some(t => owns(f, t.file)) || olderCount(s, f)))
      return '<p class="note">The edits to ' + esc(f) + ' fall outside the latest ' + esc((s.touches || []).length) + ' activity rows.</p>';
    if (!mine.length) return '<p class="note">No edits since the plan was written.</p>';
    return '<div class="touches">' + mine.map(t => '<div class="touch"><span>' + esc(new Date(t.ts * 1000).toLocaleTimeString()) + '</span> ' +
      esc(t.agent || "an agent") + ' · ' + esc(t.tool || "edit") + ' · <code>' + esc(t.file) + '</code>' + (t.checkout ? ' · in ' + esc(t.checkout) : '') + '</div>').join("") + '</div>';
  }
  /* the newest edit after the proof ran, for the warnings */
  function editedSince(s, rec){
    const cut = rec && rec.proof && rec.proof.verified_at ? Date.parse(rec.proof.verified_at) / 1000 : 0;
    return editedRows(s).filter(t => !cut || t.ts > cut).sort((a, b) => b.ts - a.ts)[0] || null;
  }
  const hm = ts => { const d = new Date(ts * 1000); return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"); };
  const recordedRows = (s, recs) => {
    const out = [];
    for (const {rec} of recs) for (const row of rec.files || []) if (s.files.some(f => owns(f, row.path))) out.push({rec, row});
    return out;
  };

  function colCode(p, s, recs){
    const rows = recordedRows(s, recs), recorded = rows.map(x => x.row.path);
    const first = s.files[0] || "";
    const e = s.edited_after_proof ? editedSince(s, (recs[0] || {}).rec) : null;
    let body = s.edited_after_proof ? '<div class="warn">' + (e ? '<code>' + esc(e.file) + '</code> changed at ' + hm(e.ts) : 'A file of this step changed') +
      ', after the proof ran. Re-run the tests before you merge.</div>' : '';
    body += '<div class="pblk plan"><div class="pk">Planned payload</div>' + (s.payload ? '<pre class="payload">' + esc(s.payload) + '</pre>' : '<p class="none" style="padding:0">No payload in the plan.</p>') +
      '<p class="s-note">' + esc(s.note || (s.changes.length ? "" : "Unchanged.")) + '</p></div>';
    if (!s.files.length) {
      body += '<p class="none">No files yet: scripts/map-plan.py files changes/plans/' + esc(p.ticket) + '.json ' + esc(s.id) + ' &lt;path&gt;…</p>';
    } else {
      body += s.files.map(f => {
        const paths = ownedFiles(s, f, recorded.filter(x => owns(f, x)));
        let inner = paths.map(path => freshFile(p, s, path, editedIn(s, path))).join("");
        const older = olderCount(s, f);
        if (older) inner += '<div class="older-edited" data-src="' + esc(editedUrl(p, s, String(f).replace(/^\/+|\/+$/g, ""))) + '">' +
          '<p class="note">Loading ' + esc(older) + ' older edited file' + (older === 1 ? '' : 's') + '…</p></div>';
        if (!inner) inner = '<p class="note" style="padding:0 18px">' + esc(f) + ' is a folder: each file in it shows here once an edit names it.</p>';
        return '<div class="code-file" data-file="' + esc(f) + '">' + inner + '<div style="padding:0 18px">' + touchesOf(s, f) + '</div></div>';
      }).join("");
    }
    return '<div class="col" data-col="code"><h4>Code <span>' + esc(first || "no files yet") + '</span></h4><div class="in">' + body + '</div></div>';
  }
  function colDiff(p, s, st, recs){
    const rows = recordedRows(s, recs);
    let body, stat;
    if (rows.length) {
      stat = st === "building" || st === "built" ? "in progress" : "…";
      body = rows.map(({rec, row}) => {
        const src = "/api/map/diff?repo=" + encodeURIComponent(rec._source.repo) + "&file=" + encodeURIComponent(rec._source.file) + "&path=" + encodeURIComponent(row.path);
        const key = src + "|" + JSON.stringify(rec._diff_range || rec.commits || []);
        const dr = s.drift && s.drift.file === row.path ? ' data-drift="' + esc(String(s.drift.text).slice(0, 24)) + '"' : '';
        return '<div class="file" data-path="' + esc(row.path) + '"><div class="fh">' + esc(row.path) + (row.change ? ' <span class="chip">' + esc(row.change) + '</span>' : '') +
          (rec._checkout_name ? ' <span class="eyebrow">in ' + esc(rec._checkout_name) + '</span>' : '') +
          '</div>' +
          (row.reason ? '<div class="why">' + esc(row.reason) + '</div>' : '') +
          '<pre class="diff" data-diff-src="' + esc(src) + '" data-diff-key="' + esc(key) + '"' + dr +
          (rec.branch && !(rec.commits || []).length && !rec._diff_range ? ' data-no-cache="1"' : '') + '>Loading the diff…</pre></div>';
      }).join("");
    } else {
      stat = !s.changes.length ? "unchanged" : st === "building" || st === "built" ? "in progress" : "none";
      body = '<p class="none">' + (!s.changes.length ? "No change in this plan. This step is shown for context."
        : st === "planned" ? "Nothing to diff yet. The agent has not started this step."
        : "The diff appears once the record lists this step's files.") + '</p>';
    }
    return '<div class="col" data-col="diff"><h4>Diff <span class="stat">' + esc(stat) + '</span></h4><div class="in">' + body + '</div></div>';
  }
  function colReview(p, s, st, recs){
    const full = recs.filter(x => !x.rec._draft);
    const n = full.reduce((k, x) => k + ((x.rec.review || {}).findings || []).length, 0);
    let body;
    if (recs.length) {
      body = recs.map(({rec}) => {
        if (rec._draft) return '<div class="rec">' + recHead(rec) + '<p class="none">Not reviewed yet.</p></div>';
        const v = rec.review || {findings: []};
        return '<div class="rec">' + recHead(rec) + '<div class="verd"><span class="p" data-v="' + esc(v.verdict) + '">' + esc(String(v.verdict || "not_run").replace(/_/g, " ")) + '</span>' +
          '<span>' + esc(v.reviewer || "") + (v.skill ? ' · ' + esc(v.skill) : '') + (rec.date ? ' · ' + esc(rec.date) : '') + '</span>' +
          (v.report ? '<span class="rep">' + (isUrl(v.report) ? '<a href="' + esc(v.report) + '" target="_blank" rel="noopener">report</a>' : 'report <code>' + esc(v.report) + '</code>') + '</span>' : '') + '</div>' +
          /* the resolution says how a finding was fixed (review 2: the Plan view dropped it) */
          (v.findings || []).map(f => '<div class="f"><span class="sv">' + esc(f.severity) + '</span><span>' + esc(f.summary) + '</span>' +
            (f.resolution ? '<span class="res">' + esc(f.resolution) + '</span>' : '') +
            '<span class="rs ' + esc(f.state) + '">' + esc(f.state) + '</span></div>').join("") +
          (!(v.findings || []).length ? '<p class="none" style="padding-top:10px">No findings.</p>' : '') + '</div>';
      }).join("");
    } else {
      body = '<p class="none">' + (st === "building" ? "Review runs after the tests pass."
        : !s.changes.length ? "No review. This step does not change."
        : st === "planned" ? "Nothing to review yet. The agent has not started this step." : "Not reviewed yet.") + '</p>';
    }
    return '<div class="col" data-col="review"><h4>Review <span>' + (full.length ? n + ' finding' + (n === 1 ? '' : 's') : 'none') + '</span></h4><div class="in">' + body + '</div></div>';
  }
  const secs = n => (n == null ? "" : n.toFixed(2) + " s");
  const isLog = i => (i.kind === "test_run" || i.kind === "log") && !isShot(i) && !isClip(i) && !isDrawing(i);
  function colProof(p, s, st, recs){
    const withProof = recs.find(x => ((x.rec.proof || {}).items || []).length) || recs[0];
    const empty = st === "planned" || st === "building" || st === "built" || !withProof;
    const captured = () => {
      if (!s.captured) return "";
      const ref = String(s.captured);
      return '<div class="pblk"><div class="pk">Captured <span>' + esc(ref) + '</span></div>' +
        (isUrl(ref) ? '<a href="' + esc(ref) + '" target="_blank" rel="noopener">' + esc(ref) + '</a>'
          : inCheckoutRef(ref) ? '<pre class="cap captured-body" data-kind="source" data-no-cache="1" data-redact="1" data-diff-src="' + esc(sourceUrl(p, s, ref) + "&captured=1") + '">Loading the captured payload…</pre>'
          : '<code>' + esc(ref) + '</code>') + '</div>';
    };
    if (empty) {
      const why = !s.changes.length && st === "planned" ? "This step has no captured proof."
        : st === "building" ? "The agent is still building this step. The tests run when it finishes."
        : st === "planned" ? "The agent has not started this step yet."
        : st === "built" ? "The record lists this step's files. No proof is stamped yet." : "This step has no captured proof.";
      return '<div class="col pcol" data-col="proof" role="region" aria-label="Step proof" tabindex="-1"><h4>Proof <span>none yet</span></h4><div class="in"><div class="pempty"><b>Proof appears once tests pass</b><span>' + esc(why) +
        '</span><span class="ghost"><i></i><i></i></span></div>' + captured() + '</div><div class="pfoot">'  + ICON.folder + '<span>Will be saved to</span><span class="folder">docs/proof/</span></div></div>';
    }
    const rec = withProof.rec, src = rec._source, items = (rec.proof || {}).items || [], draft = !!rec._draft;
    /* the headline counts are the first listed log's, the run the stamp
       covers; an earlier red run listed later keeps its own counts beside
       its own note (review 2: a base-commit red log was shown as the run
       of the stamp) */
    const logs = items.filter(isLog), sum = (logs[0] || {}).summary || null;
    /* a draft's logs and clips: the proof route serves them only for a
       complete record, so they show as paths, never a control that fails */
    const ref = i => draft && !isShot(i) && !isDrawing(i) && !isUrl(i.ref) ? '<code data-draft-ref>' + esc(i.ref) + '</code>' : proofRef(i, src);
    const media = items.filter(i => isShot(i) || isDrawing(i) || (isClip(i) && !draft));
    const other = items.filter(i => !isLog(i) && !media.includes(i));
    const when = (rec.proof || {}).verified_at ? fmtTime(rec.proof.verified_at) : (rec.date || "");
    let body = "";
    if (s.edited_after_proof) {
      const e = editedSince(s, rec);
      body += '<div class="pwarn">' + ICON.drift.replace('stroke="currentColor"', 'stroke="var(--change)"') + '<span><b>Edited since proof.</b> ' +
        (e ? '<code>' + esc(e.file) + '</code> changed at ' + hm(e.ts) + (e.checkout ? ' in ' + esc(e.checkout) : '') : 'A file of this step changed') +
        ', after this proof ran' + ((rec.proof || {}).verified_at ? ' at ' + esc(fmtTime(rec.proof.verified_at)) : '') + '. Re-run the tests before you merge.</span></div>';
    }
    const runner = sum ? sum.source : (logs[0] ? logs[0].kind.replace(/_/g, " ") : "");
    body += '<div class="pblk tests"><div class="pk">Tests run <span>' + esc([runner, when].filter(Boolean).join(" · ")) + '</span></div>';
    if (sum) {
      const total = sum.passed + sum.failed;
      body += '<div class="tsum"><b class="' + (sum.passed ? '' : 'z') + '">' + sum.passed + '</b>passed<b class="' + (sum.failed ? 'bad' : 'z') + '">' + sum.failed + '</b>failed' +
        '<span class="bar2" style="--r:' + (total ? sum.passed / total : 0) + '"><i></i></span><span class="secs">' + esc(secs(sum.seconds)) + '</span></div>' +
        sum.rows.map(r => '<div class="trow ' + esc(r.result) + '" title="' + esc(r.name) + '"><span class="ok">' + (r.result === "fail" ? ICON.cross : r.result === "skip" ? ICON.skip : ICON.check) + '</span><span class="nm">' +
          esc(r.name.split("::").pop()) + '</span><span class="d">' + esc(r.result === "skip" ? "skipped" : secs(r.seconds)) + '</span></div>').join("");
    }
    body += logs.map(i => '<div class="logref">' + (i.note ? '<span class="ln">' + esc(i.note) +
      (i.summary ? ' <b>' + i.summary.passed + ' passed · ' + i.summary.failed + ' failed</b>' : '') + '</span>' : '') + ref(i) + '</div>').join("");
    if (draft) body += '<p class="none draft-note" style="padding:6px 0 0">Draft record: logs and clips open once the record is complete.</p>';
    else if (!sum) body += '<p class="none" style="padding:6px 0 0">' + (logs.length ? "Counts are not in this log. Open it to read the run." : "The record lists no test log.") + '</p>';
    body += '</div>';
    if (media.length) {
      body += '<div class="pblk"><div class="pk">Screenshots <span>' + media.length + ' · click to open</span></div><div class="thumbs">' + media.map(i => {
        const k = items.indexOf(i);
        return '<button class="thumb press" type="button" data-i="' + k + '" aria-label="Open ' + esc(i.note || i.ref) + '"><span class="im">' +
          (isClip(i) ? '<video muted playsinline preload="none" poster="' + esc(thumbUrl(src, i.ref, 480)) + '"></video>' : '<img src="' + esc(thumbUrl(src, i.ref, 480)) + '" alt="" loading="lazy">') +
          '</span><span class="cap-t">' + esc(i.note || i.ref) + '</span></button>';
      }).join("") + '</div></div>';
    }
    body += captured();
    if (other.length) body += '<div class="pblk other"><div class="pk">Other proof <span>' + other.length + '</span></div>' +
      other.map(i => '<div class="row"><span class="k">' + esc(i.kind.replace(/_/g, " ")) + '</span>' + esc(i.note) + '<div>' + ref(i) + '</div></div>').join("") + '</div>';
    const local = items.map(i => i.ref).find(r => !isUrl(r) && r.includes("/"));
    const folder = local ? local.replace(/[^/]*$/, "") : "";
    const head = sum ? sum.passed + " passed · " + sum.failed + " failed" + (sum.seconds != null ? " · " + secs(sum.seconds) : "") : plural(items.length, "item", "items");
    return '<div class="col pcol" data-col="proof" role="region" aria-label="Step proof" tabindex="-1"><h4>Proof <span>' + esc(head) + '</span></h4><div class="in">' + body + '</div>' +
      '<div class="pfoot">' + proofFooter(rec, p, s) + (folder ? '<button class="folder" type="button" data-copy="' + esc(folder) + '" title="Copy the proof folder path">' + ICON.folder + esc(folder) + '</button>' : '') + '</div></div>';
  }

  /* The project snapshot already contains the change records. Match decisions
     by plan + stable step id. A shared file alone cannot establish intent. */
  function historyFor(p, s, records){
    const decisions = new Map(), changes = [], seen = new Set();
    // Record date, file name, then the author's array order break same-day ties.
    const related = records.filter(r => r.project === snap.project &&
      (r.ticket === p.ticket || r.plan_decisions?.length));
    related.sort((a,b) => String(a.date).localeCompare(String(b.date)) ||
      String(a._source?.file).localeCompare(String(b._source?.file)));
    for (const r of related) {
      for (const d of r.plan_decisions || []) {
        if (d.plan !== p.ticket || d.step !== s.id) continue;
        if (!d.date) continue;
        // A later check updates the same decision without duplicating its text.
        const key = JSON.stringify([d.date, d.kind, d.what, d.why, d.source, d.issue]);
        if (!decisions.has(key) || d.next_check) decisions.set(key, d);
      }
      if (r.ticket !== p.ticket || r._draft || !r.date) continue;
      for (const f of r.files || []) {
        if (!(s.files || []).some(path => owns(path, f.path))) continue;
        const key = JSON.stringify([r.date, f.path, f.reason]);
        if (seen.has(key)) continue;
        seen.add(key);
        changes.push({date:r.date, path:f.path, reason:f.reason});
      }
    }
    // Stable sort keeps same-day corrections in their recorded order.
    const notes = [...decisions.values()];
    notes.sort((a,b) => a.date.localeCompare(b.date));
    changes.sort((a,b) => b.date.localeCompare(a.date));
    return {notes, changes};
  }

  function briefFor(p, s, history){
    const lines = [p.ticket + " · " + s.title, s.does, "", "Decision history"];
    if (!history.notes.length) lines.push("No decision recorded for this step. Check the original request.");
    for (const d of history.notes) {
      lines.push(d.date + " · " + d.kind + " · " + d.what + " " +
        (d.why || "Reason unknown.") + " [" + d.source + (d.issue ? " · " + d.issue : "") + "]");
    }
    if (s.note) lines.push("", "Plan note", s.note);
    if (s.drift) lines.push("", "Outside the plan", s.drift.text);
    if (s.files?.length) lines.push("", "Files in this step", s.files.join(", "));
    if (history.changes.length) {
      lines.push("", "Recorded work");
      for (const f of history.changes.slice(0, 4)) lines.push(f.date + " · " + f.path + " · " + f.reason);
      if (history.changes.length > 4) lines.push("See the step for the remaining file changes.");
    }
    const latest = history.notes[history.notes.length - 1];
    lines.push("", "Next check", latest?.next_check || "Check the current plan and the latest decision before changing anything.");
    if (s.edited_after_proof) lines.push("Files changed since the last proof. Run the check again.");
    if (s.drift) lines.push("Confirm the change outside the plan before adopting it.");
    lines.push("Show the working result for this step and flag anything you could not verify.");
    return lines.join("\n");
  }

  function historyRow(d){
    const issue = d.issue && /^[A-Z][A-Z0-9]*-[0-9]+$/.test(d.issue) ? ' · ' + esc(d.issue) : '';
    return '<li data-kind="' + esc(d.kind) + '"><div class="hist-meta"><b>' + esc(d.kind) +
      '</b> <time>' + esc(d.date) + '</time></div><strong>' + esc(d.what) +
      '</strong><p>' + esc(d.why || "Reason unknown.") + '</p><small>' + esc(d.source) + issue + '</small></li>';
  }

  // Hold the evidence as it was when opened. A feed refresh must never replace
  // a draft while the developer edits it. No POST, transcript access or persistent draft.
  function showHistory(){
    const p = plan(), s = stepOf(openId);
    if (!p || !s || $("#plan-history")) return;
    const h = historyFor(p, s, snapRecords()), dialog = document.createElement("dialog");
    dialog.id = "plan-history";
    dialog.setAttribute("aria-labelledby", "hist-title");
    const next = h.notes[h.notes.length - 1]?.next_check;
    const files = h.changes.map(f => '<div class="hist-file"><code>' + esc(f.path) +
      '</code><small>' + esc(f.date) + '</small><p>' + esc(f.reason) + '</p></div>').join("");
    dialog.innerHTML =
      '<div class="hist-top"><div><small>' + esc(p.ticket) + ' &nbsp; / &nbsp; ' + esc(stepLabel(s)) +
      ' &nbsp; / &nbsp; Decision history</small><h2 id="hist-title">' + esc(s.title) +
      '</h2></div><button id="hist-close" type="button" autofocus>Close ×</button></div>' +
      '<div class="hist-body"><section><h3>Why this changed</h3>' +
      (h.notes.length ? '<ol>' + h.notes.map(historyRow).join("") + '</ol>' :
       '<p>No decision recorded for this step. The reason is unknown.</p>') +
      '</section><section><h3>In the plan</h3><p>' + esc(s.does) + '</p>' +
      (s.note ? '<p>' + esc(s.note) + '</p>' : '') +
      (s.drift ? '<p class="hist-alert">Outside the plan · ' + esc(s.drift.text) + '</p>' : '') +
      (s.edited_after_proof ? '<p class="hist-alert">Files changed since proof.</p>' : '') +
      (files ? '<details><summary>File changes · ' + h.changes.length + '</summary>' + files + '</details>' :
       '<p>No file changes recorded for this step.</p>') +
      '<div class="hist-brief"><h3>Next agent brief</h3><p>' +
      esc(next || "Carry the decisions, files and next check into another chat.") + '</p>' +
      '<div class="hist-actions"><button type="button" id="hist-proof">View proof</button>' +
      '<button type="button" id="hist-prepare">Prepare brief →</button></div></div></section></div>' +
      '<section class="hist-editor" hidden><h3><label for="hist-text">Next agent brief</label></h3>' +
      '<p>Closing this window or pressing Escape discards edits. Nothing is sent.</p><textarea id="hist-text" spellcheck="false"></textarea>' +
      '<div class="hist-tools"><button id="hist-back" type="button">← History</button>' +
      '<span role="status" id="hist-status"></span><button id="hist-copy" type="button">Copy brief</button></div></section>';
    document.body.append(dialog);
    const draft = $("#hist-text"), body = dialog.querySelector(".hist-body"), editor = dialog.querySelector(".hist-editor");
    const status = $("#hist-status"), copy = $("#hist-copy");
    draft.value = briefFor(p, s, h);
    draft.setSelectionRange(0, 0);
    $("#hist-prepare").onclick = () => {
      body.hidden = true; editor.hidden = false; status.textContent = ""; draft.focus();
    };
    $("#hist-back").onclick = () => {
      editor.hidden = true; body.hidden = false; $("#hist-prepare").focus();
    };
    draft.oninput = () => { status.textContent = ""; copy.disabled = !draft.value.trim(); };
    copy.onclick = async () => {
      const text = draft.value;
      try {
        await navigator.clipboard.writeText(text);
        status.textContent = text === draft.value ? "Copied" : "Copied the earlier text. Copy again for your edits.";
      } catch (_) {
        if (!dialog.open) return;
        draft.focus(); draft.select();
        status.textContent = "Text selected. Press ⌘C or Ctrl+C.";
      }
    };
    $("#hist-proof").onclick = () => {
      dialog.close("proof");
      openSheet(s.id, {proof:true});
    };
    $("#hist-close").onclick = () => dialog.close();
    dialog.onclose = () => {
      dialog.remove();
      if (openId !== s.id || plan()?.ticket !== p.ticket) return;
      if (dialog.returnValue === "proof") {
        const proof = $("#sheet .pcol");
        if (!proof) return;
        proof.focus({preventScroll:true});
        proof.scrollIntoView({block:"nearest", inline:"nearest"});
      } else $("#hist-open")?.focus({preventScroll:true});
    };
    dialog.showModal();
  }

  function sheetSig(p, s, st, recs){
    return JSON.stringify([p.ticket, s, st, p.changes, version(p), p.head, p.source && p.source.kind, recs.map(x => x.rec)],
      (k, v) => ["_mtime", "_proof_time", "_proof_watch", "_content_now", "_content_watch", "pulse", "last_touch"].includes(k) ? undefined : v);
  }
  function sheetHtml(p, s, st, recs){
    const run = runOf(p, s), v = version(p), drifted = !!s.drift && st !== "planned";
    const chips = s.changes.map(n => { const c = p.changes.find(x => x.n === n); return '<span class="delta" data-n="' + esc(n) + '" title="' + esc(c ? c.text : "") + '">Δ ' + esc(n) + '</span>'; }).join("");
    const flags = (s.edited_after_proof ? '<span class="fl-warn">Edited since proof</span>' : '') +
      (pulsingStep(s) && st === "building" ? '<span class="fl-agent">✎ ' + esc(s.pulse_agent || "an agent") + '</span>' : '');
    const drawing = (p.source || {}).kind === "excalidraw" ? "/api/map/drawing?repo=" + encodeURIComponent(p._source.repo) + "&ticket=" + encodeURIComponent(p.ticket) : "";
    return '<span class="grab"></span>' +
      '<div class="sh" id="sh"><span class="n">' + (s.n != null ? pad(s.n) : "·") + '</span>' +
      '<span class="tt"><b id="dtitle">' + esc(s.title) + '</b><span><span class="where" title="' + esc(run.label) + '" style="--c:' + runVar(run.colour) + '"><i></i><span>' + esc(String(run.label || "").split(" (")[0]) + '</span></span>' + chips + flags + '</span></span>' +
      '<span class="pv">' + (drifted ? ICON.drift + 'Drifts from plan v' + v : ICON.lock + 'Matches plan v' + v) + '</span>' +
      '<span class="mt">' + lampsHtml() + '</span>' +
      '<button id="check-step" data-check-step="'+esc(s.id)+'" hidden type="button">Checks</button>' +
      '<button class="press" id="hist-open" type="button" aria-haspopup="dialog">Why this changed</button>' +
      '<button class="onmap press" type="button" data-on-map="' + esc(s.id) + '">' +
        (s.files.length ? 'Follow files ' : 'Step links ') + ICON.out + '</button>' +
      '<button class="x press" id="sx" type="button">Close ' + ICON.x + '</button></div>' +
      (drifted ? '<div class="driftbar">' + ICON.drift + '<span><b>Drift.</b> ' + esc(s.drift.text) + (s.drift.file ? ' · <code>' + esc(s.drift.file) + '</code>' : '') + '</span><span class="acts">' +
        (drawing ? '<a class="btn press" href="' + esc(drawing) + '" target="_blank" rel="noopener">Open v' + v + ' in Excalidraw ' + ICON.out + '</a>' : '') +
        '<button class="btn press" type="button" data-accept="' + esc(s.id) + '" data-drift="' + esc(s.drift.text) + '"' + (s.drift.file != null ? ' data-drift-file="' + esc(s.drift.file) + '"' : '') + ' data-version="' + v + '">Add to plan as v' + (v + 1) + '</button></span></div>' : '') +
      '<div class="cols">' + colCode(p, s, recs) + colDiff(p, s, st, recs) + colReview(p, s, st, recs) + colProof(p, s, st, recs) + '</div>';
  }
  function fillSheet(force){
    const p = plan(), s = stepOf(openId); if (!p || !s) return;
    const st = cur[s.id] || s.state, recs = stepRecs(s), sheet = $("#sheet");
    const sig = sheetSig(p, s, st, recs);
    if (!force && sheet.dataset.sig === sig) return;    /* the feed sent the same data: keep open logs and scroll */
    const same = sheet.dataset.step === s.id, kept = !force && same ? sheetView(sheet) : null;
    sheet.dataset.sig = sig; sheet.dataset.step = s.id;
    sheet.innerHTML = sheetHtml(p, s, st, recs);
    if (typeof PlanChecks !== "undefined") PlanChecks.mark();
    paintMeter(sheet.querySelector(".meter"), st);
    bindSheetDrag();
    if (kept) putView(sheet, kept);     /* before the reads: the old text holds the height, the fresh text replaces it */
    loadSheet(); loadOlder(p, s);
  }
  /* what is open and where each column is scrolled, so a live refill of the
     same step puts it back (section 7; review 1: a refill closed the log
     being read). A details is known by its log's address, else by its
     column and place in it. */
  function detailsKey(d){
    const col = d.closest(".col[data-col]");
    return d.dataset.src || (col ? col.dataset.col : "") + ":" + [...(col || d.parentNode).querySelectorAll("details")].indexOf(d);
  }
  function sheetView(sheet){
    return {
      open: [...sheet.querySelectorAll("details[open]")].map(d => {
        const pre = d.querySelector("pre.log-body");
        return {key: detailsKey(d), loaded: !!d.dataset.loaded && !!pre, text: pre ? pre.textContent : "", top: pre ? pre.scrollTop : 0};
      }),
      text: [...sheet.querySelectorAll("pre[data-diff-src][data-loaded='1']")].map(pre => [pre.dataset.diffSrc, pre.innerHTML, pre.scrollTop]),
      cols: [...sheet.querySelectorAll(".col[data-col] > .in")].map(n => [n.parentNode.dataset.col, n.scrollTop]),
      proofFocused: document.activeElement === sheet.querySelector(".pcol"),
      left: (sheet.querySelector(".cols") || {}).scrollLeft || 0,
    };
  }
  function putView(sheet, v){
    v.text.forEach(([src, html, top]) => {          /* left unloaded: loadSheet reads it fresh over this */
      const pre = [...sheet.querySelectorAll("pre[data-diff-src]")].find(x => x.dataset.diffSrc === src);
      if (pre) { pre.innerHTML = html; pre.scrollTop = top; }
    });
    const all = [...sheet.querySelectorAll("details")];
    v.open.forEach(o => {
      const d = all.find(x => detailsKey(x) === o.key); if (!d) return;
      const pre = d.querySelector("pre.log-body");
      if (o.loaded && pre) { pre.textContent = o.text; d.dataset.loaded = "1"; }   /* no "Loading…" flash */
      d.open = true;
      if (pre) pre.scrollTop = o.top;
      if (o.loaded && pre) refreshLog(d, pre);
    });
    v.cols.forEach(([k, top]) => { const n = sheet.querySelector('.col[data-col="' + k + '"] > .in'); if (n) n.scrollTop = top; });
    const cols = sheet.querySelector(".cols"); if (cols) cols.scrollLeft = v.left;
    if (v.proofFocused) sheet.querySelector(".pcol")?.focus({preventScroll:true});
  }
  /* an open log read again in place: the run may have written to it */
  async function refreshLog(d, pre){
    try {
      const res = await fetch(d.dataset.src); if (!res.ok || !pre.isConnected) return;
      const text = await res.text(), top = pre.scrollTop;
      if (text !== pre.textContent) { pre.textContent = text; pre.scrollTop = top; }
    } catch (_) {}
  }
  function openSheet(id, opts = {}){
    const p = plan(), s = stepOf(id); if (!p || !s) return;
    const was = sheetOpen(), sheet = $("#sheet");
    if (was && openId !== id) { sheet.classList.add("swap"); requestAnimationFrame(() => requestAnimationFrame(() => sheet.classList.remove("swap"))); }
    openId = id;
    fillSheet(true);
    if (opts.proof) { const pc = sheet.querySelector(".pcol"); pc.classList.remove("hl"); void pc.offsetWidth; pc.classList.add("hl"); }
    sheet.style.transform = ""; sheet.style.transition = "";
    sheet.removeAttribute("inert");
    if (!was && !opts.history) {
      const top = $("#stage3d").getBoundingClientRect().top + scrollY - $("header.top").offsetHeight - $("#plan .tools").offsetHeight;
      scrollTo({top: Math.max(0, top), behavior: RM ? "auto" : "smooth"});
    }
    document.body.classList.add("open"); kick();
    document.querySelectorAll("#world3d .slab").forEach(b => b.classList.toggle("sel", b.dataset.step === id));
  }
  function closeSheet(instant){
    $("#plan-history")?.close();
    closeViewer(true);
    const sheet = $("#sheet"); if (!sheet) return;
    const was = openId;
    if (!sheetOpen() && !openId) return;
    // The sheet stays mounted during its exit. Do not start hidden file reads.
    queue = [];
    document.body.classList.remove("open"); openId = null; kick();
    sheet.setAttribute("inert", ""); sheet.dataset.sig = ""; sheet.dataset.step = "";
    document.querySelectorAll("#world3d .slab.sel").forEach(b => b.classList.remove("sel"));
    if (!instant && was) { const b = $("#world3d").querySelector('.slab[data-step="' + CSS.escape(was) + '"]'); if (b) b.focus({preventScroll: true}); }
  }
  function bindSheetDrag(){
    const hd = $("#sh"), sheet = $("#sheet"); let d = null;
    hd.onpointerdown = e => { if (e.target.closest("button,a")) return; d = {y: e.clientY, t: performance.now(), dy: 0}; try { hd.setPointerCapture(e.pointerId); } catch (_) {} sheet.style.transition = "none"; };
    hd.onpointermove = e => { if (!d) return; let dy = e.clientY - d.y; if (dy < 0) dy = -Math.sqrt(-dy) * 2.2; d.dy = dy; sheet.style.transform = "translateY(" + dy + "px)"; };
    hd.onpointerup = hd.onpointercancel = () => {
      if (!d) return;
      const v = Math.abs(d.dy) / Math.max(1, performance.now() - d.t), dy = d.dy; d = null;
      sheet.style.transition = ""; sheet.style.transform = "";
      if (dy > 140 || (dy > 12 && v > .11)) closeSheet();
    };
  }
  /* the sheet's lazily read text: files as they are now, diffs, the captured payload */
  const LIMIT = 3, cache = new Map();
  let queue = [], active = 0;
  function loadSheet(){
    queue = queue.filter(pre => pre.isConnected);
    document.querySelectorAll("#sheet pre[data-diff-src]:not([data-loaded])").forEach(pre => { pre.dataset.loaded = "queued"; queue.push(pre); });
    pump();
  }
  function pump(){
    while (active < LIMIT && queue.length) {
      const pre = queue.shift(); if (!pre.isConnected) continue;
      active++; loadOne(pre).finally(() => { active--; pump(); });
    }
  }
  async function loadOne(pre){
    pre.dataset.loaded = "1";
    try {
      const key = pre.dataset.diffKey || pre.dataset.diffSrc;
      let d = pre.dataset.noCache ? null : cache.get(key);
      /* a read during Play build is never kept: its key is the held record's, the answer the current one's (review 3) */
      if (!d) { const keep = !pre.dataset.noCache && !held; d = await (await fetch(pre.dataset.diffSrc)).json(); if (d.ok && keep) { if (cache.size > 200) cache.clear(); cache.set(key, d); } }
      if (!pre.isConnected) return;
      if (pre.dataset.kind === "source") {
        if (!d.ok) { pre.textContent = "Could not read the file: " + d.error; return; }
        if (pre.dataset.redact) pre.innerHTML = redactHtml(d.text); else pre.textContent = d.text;
        return;
      }
      if (!d.ok) { pre.textContent = "No diff: " + d.error; return; }
      if (!d.diff) { pre.textContent = "This file did not change in the record's commits."; pre.dataset.add = 0; pre.dataset.del = 0; stat(); return; }
      const drift = pre.dataset.drift || "";
      let add = 0, del = 0;
      pre.innerHTML = d.diff.split("\n").map(l => {
        const c = l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : l.startsWith("@@") ? "hunk" : "";
        if (c === "add") add++; if (c === "del") del++;
        const dr = drift && l.includes(drift) ? " dr" : "";
        return '<span class="dline' + (c ? " " + c : "") + dr + '">' + (esc(l) || " ") + '</span>';
      }).join("");
      pre.dataset.add = add; pre.dataset.del = del;
      stat();
    } catch (e) { if (pre.isConnected) pre.textContent = "Could not load: " + e; }
  }
  /* the Diff header: +a −b over the loaded diffs */
  function stat(){
    const pres = [...document.querySelectorAll('#sheet .col[data-col="diff"] pre.diff')], out = $('#sheet .col[data-col="diff"] .stat');
    if (!out || out.textContent === "in progress") return;
    if (pres.some(p => p.dataset.add === undefined)) return;
    const a = pres.reduce((n, p) => n + +p.dataset.add, 0), d = pres.reduce((n, p) => n + +p.dataset.del, 0);
    out.textContent = a || d ? "+" + a + " −" + d : "unchanged";
  }
  async function loadOlder(p, s){
    for (const box of document.querySelectorAll("#sheet .older-edited:not([data-loaded])")) {
      box.dataset.loaded = "1";
      const code = box.closest(".code-file");
      try {
        const d = await (await fetch(box.dataset.src)).json();
        if (!box.isConnected) continue;
        if (!d.ok) { box.textContent = "Could not list the older edited files: " + d.error; continue; }
        const shownPaths = new Set([...code.querySelectorAll(".file[data-path]")].map(x => x.dataset.path));
        const rows = d.edited.filter(t => !shownPaths.has(t.file)).sort((a, b) => a.file < b.file ? -1 : 1);
        box.innerHTML = rows.map(t => freshFile(p, s, t.file, t)).join("") +
          (d.cut ? '<p class="note">More edited files than one answer lists: the newest ' + esc(d.edited.length) + ' show.</p>' : '');
        loadSheet();
      } catch (e) { if (box.isConnected) box.textContent = "Could not list the older edited files: " + e; }
    }
  }
  function bindSheet(){
    const sheet = $("#sheet");
    sheet.addEventListener("click", async ev => {
      if (ev.target.closest("#hist-open")) { showHistory(); return; }
      if (ev.target.closest("#sx")) { closeSheet(); return; }
      const onMap = ev.target.closest("[data-on-map]");       /* this step on the Modules view, its boxes lit */
      if (onMap) { ui.step = onMap.dataset.onMap; ui.stepPlan = ui.plan; choose("modules"); return; }
      const th = ev.target.closest(".thumb[data-i]");
      if (th) { openViewer(th); return; }
      const cp = ev.target.closest("[data-copy]");
      if (cp) {
        try { await navigator.clipboard.writeText(cp.dataset.copy); toast("Copied " + cp.dataset.copy, true); }
        catch (e) { toast("Could not copy " + cp.dataset.copy + ": " + e, false); }
        return;
      }
      const acc = ev.target.closest("[data-accept]");
      if (acc) { accept(acc); return; }
    });
  }
  /* "Add to plan as v4": the one write the sheet makes (D7) */
  async function accept(btn){
    const p = plan(); if (!p) return;
    btn.disabled = true;
    try {
      const d = await (await fetch("/api/action/map/plan-accept", {method: "POST", headers: {"Content-Type": "application/json"},
        /* what the page showed: a drift replaced since is refused, never accepted unseen */
        body: JSON.stringify({repo: p._source.repo, ticket: p.ticket, step: btn.dataset.accept,
                              drift: btn.dataset.drift, drift_file: "driftFile" in btn.dataset ? btn.dataset.driftFile : null,
                              version: Number(btn.dataset.version)})})).json();
      toast(d.ok ? "Plan is now v" + d.version : "Could not add it to the plan: " + d.error, !!d.ok);
    } catch (e) { toast("Could not add it to the plan: " + e, false); }
    finally { if (btn.isConnected) btn.disabled = false; }
  }

  /* ── the screenshot viewer ──────────────────────────── */
  let lb = null, lbThumb = null, lbA = [];
  function viewer(){
    if (lb) return lb;
    lb = document.createElement("div");
    lb.className = "lb"; lb.setAttribute("role", "dialog"); lb.setAttribute("aria-modal", "true"); lb.setAttribute("aria-label", "Proof"); lb.tabIndex = -1;
    lb.innerHTML = '<div class="bg"></div><figure><div class="media"></div><figcaption><b></b><span>Click or press Esc to close</span></figcaption></figure>';
    document.body.appendChild(lb);
    lb.addEventListener("click", e => { if (!e.target.closest("video")) closeViewer(); });
    return lb;
  }
  const springEase = () => getComputedStyle(document.body).getPropertyValue("--spring-sheet").trim() || "cubic-bezier(.32,.72,0,1)";
  function anim(el, frames, o){ try { return el.animate(frames, o); } catch (_) { return el.animate(frames, {...o, easing: "cubic-bezier(.23,1,.32,1)"}); } }
  function fromThumb(fig, media){
    const a = lbThumb.getBoundingClientRect(), prev = fig.style.transform; fig.style.transform = "none";
    const b = media.getBoundingClientRect(); fig.style.transform = prev;
    return "translate(" + (a.left - b.left) + "px," + (a.top - b.top) + "px) scale(" + (a.width / (b.width || 1)) + ")";
  }
  function openViewer(btn){
    const p = plan(), s = stepOf(openId); if (!p || !s) return;
    const rec = (stepRecs(s).find(x => ((x.rec.proof || {}).items || []).length) || {}).rec; if (!rec) return;
    const item = rec.proof.items[+btn.dataset.i]; if (!item) return;
    const v = viewer(), fig = v.querySelector("figure"), box = v.querySelector(".media"), bg = v.querySelector(".bg");
    lbThumb = btn.querySelector(".im");
    if (isClip(item)) box.innerHTML = '<video controls playsinline poster="' + esc(thumbUrl(rec._source, item.ref, 960)) + '" src="' + esc(proofUrl(rec._source, item.ref)) + '" onerror="clipFailed(this)"></video>';
    else {
      box.innerHTML = '<img alt="' + esc(item.note) + '" src="' + esc(thumbUrl(rec._source, item.ref, 960)) + '">';
      const full = new Image(), img = box.querySelector("img");
      full.onload = () => { if (img.isConnected) img.src = full.src; };
      full.src = proofUrl(rec._source, item.ref);
    }
    v.querySelector("figcaption b").textContent = item.ref;
    v.classList.add("on");
    const media = box.firstElementChild, nowBg = getComputedStyle(bg).opacity;
    lbA.forEach(a => a.cancel());
    if (RM || !fig.animate) lbA = fig.animate ? [anim(bg, [{opacity: nowBg}, {opacity: .74}], {duration: 160, fill: "forwards"}), anim(fig, [{opacity: 0}, {opacity: 1}], {duration: 160, fill: "forwards"})] : [];
    else lbA = [anim(bg, [{opacity: nowBg}, {opacity: .74}], {duration: 240, easing: "ease-out", fill: "forwards"}),
                anim(fig, [{transform: fromThumb(fig, media)}, {transform: "none"}], {duration: 540, easing: springEase(), fill: "forwards"})];
    requestAnimationFrame(() => v.classList.add("shown"));
    v.focus({preventScroll: true});
  }
  function closeViewer(instant){
    if (!lb || !lb.classList.contains("on")) return;
    lb.classList.remove("shown");
    const fig = lb.querySelector("figure"), bg = lb.querySelector(".bg"), media = lb.querySelector(".media").firstElementChild;
    const now = getComputedStyle(fig).transform, nowBg = getComputedStyle(bg).opacity;
    lbA.forEach(a => a.cancel());
    const done = () => { lb.classList.remove("on"); lbA.forEach(a => a.cancel()); lbA = []; const v = lb.querySelector("video"); if (v) v.pause(); };
    if (instant || !fig.animate) { done(); return; }
    const to = RM || !lbThumb || !lbThumb.isConnected ? null : fromThumb(fig, media);
    lbA = [anim(bg, [{opacity: nowBg}, {opacity: 0}], {duration: RM ? 140 : 220, easing: "ease-out", fill: "forwards"}),
           to ? anim(fig, [{transform: now}, {transform: to}], {duration: 280, easing: "cubic-bezier(.32,.72,0,1)", fill: "forwards"})
              : anim(fig, [{opacity: 1}, {opacity: 0}], {duration: 140, fill: "forwards"})];
    const mine = lbA;
    lbA[1].finished.then(() => { if (lbA === mine) done(); }).catch(() => {});
    done.focusBack = lbThumb && lbThumb.closest("button");
    if (done.focusBack) done.focusBack.focus({preventScroll: true});
  }

  /* ── Play build: committed plan to all done ─────────── */
  function setPlayBtn(mode){
    const b = $("#play"); b.dataset.mode = mode;
    $("#plan").classList.toggle("simulating", mode !== "play");
    $("#factory-open").disabled = mode !== "play";
    b.innerHTML = mode === "play" ? ICON.play + "Simulate build" : mode === "stop" ? ICON.stop + "Stop" : ICON.back + "Back to live";
  }
  function setState(p, id, st, delay){
    cur[id] = st;
    const s = p.steps.find(x => x.id === id); if (!s) return;
    paintStep(p, s, st, delay);
    paintSummary(p, {keepLife: true, keepNotice: true});
  }
  async function play(){
    const p0 = plan(); if (!p0 || playing) return;
    const g = ++playGen; playing = true; held = {plan: p0, records: snap.records || []}; setPlayBtn("stop"); closeSheet(true); stopLoop();
    const p = p0, v = version(p), src = p.source || {}, order = playOrder(p), t = fmtTime(src.committed_at || p.written_at);
    try {
      setLife("sketch", p); notice("Plan v" + v + " arrives from <b>" + esc(src.file || "the plan") + "</b>.");
      [...order].reverse().forEach((id, i) => setState(p, id, "planned", i * 28));
      const first = mainSteps(p)[0];
      if (first) { tokX = centerX(first.id); const tok = $("#tok"); if (tok) tok.style.transform = "translate3d(" + tokX + "px,0,3px)"; }
      setLit(0, 420);
      await wait(1000, g);
      setLife("locked", p);
      const chip = $("#plan-info summary"); chip.classList.remove("flash"); void chip.offsetWidth; chip.classList.add("flash");
      notice("<b>Plan locked.</b> Now building against v" + v + ", committed " + esc(t) + ".");
      await wait(1300, g);
      setLife("build", p);
      for (const id of order) {
        const s = p.steps.find(x => x.id === id);
        await travel(s); if (g !== playGen) throw "stopped";
        notice("Building <b>" + stepLabel(s) + "</b> · " + esc(s.title));
        setState(p, id, "building"); await wait(s.changes.length ? 720 : 420, g);
        if (s.changes.length) { setState(p, id, "built"); await wait(300, g); setState(p, id, "tested"); await wait(380, g); }
        setState(p, id, "done"); await wait(240, g);
      }
      setLife("done", p);
      notice("Simulation only. No code changed or tests ran.");
      setPlayBtn("back");
    } catch (e) { if (e !== "stopped") throw e; }
  }
  /* Stop leaves the slabs where they are until Back to live */
  function stopBuild(){ playGen++; setPlayBtn("back"); }
  function backToLive(){
    playGen++; playing = false; held = null; setPlayBtn("play");
    if (snap) { const d = snap; snap = null; render(d); }   /* the plan list, the view and the top bar as the newest snapshot has them */
    const p = plan(); if (!p || !document.body.classList.contains("view-plan")) return;
    ensureGrid(p);                     /* steps added, removed or moved while the replay held the feed */
    p.steps.forEach(s => { cur[s.id] = s.state; });
    paint(p, {stagger: 30});
    prev = Object.fromEntries(p.steps.map(s => [s.id, s.state]));
    setTimeout(startLoop, 300);
    if (openId) { if (stepOf(openId)) fillSheet(true); else closeSheet(true); }
    schedule();
  }
  function stopPlay(){ held = null; if (!playing) return; playGen++; playing = false; setPlayBtn("play"); }

  /* ── wiring ─────────────────────────────────────────── */
  let ready = false;
  function init(){
    if (ready) return;
    ready = true;
    $("#life").innerHTML = [["sketch", "Sketch"], ["locked", "Locked"], ["build", "Build"], ["done", "Done"]].map(([k, l]) =>
      '<li data-k="' + k + '">' + (k === "locked" ? ICON.lock : "") + '<span>' + l + '</span>' + (k !== "done" ? '<small></small>' : '') + '</li>').join("");
    $("#v3d").innerHTML = ICON.cube + "3D"; $("#v2d").innerHTML = ICON.square + "Flat";
    $("#km").innerHTML = lampsHtml(); paintMeter($("#km .meter"), "building");
    $("#pf-key").innerHTML = '<span class="pf on pfk">' + ICON.check + '<span>Proof</span></span>Tests passed. Click it to see the evidence';
    setPlayBtn("play");
    $("#plan").classList.toggle("show-data", ui.payloads);
    $("#payload-toggle").setAttribute("aria-pressed", String(ui.payloads));
    $("#payload-toggle").addEventListener("click", e => {
      ui.payloads = $("#plan").classList.toggle("show-data");
      e.currentTarget.setAttribute("aria-pressed", String(ui.payloads));
      writeUrl();
    });
    const picker = $("#history-step");
    picker.addEventListener("click", e => {
      const id = e.target.closest("button")?.dataset.history;
      if (!id || !stepOf(id)) return;
      picker.open = false;
      openSheet(id, {history:true});
      showHistory();
    });
    const info = $("#plan-info");
    document.addEventListener("click", e => {
      if (!info.contains(e.target)) info.open = false;
      if (!picker.contains(e.target)) picker.open = false;
    });
    picker.addEventListener("focusout", e => {
      if (e.relatedTarget && !picker.contains(e.relatedTarget)) picker.open = false;
    });

    $("#v3d").addEventListener("click", () => setFlat(false));
    $("#v2d").addEventListener("click", () => setFlat(true));
    $("#play").addEventListener("click", () => { const m = $("#play").dataset.mode; if (m === "play") play(); else if (m === "stop") stopBuild(); else backToLive(); });
    $("#driftBtn").addEventListener("click", () => {
      const p = plan(); if (!p) return;
      const d = p.steps.find(s => s.drift);
      if (d) openSheet(d.id); else $("#unplanned").scrollIntoView({behavior: RM ? "auto" : "smooth", block: "center"});
    });
    /* Esc: the viewer first, then the sheet; it never waits on an animation */
    window.addEventListener("keydown", e => {
      if (document.querySelector("#check-dialog[open]")) return;
      if (e.key !== "Escape" || !document.body.classList.contains("view-plan")) return;
      if ($("#plan-history")?.open) { e.stopPropagation(); return; }
      if (lb && lb.classList.contains("on")) { e.stopPropagation(); closeViewer(); return; }
      if (picker.open) { e.stopPropagation(); picker.open = false; picker.querySelector("summary").focus(); return; }
      if (info.open) { e.stopPropagation(); info.open = false; info.querySelector("summary").focus(); return; }
      if (openId) { e.stopPropagation(); closeSheet(); }
    }, true);
    bindStage(); bindSheet();
    setFlat(flat, true); paintCam();
  }
  /* the page's own script (which defines $, snap and render) runs after this
     file: wire the controls once it has */
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else setTimeout(init, 0);

  return {take, after, choose, pick, open: openSheet, stepOf, close: closeSheet, get flat(){ return flat; }, get ticket(){ return ui.plan; },
          lampOf, countsOf, noticeOf, hopKind, playOrder, redactHtml};
})();
