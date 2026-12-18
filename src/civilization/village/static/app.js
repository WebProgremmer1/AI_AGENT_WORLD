// Draws the village from server snapshots. The browser never decides where anyone goes:
// it only animates between positions the engine reported.
const TILE = 48;
const canvas = document.getElementById("map");
const ctx = canvas.getContext("2d");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = (id) => document.getElementById(id);

const state = {
  snap: null,
  from: {},          // citizen id -> {x, y} where the glide starts
  glideStart: 0,
  glideMs: 250,
  selected: null,
  lastEventId: 0,
  feed: [],
};

function placeName(id) {
  const b = state.snap?.buildings.find((x) => x.id === id);
  return b ? b.name : id;
}

const ACTIVITY = { idle: "idle", thinking: "thinking", moving: "walking", working: "working", resting: "resting", waiting: "waiting" };
const TALK = new Set(["message_sent"]);
const TRADE = new Set(["trade_accepted", "gift_given"]);
const OFFER = new Set(["trade_proposed", "trade_countered", "trade_rejected", "trade_cancelled", "trade_expired"]);
const HIDDEN_IN_FEED = new Set(["message_delivered", "wait_started"]);
const KIND_STYLE = {
  forest: { fill: "#4f7a45", roof: "#3c5f35" },
  workshop: { fill: "#9b7b5a", roof: "#6e5039" },
  market: { fill: "#d9c79a", roof: "#c69a1e" },
  farm: { fill: "#c9b45f", roof: "#8f7f3a" },
  home: { fill: "#c8a98a", roof: "#8a5a44" },
};

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `${response.status} ${response.statusText}`);
  }
  return response.json();
}

function showError(err) {
  const el = $("error");
  el.textContent = err ? `Couldn't reach the simulation: ${err.message}` : "";
  el.hidden = !err;
}

// ---------- drawing ----------

function noise(x, y) {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return s - Math.floor(s);
}

function drawGround(snap) {
  for (let y = 0; y < snap.height; y++) {
    for (let x = 0; x < snap.width; x++) {
      ctx.fillStyle = noise(x, y) > 0.5 ? "#b8c78c" : "#b1c185";
      ctx.fillRect(x * TILE, y * TILE, TILE, TILE);
      ctx.fillStyle = "rgba(60, 90, 40, 0.25)";
      for (let i = 0; i < 3; i++) {
        const px = x * TILE + noise(x + i, y * 3) * TILE;
        const py = y * TILE + noise(y + i, x * 5) * TILE;
        ctx.fillRect(px, py, 2, 3);
      }
    }
  }
  for (const o of snap.obstacles) {
    for (let dx = 0; dx < o.w; dx++) {
      for (let dy = 0; dy < o.h; dy++) {
        const x = (o.x + dx) * TILE, y = (o.y + dy) * TILE;
        if (o.kind === "water") {
          ctx.fillStyle = "#6c9fb4";
          ctx.fillRect(x, y, TILE, TILE);
          ctx.strokeStyle = "rgba(255,255,255,0.35)";
          ctx.beginPath(); ctx.moveTo(x + 8, y + 18); ctx.lineTo(x + 22, y + 18); ctx.stroke();
        } else {
          ctx.fillStyle = "#8b8d84";
          ctx.beginPath(); ctx.ellipse(x + TILE / 2, y + TILE / 2 + 4, 16, 12, 0, 0, Math.PI * 2); ctx.fill();
        }
      }
    }
  }
}

function drawBuildings(snap) {
  for (const b of snap.buildings) {
    const style = KIND_STYLE[b.kind];
    const x = b.x * TILE, y = b.y * TILE, w = b.w * TILE, h = b.h * TILE;
    if (b.kind === "forest") {
      for (let i = 0; i < b.w * b.h * 3; i++) {
        const tx = x + 10 + noise(i, 7) * (w - 20), ty = y + 10 + noise(3, i) * (h - 20);
        ctx.fillStyle = i % 2 ? style.fill : style.roof;
        ctx.beginPath(); ctx.arc(tx, ty, 11, 0, Math.PI * 2); ctx.fill();
      }
    } else if (b.kind === "farm") {
      ctx.fillStyle = style.fill; ctx.fillRect(x + 3, y + 3, w - 6, h - 6);
      ctx.strokeStyle = style.roof; ctx.lineWidth = 2;
      for (let row = y + 14; row < y + h - 6; row += 12) {
        ctx.beginPath(); ctx.moveTo(x + 10, row); ctx.lineTo(x + w - 10, row); ctx.stroke();
      }
    } else if (b.kind === "market") {
      ctx.fillStyle = style.fill; ctx.fillRect(x + 4, y + 4, w - 8, h - 8);
      ctx.fillStyle = style.roof;
      for (let i = 0; i < 3; i++) ctx.fillRect(x + 20 + i * 52, y + 14, 34, 16);
    } else {
      ctx.fillStyle = style.fill; ctx.fillRect(x + 4, y + 14, w - 8, h - 18);
      ctx.fillStyle = style.roof;
      ctx.beginPath(); ctx.moveTo(x, y + 18); ctx.lineTo(x + w / 2, y + 2); ctx.lineTo(x + w, y + 18); ctx.fill();
    }
    ctx.lineWidth = 1;
    // door: where citizens stand to work, rest or meet
    ctx.strokeStyle = "#22301e";
    ctx.setLineDash([3, 3]);
    ctx.strokeRect(b.door[0] * TILE + 3, b.door[1] * TILE + 3, TILE - 6, TILE - 6);
    ctx.setLineDash([]);
    label(b.name, x + w / 2, y + h - 6);
  }
}

function label(text, cx, by) {
  ctx.font = "600 13px 'Avenir Next', Avenir, sans-serif";
  const w = ctx.measureText(text).width + 10;
  ctx.fillStyle = "rgba(236, 238, 226, 0.9)";
  ctx.fillRect(cx - w / 2, by - 16, w, 18);
  ctx.fillStyle = "#22301e";
  ctx.textAlign = "center";
  ctx.fillText(text, cx, by - 3);
}

function citizenPositions(now) {
  const t = reducedMotion ? 1 : Math.min(1, (now - state.glideStart) / state.glideMs);
  const out = {};
  for (const c of state.snap.citizens) {
    const from = state.from[c.id] || c;
    out[c.id] = { x: from.x + (c.x - from.x) * t, y: from.y + (c.y - from.y) * t };
  }
  return out;
}

// Citizens sharing a tile are fanned out so nobody is hidden behind someone else.
function spread(pos) {
  const byTile = {};
  for (const c of state.snap.citizens) {
    const key = `${Math.round(pos[c.id].x)},${Math.round(pos[c.id].y)}`;
    (byTile[key] ||= []).push(c.id);
  }
  const offset = {};
  for (const ids of Object.values(byTile)) {
    ids.forEach((id, i) => {
      offset[id] = ids.length === 1 ? 0 : (i - (ids.length - 1) / 2) * 24;
    });
  }
  offset.crowded = new Set(Object.values(byTile).filter((ids) => ids.length > 1).flat());
  offset.rank = Object.fromEntries(Object.values(byTile).flatMap((ids) => ids.map((id, i) => [id, i])));
  return offset;
}

function drawCitizens(now) {
  const pos = citizenPositions(now);
  const offset = spread(pos);
  for (const c of state.snap.citizens) {
    const cx = pos[c.id].x * TILE + TILE / 2 + offset[c.id], cy = pos[c.id].y * TILE + TILE / 2;
    if (state.selected === c.id) {
      ctx.strokeStyle = "#c69a1e"; ctx.lineWidth = 4;
      ctx.beginPath(); ctx.arc(cx, cy, 19, 0, Math.PI * 2); ctx.stroke();
    }
    const crowded = offset.crowded.has(c.id);
    const radius = crowded ? 11 : 14;
    ctx.fillStyle = c.color;
    ctx.strokeStyle = "#22301e"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#fff";
    ctx.font = "700 14px Georgia, serif";
    ctx.textAlign = "center";
    ctx.fillText(c.name[0], cx, cy + 5);
    if (c.activity !== "idle") {
      ctx.font = "12px 'Avenir Next', sans-serif";
      ctx.fillStyle = "#22301e";
      const below = crowded && offset.rank[c.id] % 2 === 1;
      ctx.fillText(ACTIVITY[c.activity], cx, below ? cy + 26 : cy - 18);
    }
  }
  ctx.lineWidth = 1;
}

// Daylight follows the village clock: the one bit of atmosphere on the page.
// A day starts in the morning and ends at night, just before the daily meal.
function drawDaylight(snap) {
  const phase = snap.time_of_day / snap.ticks_per_day; // 0..1
  const dark = Math.min(1, Math.max(0, (phase - 0.65) / 0.25)) * 0.38;
  const warm = phase > 0.55 && phase < 0.85 ? Math.sin(((phase - 0.55) / 0.3) * Math.PI) * 0.12 : 0;
  ctx.fillStyle = `rgba(20, 30, 60, ${dark})`;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = `rgba(255, 200, 90, ${warm})`;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
}

function render(now) {
  if (state.snap) {
    drawGround(state.snap);
    drawBuildings(state.snap);
    drawDaylight(state.snap);
    drawCitizens(now);
  }
  requestAnimationFrame(render);
}

// ---------- panels ----------

function timeOfDayName(snap) {
  const p = snap.time_of_day / snap.ticks_per_day;
  const name = p < 0.15 ? "Morning" : p < 0.55 ? "Day" : p < 0.7 ? "Afternoon" : p < 0.85 ? "Evening" : "Night";
  return `${name}, tick ${snap.time_of_day} of ${snap.ticks_per_day}`;
}

function updateHeader(snap) {
  $("day").textContent = `Day ${snap.day}`;
  $("time-of-day").textContent = timeOfDayName(snap);
  $("population").textContent = `${snap.population} citizens`;
  $("event").textContent = snap.active_event ? snap.active_event : "no active event";
  $("woodlot").textContent = `forest: ${snap.woodlot_stock} wood, ${snap.open_offers} open ${snap.open_offers === 1 ? "offer" : "offers"}`
    + (snap.model_calls ? `, ${snap.model_calls} model decisions` : "");
  const play = $("play");
  play.textContent = snap.playing ? "Pause" : "Play";
  play.classList.toggle("playing", snap.playing);
  $("step").disabled = snap.playing;
  $("speed").value = String(snap.speed);
}

// Built once, then updated in place, so a click never lands on a replaced button.
const listRows = {};
function updateCitizenList(snap) {
  const list = $("citizens");
  for (const c of snap.citizens) {
    let row = listRows[c.id];
    if (!row) {
      const li = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.addEventListener("click", () => select(c.id));
      const dot = el("span", undefined, "dot");
      dot.style.background = c.color;
      const doing = el("span", "", "doing");
      button.append(dot, el("span", `${c.name}, ${c.occupation}`, "name"), doing);
      li.append(button);
      list.append(li);
      row = listRows[c.id] = { button, doing };
    }
    row.button.setAttribute("aria-pressed", String(state.selected === c.id));
    row.doing.textContent = c.activity === "moving" && c.destination ? `walking to ${placeName(c.destination)}` : ACTIVITY[c.activity];
  }
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function bar(value, kind) {
  const wrap = el("div", undefined, `bar ${kind}`);
  const fill = document.createElement("i");
  fill.style.width = `${value}%`;
  wrap.append(fill);
  return wrap;
}

async function renderInspector() {
  const box = $("inspector");
  if (!state.selected) return;
  let c;
  try {
    c = await api(`/api/citizens/${state.selected}`);
  } catch (err) {
    showError(err);
    return;
  }
  const who = el("div", undefined, "who");
  who.append(el("strong", c.name), el("span", c.occupation));
  const parts = [who, el("p", c.personality, "personality")];

  const dl = document.createElement("dl");
  const row = (term, value) => {
    dl.append(el("dt", term));
    const dd = document.createElement("dd");
    if (value instanceof Node) dd.append(value); else dd.textContent = value;
    dl.append(dd);
  };
  row("Goal", c.current_goal);
  row("Life goal", c.long_term_goal);
  const doing = c.activity.type === "moving" ? `walking to ${placeName(c.activity.destination)}` : ACTIVITY[c.activity.type];
  const left = c.activity.remaining_ticks;
  row("Doing", left ? `${doing} (${left} ${left === 1 ? "tick" : "ticks"} left)` : doing);
  row("Where", c.location ? placeName(c.location) : `on the road at ${c.x}, ${c.y}`);
  const inv = Object.entries(c.inventory).map(([k, v]) => `${v} ${k}`).join(", ");
  row("Has", c.equipped_tool_uses ? `${inv}; tool in hand (${c.equipped_tool_uses} uses left)` : inv);
  const hunger = document.createElement("div");
  hunger.append(`${c.needs.hunger} / 100`, bar(c.needs.hunger, "hunger"));
  row("Hunger", hunger);
  const energy = document.createElement("div");
  energy.append(`${c.needs.energy} / 100`, bar(c.needs.energy, "energy"));
  row("Energy", energy);
  parts.push(dl);
  if (c.last_summary) parts.push(el("p", `“${c.last_summary}”`, "said"));

  const name = (id) => state.snap?.citizens.find((x) => x.id === id)?.name || id;
  if (c.offers.length) {
    const offers = el("ul", undefined, "recent");
    for (const o of c.offers.slice().reverse()) {
      const goods = (b) => Object.entries(b).filter(([, n]) => n).map(([k, n]) => `${n} ${k === "tools" && n === 1 ? "tool" : k}`).join(", ");
      const give = goods(o.gives), want = goods(o.requests);
      const dir = o.proposer === c.id ? `to ${name(o.recipient)}` : `from ${name(o.proposer)}`;
      offers.append(el("li", `${o.id} ${dir}: ${give} for ${want}. ${o.status}`, o.status === "accepted" ? "done" : ""));
    }
    parts.push(el("h3", "Trades", "recent-title"), offers);
  }
  if (c.messages.length) {
    const talk = el("ul", undefined, "recent talk");
    for (const m of c.messages.slice().reverse()) {
      const who = m.sender === c.id ? `to ${name(m.recipient)}` : `from ${name(m.sender)}`;
      talk.append(el("li", `t${m.sent_tick} ${who}: “${m.text}”`));
    }
    parts.push(el("h3", "Conversations", "recent-title"), talk);
  }
  const recent = el("ul", undefined, "recent");
  for (const e of c.recent_events.slice().reverse()) {
    recent.append(el("li", `t${e.tick}: ${e.message}`, e.success ? "" : "failed"));
  }
  parts.push(el("h3", "Recent actions", "recent-title"), recent);
  box.replaceChildren(...parts);
}

function select(id) {
  state.selected = id;
  if (state.snap) updateCitizenList(state.snap);
  renderInspector();
}

function addToFeed(events, snap) {
  for (const e of events) {
    if (HIDDEN_IN_FEED.has(e.type)) continue;
    const kind = !e.success ? "failed" : TALK.has(e.type) ? "talk" : TRADE.has(e.type) ? "trade" : OFFER.has(e.type) ? "offer" : "";
    const li = el("li", undefined, kind);
    const day = Math.floor(e.tick / snap.ticks_per_day);
    li.append(el("time", `d${day} t${e.tick % snap.ticks_per_day}`), e.message);
    state.feed.unshift(li);
  }
  state.feed.length = Math.min(state.feed.length, 80);
  $("feed").replaceChildren(...state.feed);
}

// ---------- polling ----------

async function refresh() {
  try {
    const snap = await api("/api/snapshot");
    if (!state.snap || snap.tick !== state.snap.tick) {
      state.from = Object.fromEntries((state.snap?.citizens || snap.citizens).map((c) => [c.id, { x: c.x, y: c.y }]));
      state.glideStart = performance.now();
      state.glideMs = Math.min(400, 1000 / snap.speed);
      const { events } = await api(`/api/events?since=${state.lastEventId}`);
      if (events.length) {
        state.lastEventId = events[events.length - 1].id;
        addToFeed(events, snap);
      }
      state.snap = snap;
      updateCitizenList(snap);
      if (state.selected) renderInspector();
    }
    state.snap = snap;
    updateHeader(snap);
    showError(null);
  } catch (err) {
    showError(err);
  }
}

$("play").addEventListener("click", async () => {
  await api(state.snap?.playing ? "/api/pause" : "/api/play", { method: "POST" }).catch(showError);
  refresh();
});
$("step").addEventListener("click", async () => {
  await api("/api/step", { method: "POST" }).catch(showError);
  refresh();
});
$("speed").addEventListener("change", async (event) => {
  await api("/api/speed", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ticks_per_second: Number(event.target.value) }),
  }).catch(showError);
  refresh();
});
$("reset").addEventListener("click", async () => {
  await api("/api/reset", { method: "POST" }).catch(showError);
  state.lastEventId = 0; state.feed = []; state.snap = null;
  $("feed").replaceChildren();
  refresh();
});
canvas.addEventListener("click", (event) => {
  if (!state.snap) return;
  const rect = canvas.getBoundingClientRect();
  const x = ((event.clientX - rect.left) / rect.width) * canvas.width;
  const y = ((event.clientY - rect.top) / rect.height) * canvas.height;
  const pos = citizenPositions(performance.now());
  const offset = spread(pos);
  const hit = state.snap.citizens.find((c) => Math.hypot(pos[c.id].x * TILE + TILE / 2 + offset[c.id] - x, pos[c.id].y * TILE + TILE / 2 - y) < 16);
  if (hit) select(hit.id);
});

refresh();
setInterval(refresh, 200);
requestAnimationFrame(render);
