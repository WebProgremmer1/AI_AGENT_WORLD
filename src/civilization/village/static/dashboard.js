// The dashboard around the map: panel tabs, the feed filter and the clan board.
// Reads /api/clans/board, a read-only view; nothing here can change what villagers do.

// ---------- panel tabs ----------

const PANELS = ["clans", "relations", "survival", "people", "events", "saves", "numbers"];
function showPanel(name, focus = false) {
  if (!PANELS.includes(name)) name = "clans";
  for (const p of PANELS) {
    const tab = $(`tab-${p}`), on = p === name;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
    $(`panel-${p}`).hidden = !on;
    if (on && focus) tab.focus();
  }
  try { localStorage.setItem("village-panel", name); } catch { /* private mode */ }
}
for (const tab of document.querySelectorAll(".panel-tabs [role=tab]")) {
  tab.addEventListener("click", () => showPanel(tab.dataset.panel));
  tab.addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    const at = PANELS.indexOf(tab.dataset.panel);
    showPanel(PANELS[(at + step + PANELS.length) % PANELS.length], true);
    event.preventDefault();
  });
}
showPanel((() => { try { return localStorage.getItem("village-panel"); } catch { return null; } })());

// ---------- feed filter ----------

for (const button of document.querySelectorAll("[data-feed]")) {
  button.addEventListener("click", () => {
    for (const b of document.querySelectorAll("[data-feed]")) b.setAttribute("aria-pressed", String(b === button));
    $("feed").dataset.filter = button.dataset.feed;
  });
}

// ---------- icons (one stroke style, drawn here so they match) ----------

const ICON_PATHS = {
  crown: "M3 17h14M4 14l-1-8 4.5 3.5L10 4l2.5 5.5L17 6l-1 8z",
  hand: "M6 11V5.5a1.5 1.5 0 0 1 3 0V10m0-5.5a1.5 1.5 0 0 1 3 0V10m0-4a1.5 1.5 0 0 1 3 0v6c0 3-2 5-5 5s-4.5-1.5-6-4l-1.3-2.2a1.4 1.4 0 0 1 2.3-1.6L6 11",
  swap: "M4 7h11m0 0-3-3m3 3-3 3M16 13H5m0 0 3-3m-3 3 3 3",
  eye: "M2 10s3-5.5 8-5.5S18 10 18 10s-3 5.5-8 5.5S2 10 2 10zm8 2.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  coin: "M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14zm0-10v6m-2-4.5h3a1.5 1.5 0 0 1 0 3H8.5",
  wave: "M3 12c2-3 4 3 7 0s5 3 7 0",
  arrow: "M3 10h13m0 0-4-4m4 4-4 4",
};
function icon(name, label) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("class", `icon icon-${name}`);
  if (label) { svg.setAttribute("role", "img"); svg.setAttribute("aria-label", label); }
  else svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", ICON_PATHS[name]);
  svg.append(path);
  return svg;
}

// ---------- clan board ----------

const board = { data: null, lastEvent: -1, population: -1, previous: {}, sift: "all", fresh: new Map() };

const TAG = {
  leader: ["crown", "Leader"],
  thief: ["hand", "Stole"],
  corruptible: ["coin", "Corruptible"],
  tempted: ["coin", "Tempted"],
  switched: ["swap", "Switched"],
  wavering: ["wave", "Might switch"],
};
const SIFT_MATCH = {
  all: () => true,
  thief: (m) => m.thefts > 0,
  corruptible: (m) => m.steal_band !== "honest",
  switched: (m) => m.switches > 0,
  wavering: (m) => m.loyalty_band === "wavering",
};

function allCards() {
  if (!board.data) return [];
  return [...board.data.clans.flatMap((c) => c.members), ...board.data.loners];
}
function boardCard(id) { return allCards().find((m) => m.id === id) || null; }
function clanOf(id) { return board.data?.clans.find((c) => c.id === id) || null; }
const dayOf = (tick) => Math.floor(tick / (state.snap?.ticks_per_day || 40));

// A small coloured pill naming a clan; used in the inspector, timeline and crime list.
function clanPill(name, color) {
  const pill = el("span", name, "clan-pill");
  pill.style.setProperty("--clan", color);
  return pill;
}
function clanLine(card) {
  const line = el("p", undefined, "clan-line");
  const clan = clanOf(card.clan);
  if (clan) {
    line.append(clanPill(clan.name, clan.color), card.role === "leader" ? " leader" : " member");
  } else line.append(clanPill("No clan", "#78716c"));
  if (card.settlement) line.append(` · ${card.settlement}`);
  return line;
}

function person(id, withClan = true) {
  const m = boardCard(id);
  const b = el("button", undefined, "person");
  b.type = "button";
  const dot = el("span", undefined, "dot");
  dot.style.background = m?.color || "#78716c";
  b.append(dot, citizenName(id));
  if (withClan && m?.clan) b.style.setProperty("--clan", clanOf(m.clan)?.color || "#78716c");
  b.addEventListener("click", () => select(id));
  return b;
}

function badge(tag, m) {
  const [ic, text] = TAG[tag];
  const count = tag === "thief" ? m.thefts : tag === "switched" ? m.switches : 0;
  const span = el("span", undefined, `badge badge-${tag}`);
  span.append(icon(ic), count > 1 ? `${text} ×${count}` : text);
  return span;
}

function memberRow(m, clanColor, clanSettlement = null) {
  const li = el("li", undefined, "member");
  li.dataset.id = m.id;
  li.classList.toggle("dim", !SIFT_MATCH[board.sift](m));
  if (board.fresh.has(m.id)) li.classList.add("just-moved");
  const b = el("button", undefined, "member-button");
  b.type = "button";
  b.setAttribute("aria-pressed", String(state.selected === m.id));
  b.addEventListener("click", () => select(m.id));
  const dot = el("span", undefined, "dot");
  dot.style.background = m.color;
  const name = el("span", undefined, "member-name");
  name.append(m.name, el("small", jobName(m.occupation)));
  const badges = el("span", undefined, "badges");
  if (board.fresh.has(m.id)) badges.append(el("span", "Just joined", "badge badge-new"));
  if (clanSettlement && m.settlement && m.settlement !== clanSettlement) badges.append(el("span", `From ${m.settlement}`, "badge badge-outsider"));
  for (const tag of m.tags) if (TAG[tag]) badges.append(badge(tag, m));
  b.append(dot, name, badges);
  li.style.setProperty("--clan", clanColor);
  li.append(b);
  return li;
}

function clanCard(clan) {
  const card = el("article", undefined, "clan");
  card.style.setProperty("--clan", clan.color);
  const head = el("header");
  const title = el("h4", clan.name);
  const store = el("span", `${clan.store_food} food in the store`, "store");
  head.append(title, store);
  const leader = clan.members.find((m) => m.role === "leader");
  const meta = el("p", `${clan.members.length} ${clan.members.length === 1 ? "member" : "members"}`
    + (leader ? `, led by ${leader.name}` : ""), "clan-meta");
  const list = el("ul", undefined, "members");
  for (const m of clan.members) list.append(memberRow(m, clan.color, clan.settlement));
  card.append(head, meta, list);
  if (clan.barred.length) card.append(el("p", `Barred from the store: ${clan.barred.map(citizenName).join(", ")}`, "barred"));
  return card;
}

function renderBoard() {
  const data = board.data;
  if (!data) return;
  const root = $("clan-board");
  const blocks = [];
  const settlements = [...new Set(data.clans.map((c) => c.settlement).filter(Boolean))];
  const groups = settlements.length
    ? settlements.map((s) => [s, data.clans.filter((c) => c.settlement === s)])
    : [[null, data.clans]];
  for (const [settlement, clans] of groups) {
    const wrap = el("section", undefined, "settlement-clans");
    if (settlement) wrap.append(el("h3", `${settlement} village`));
    const grid = el("div", undefined, "clan-grid");
    for (const clan of clans) grid.append(clanCard(clan));
    wrap.append(grid);
    blocks.push(wrap);
  }
  if (data.loners.length) {
    const loners = clanCard({ id: "", name: "No clan", color: "#78716c", store_food: 0, barred: [], members: data.loners });
    loners.classList.add("loners");
    loners.querySelector(".store").textContent = "on their own";
    blocks.push(loners);
  }
  if (!data.clans.length && !data.loners.length) blocks.push(el("p", "Nobody lives here yet.", "hint"));
  root.replaceChildren(...blocks);
  renderSiftCounts();
  renderMoves();
  renderCrimes();
  renderTemptation();
  renderDrama();
}

function renderSiftCounts() {
  const cards = allCards();
  for (const b of document.querySelectorAll("[data-sift]")) {
    const key = b.dataset.sift;
    b.setAttribute("aria-pressed", String(key === board.sift));
    const base = b.dataset.label ||= b.textContent;
    b.textContent = key === "all" ? base : `${base} (${cards.filter(SIFT_MATCH[key]).length})`;
  }
}
for (const b of document.querySelectorAll("[data-sift]")) {
  b.addEventListener("click", () => { board.sift = b.dataset.sift; renderBoard(); });
}

function renderMoves() {
  const list = $("clan-moves");
  const moves = board.data.moves.slice().reverse();
  if (!moves.length) {
    list.replaceChildren(el("li", "Nobody has switched clans yet. Hunger and harsh rulings make villagers look elsewhere. Try “Hard times” under “Make something happen”.", "empty"));
    return;
  }
  list.replaceChildren(...moves.slice(0, 40).map((mv) => {
    const li = el("li");
    const from = clanPill(mv.from_name, mv.from_color);
    const to = clanPill(mv.to_name, mv.to_color);
    li.append(el("time", `Day ${dayOf(mv.tick)}`), person(mv.citizen, false), from, icon("arrow"), to);
    return li;
  }));
}

const RULING = {
  forgive: "was forgiven", no_action: "got off with no punishment", repay: "must pay the food back",
  bar: "is barred from the store for three days", expel: "was thrown out of the clan",
};
function renderCrimes() {
  const list = $("clan-crimes");
  const crimes = board.data.crimes.slice().reverse();
  if (!crimes.length) {
    list.replaceChildren(el("li", "No thefts yet. Hungry villagers with little honesty steal first. Try “Hard times” under “Make something happen”, after a few days when the clan stores hold food.", "empty"));
    return;
  }
  const color = (gid, name) => clanOf(gid)?.color || "#78716c";
  list.replaceChildren(...crimes.slice(0, 40).map((c) => {
    const li = el("li");
    const what = el("p", undefined, "crime-what");
    what.append(el("time", `Day ${dayOf(c.tick)}`), person(c.thief), ` took ${c.food} food from `, clanPill(c.group_name, color(c.group, c.group_name)));
    const story = el("p", undefined, "crime-story");
    let status, cls;
    if (!c.found_out) { status = "Secret: nobody has noticed yet."; cls = "secret"; }
    else if (!c.accused) { status = "Food found missing, but nobody has been blamed."; cls = "open"; }
    else if (c.wrong_person) { status = `The wrong villager was blamed: ${citizenName(c.accused)}!`; cls = "wrong"; }
    else {
      const answer = c.answer === "admitted" ? "admitted it" : c.answer === "denied" ? "denied it" : "was accused";
      status = `Caught. ${citizenName(c.accused)} ${answer}` + (c.outcome ? ` and ${RULING[c.outcome] || c.outcome}.` : ".");
      cls = "caught";
    }
    if (c.wrong_person && c.outcome) status += ` They ${RULING[c.outcome] || c.outcome}.`;
    story.append(icon(cls === "secret" ? "eye" : "hand"), el("span", status));
    li.className = `crime ${cls}`;
    li.append(what, story);
    return li;
  }));
}

function meter(value, kind, label) {
  const wrap = el("span", undefined, `meter meter-${kind}`);
  wrap.setAttribute("role", "img");
  wrap.setAttribute("aria-label", `${label}: ${value} of 100`);
  const fill = el("i");
  fill.style.width = `${Math.max(2, value)}%`;
  wrap.append(fill);
  return wrap;
}
function renderTemptation() {
  const cards = allCards().slice().sort((a, b) => b.steal_risk - a.steal_risk || a.loyalty - b.loyalty);
  const head = el("div", undefined, "tempt-row tempt-head");
  head.append(el("span", "Villager"), el("span", "Would steal when hungry"), el("span", "Would switch clans"));
  const rows = cards.map((m) => {
    const row = el("div", undefined, "tempt-row");
    row.classList.toggle("dim", !SIFT_MATCH[board.sift](m));
    const steal = { honest: "honest", tempted: "tempted", corruptible: "easily corrupted" }[m.steal_band];
    const leave = { loyal: "loyal", steady: "steady", wavering: "might switch" }[m.loyalty_band];
    const a = el("span", undefined, "tempt-cell");
    a.append(meter(m.steal_risk, m.steal_band, "Steal risk"), el("small", steal));
    const b = el("span", undefined, "tempt-cell");
    b.append(meter(100 - m.loyalty, m.loyalty_band, "Switch risk"), el("small", leave));
    row.append(person(m.id), a, b);
    return row;
  });
  $("clan-temptation").replaceChildren(head, ...rows);
}

// The newest switch or theft, as a headline, so the drama is noticed while it happens.
function renderDrama() {
  const latest = [
    ...board.data.moves.map((m) => ({ id: m.id, tick: m.tick, text: m.from_group ? `${citizenName(m.citizen)} left ${m.from_name} and joined ${m.to_name}.` : `${citizenName(m.citizen)} joined ${m.to_name}.`, kind: "move" })),
    ...board.data.crimes.map((c) => ({ id: c.id, tick: c.tick, text: `${citizenName(c.thief)} stole ${c.food} food from ${c.group_name}${c.found_out ? "." : ". Nobody knows… yet."}`, kind: "crime" })),
  ].sort((a, b) => b.id - a.id)[0];
  const drama = $("drama");
  drama.hidden = !latest;
  if (!latest) return;
  if (drama.dataset.id !== String(latest.id)) {
    drama.dataset.id = String(latest.id);
    drama.classList.remove("flash");
    void drama.offsetWidth; // restart the highlight
    drama.classList.add("flash");
  }
  drama.className = `drama drama-${latest.kind}${drama.classList.contains("flash") ? " flash" : ""}`;
  drama.replaceChildren(icon(latest.kind === "move" ? "swap" : "hand"), el("strong", `Day ${dayOf(latest.tick)}`), ` ${latest.text}`);
}

async function refreshBoard(force = false) {
  const snap = state.snap;
  if (!snap) return;
  if (!force && snap.last_event_id === board.lastEvent && snap.population === board.population) return;
  board.lastEvent = snap.last_event_id;
  board.population = snap.population;
  let data;
  try { data = await api("/api/clans/board"); } catch (err) { showError(err); return; }
  // Villagers whose clan changed since the last look get a short highlight.
  const now = performance.now();
  const before = board.previous;
  board.previous = {};
  for (const m of [...data.clans.flatMap((c) => c.members), ...data.loners]) {
    board.previous[m.id] = m.clan;
    if (m.id in before && before[m.id] !== m.clan) board.fresh.set(m.id, now);
  }
  for (const [id, t] of board.fresh) if (now - t > 6000) board.fresh.delete(id);
  board.data = data;
  renderBoard();
}

// Reset and load start a new story: forget the old clans so nothing flashes by mistake.
for (const id of ["reset", "load"]) {
  $(id).addEventListener("click", () => { board.previous = {}; board.fresh.clear(); board.lastEvent = -1; });
}
setInterval(refreshBoard, 1000);
refreshBoard(true);
