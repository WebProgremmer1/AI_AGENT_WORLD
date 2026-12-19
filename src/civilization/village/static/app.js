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
  tab: "overview",   // inspector tab
  metricsTick: -1,
};

function placeName(id) {
  const b = state.snap?.buildings.find((x) => x.id === id);
  return b ? b.name : id;
}

const ACTIVITY = { training: "training", idle: "idle", thinking: "thinking", moving: "walking", working: "working", resting: "resting", waiting: "waiting" };
const TALK = new Set(["message_sent"]);
const TRADE = new Set(["trade_accepted", "gift_given"]);
const OFFER = new Set(["trade_proposed", "trade_countered", "trade_rejected", "trade_cancelled", "trade_expired"]);
const ENV = new Set(["environment_started", "environment_ended", "environment_scheduled"]);
const HIDDEN_IN_FEED = new Set(["message_delivered", "wait_started"]);
const KIND_STYLE = {
  trail: {fill: "#baa985", roof: "#837351"},
  forest: { fill: "#4f7a45", roof: "#3c5f35" },
  workshop: { fill: "#9b7b5a", roof: "#6e5039" },
  market: { fill: "#d9c79a", roof: "#c69a1e" },
  farm: { fill: "#c9b45f", roof: "#8f7f3a" },
  quarry: { fill:"#99998b", roof:"#666757" },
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
  const contact = snap.first_contact;
  if (contact) {
    const [x, y] = contact.passage;
    const west = contact.settlements.Riverside.end_x;
    const east = contact.settlements.Hill.origin_x;
    ctx.fillStyle = "#d2bd90";
    ctx.fillRect(west * TILE, (y + .32) * TILE, (east - west) * TILE, .36 * TILE);
    if (!contact.opened) {
      ctx.fillStyle = "#54594e";
      ctx.fillRect(x * TILE, y * TILE, TILE, TILE);
    }
  }
  if (snap.community.winter) {
    ctx.fillStyle = "rgba(237,247,255,.7)";
    ctx.fillRect(0,0,canvas.width,canvas.height);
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
    if (b.kind === "trail" || b.planned) continue;
    const style = KIND_STYLE[b.kind];
    const x = b.x * TILE, y = b.y * TILE, w = b.w * TILE, h = b.h * TILE;
    if (b.kind === "forest") {
      for (let i = 0; i < b.w * b.h * 3; i++) {
        const tx = x + 10 + noise(i, 7) * (w - 20), ty = y + 10 + noise(3, i) * (h - 20);
        ctx.fillStyle = i % 2 ? style.fill : style.roof;
        ctx.beginPath(); ctx.arc(tx, ty, 11, 0, Math.PI * 2); ctx.fill();
      }
    } else if (b.kind === "farm") {
      const kinds = new Set((snap.active_events || []).map((e) => e.type));
      // the farm shows its conditions: parched in a drought, lush in a good harvest
      const fill = kinds.has("drought") ? "#b08a5c" : kinds.has("harvest") ? "#7fbf4d" : style.fill;
      ctx.fillStyle = fill; ctx.fillRect(x + 3, y + 3, w - 6, h - 6);
      ctx.strokeStyle = kinds.has("harvest") ? "#4d7f2e" : style.roof; ctx.lineWidth = 2;
      if (kinds.has("drought")) {
        ctx.save(); ctx.strokeStyle = "rgba(70, 45, 15, 0.7)"; ctx.lineWidth = 1.5;
        for (let i = 0; i < 6; i++) {
          const cx0 = x + 12 + noise(i, 11) * (w - 24), cy0 = y + 10 + noise(13, i) * (h - 20);
          ctx.beginPath(); ctx.moveTo(cx0, cy0); ctx.lineTo(cx0 + 8, cy0 + 5); ctx.lineTo(cx0 + 12, cy0 + 1); ctx.stroke();
        }
        ctx.restore();
      }
      const crop = snap.frontier?.crops[b.id];
      const progress = crop ? Math.min(1, (snap.tick - crop.planted) /
        (crop.ready - crop.planted)) : 0;
      for (let row = y + 14; row < y + h - 6; row += 12) {
        ctx.beginPath(); ctx.moveTo(x + 10, row); ctx.lineTo(x + w - 10, row); ctx.stroke();
        if (crop && !snap.crop_weather_blocked) {
          ctx.fillStyle = progress >= 1 ? "#d6b447" : "#568849";
          for (let col = x + 13; col < x + w - 9; col += 8) {
            ctx.fillRect(col, row - 2 - progress * 6, 3, 2 + progress * 6);
          }
        }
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
    const closed = snap.damaged_workshops?.includes(b.id);
    if (closed) {
      ctx.fillStyle = "rgba(130,32,16,.55)";
      ctx.fillRect(x,y,w,h);
    }
    label(closed ? "Workshop closed" : b.name, x + w / 2, y + h - 6);
  }
}

function label(text, cx, by) {
  ctx.font = "600 13px 'Avenir Next', Avenir, sans-serif";
  const w = ctx.measureText(text).width + 10;
  cx = Math.max(w/2, Math.min(canvas.width-w/2, cx));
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
  const offset = {y:{}, size:{}};
  for (const ids of Object.values(byTile)) {
    ids.forEach((id, i) => {
      const cols = Math.min(4,ids.length);
      const rows = Math.ceil(ids.length/cols);
      const current = Math.min(cols,ids.length-Math.floor(i/cols)*cols);
      const cx = (pos[id].x+.5)*TILE, cy = (pos[id].y+.5)*TILE;
      const dx = Math.max(12*current,Math.min(canvas.width-12*current,cx));
      const dy = Math.max(12*rows,Math.min(canvas.height-12*rows,cy));
      offset[id] = dx - cx + (i%cols - (current-1)/2)*24;
      offset.y[id] = dy - cy + (Math.floor(i/cols) - (rows-1)/2)*24;
      offset.size[id] = ids.length;
    });
  }
  offset.crowded = new Set(Object.values(byTile).filter((ids) => ids.length > 1).flat());
  offset.rank = Object.fromEntries(Object.values(byTile).flatMap((ids) => ids.map((id, i) => [id, i])));
  // Neighbours can spill onto one another even when their tiles differ.
  // Search outwards from each preferred position in the rendered frame.
  const placed = [];
  for (const {id} of state.snap.citizens) {
    const r = offset.crowded.has(id) ? 11 : 14;
    const x = (pos[id].x+.5)*TILE, y = (pos[id].y+.5)*TILE;
    const fits = (a,b) => a >= r+1 && b >= r+1 && a <= canvas.width-r-1 &&
      b <= canvas.height-r-1 && placed.every(p => Math.hypot(a-p.x,b-p.y) >= p.r+r+2);
    let a = x+offset[id], b = y+offset.y[id];
    if (!fits(a,b)) {
      search: for (let ring=1; ring<=8; ring++) {
        for (let i=0; i<8*ring; i++) {
          const angle = i*Math.PI/(4*ring);
          const u = x+ring*30*Math.cos(angle), v = y+ring*30*Math.sin(angle);
          if (fits(u,v)) { a=u; b=v; break search; }
        }
      }
    }
    offset[id] = a-x;
    offset.y[id] = b-y;
    placed.push({id,x:a,y:b,r});
  }
  offset.markers = placed;
  return offset;
}

function drawCitizens(now) {
  const pos = citizenPositions(now);
  const offset = spread(pos);
  state.markers = offset.markers;
  for (const c of state.snap.citizens) {
    const cx = pos[c.id].x * TILE + TILE / 2 + offset[c.id], cy = pos[c.id].y * TILE + TILE / 2 + offset.y[c.id];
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
    const peers = state.snap.citizens.filter(p => p.name[0] === c.name[0]);
    let label = c.name[0];
    if (peers.length > 1) {
      label = c.name.slice(0,2);
      if (peers.filter(p=>p.name.startsWith(label)).length > 1)
        label = c.name[0]+(peers.indexOf(c)+1);
    }
    ctx.font = label.length > 1 ? "700 11px sans-serif" : "700 14px Georgia, serif";
    ctx.textAlign = "center";
    ctx.fillText(label, cx, cy + 4, radius*1.7);
    if (c.activity !== "idle" && offset.size[c.id] <= 2) {
      ctx.font = "12px 'Avenir Next', sans-serif";
      ctx.fillStyle = "#22301e";
      const below = crowded && offset.rank[c.id] % 2 === 1;
      const baseline = below ? cy+26 : cy-18;
      const clear = offset.markers.every(p => p.id === c.id ||
        Math.abs(p.x-cx) > p.r+28 || Math.abs(p.y-baseline+5) > p.r+6);
      if (clear) ctx.fillText(ACTIVITY[c.activity], cx, baseline);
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

let worldView;
try {
  worldView = createVillageView($("world"), select);
  canvas.hidden = true;
  document.querySelectorAll("[data-camera]").forEach(b => b.onclick = () => worldView.command(b.dataset.camera));
} catch (error) {
  $("world").hidden = true;
  document.querySelector(".camera-bar").hidden = true;
  console.warn("3D renderer unavailable", error);
}

function render(now) {
  if (state.snap && worldView) {
    worldView.draw(state.snap,citizenPositions(now),state.selected,now);
  } else if (state.snap) {
    drawGround(state.snap);
    drawBuildings(state.snap);
    drawDaylight(state.snap);
    drawCitizens(now);
    if (state.snap.first_contact) {
      ctx.textAlign = "left";
      ctx.font = "bold 22px Georgia";
      ctx.fillStyle = "#243727";
      for (const [name, stock] of Object.entries(state.snap.first_contact.settlements)) {
        ctx.fillText(name, (stock.origin_x + .45) * TILE, canvas.height - .5 * TILE);
      }
    }
  }
  requestAnimationFrame(render);
}

// ---------- panels ----------

function timeOfDayName(snap) {
  const p = snap.time_of_day / snap.ticks_per_day;
  const name = p < 0.15 ? "Morning" : p < 0.55 ? "Day" : p < 0.7 ? "Afternoon" : p < 0.85 ? "Evening" : "Night";
  return `${name}, tick ${snap.time_of_day} of ${snap.ticks_per_day}`;
}

const EVENT_NAME = { winter:"winter",storm:"rainstorm", hurricane:"hurricane", drought: "drought", harvest: "abundant harvest", wood_shortage: "wood shortage" };

function updateActiveEvents(snap) {
  const items = (snap.active_events || []).map((e) => {
    const days = (e.end_tick - snap.tick) / snap.ticks_per_day;
    const li = el("li", e.public_description, e.type);
    li.append(el("span", `${days.toFixed(1)} days left`, "left"));
    return li;
  });
  $("active-events").replaceChildren(...items);
}

function renderClans(snap) {
  const politics = snap.clan_politics || {};
  const dispute = politics.dispute;
  const select = $("clan-claim");
  const side = $("clan-side");
  side.options[2].hidden = !politics.leaders?.Meadow;
  if (side.selectedOptions[0].hidden) side.value = "Riverside";
  const clan = side.value;
  const other = clan === "Riverside" ? "Hill" : "Riverside";
  const claims = politics.claims || [];
  const selected = Math.min(Number(select.value), claims.length - 1);
  select.replaceChildren(...claims.map((claim, index) => new Option(claim.text, index)));
  select.value = selected < 0 ? "" : String(selected);
  select.disabled = !claims.length;
  const war = politics.at_war;
  const pending = dispute?.demands.includes(clan);
  $("clan-options").hidden = !dispute;
  const site = $("clan-site");
  const resources = snap.buildings.filter(b => ["forest", "farm", "quarry"].includes(b.kind));
  if (Array.from(site.options).map(o => o.value).join() !== resources.map(b => b.id).join()) {
    site.replaceChildren(...resources.map(b => new Option(b.name, b.id)));
  }
  const actor = $("clan-citizen");
  const prior = actor.value;
  const members = Object.entries(politics.membership || {})
    .filter(([, member]) => member === clan).map(([id]) => id);
  if (Array.from(actor.options).map(option => option.value).join() !== members.join()) {
    actor.replaceChildren(...members.map(id => new Option(citizenName(id), id)));
    actor.value = members.includes(prior) ? prior : (politics.leaders?.[clan] || "");
  }
  const neutral = clan === "Meadow";
  const offer = dispute?.peace_offer;
  const pactDuty = neutral && war && dispute.defense_pact && !dispute.pact_response
    && dispute.defense_pact !== dispute.wars.at(-1).declared_by;
  const enabled = {
    start: !dispute && !snap.first_contact, demand: dispute && !war && !pending && !neutral,
    reject: dispute && !war && !neutral && dispute.demands.includes(other)
      && !dispute.rejected.includes(other),
    declare: dispute && !war && !neutral && dispute.rejected.includes(clan)
      && dispute.tension >= 55 && dispute.nonaggression_until <= snap.tick
      && politics.declaration_approved[clan],
    contest: war && !neutral && dispute.truce_until <= snap.tick,
    peace: dispute && !offer && !neutral && (war || dispute.demands.length),
    ceasefire: war && !offer && !neutral,
    accept: offer && !neutral && !offer.startsWith(clan + ":"),
    pact: politics.leaders?.Meadow && !war && !dispute.defense_pact
      && (!neutral || dispute.pact_offer),
    honor: pactDuty, refuse: pactDuty,
    mediate: neutral && !dispute.defense_pact && offer?.endsWith(":peace"),
    investigate: selected >= 0,
    site: dispute && !war && !dispute.demands.length && !neutral,
    leadership: dispute && !war && actor.value !== politics.leaders[clan],
    governance: dispute && !war && !pending && !neutral,
    vote: dispute && !war && dispute.rejected.includes(clan) && politics.voters[clan]?.includes(actor.value)
      && !Object.hasOwn(dispute.ballots[clan] || {}, actor.value),
    counteroffer: offer && !neutral && !offer.startsWith(clan + ":"),
    reject_offer: offer && !neutral && !offer.startsWith(clan + ":"),
    nonaggression: dispute && !war && !neutral && dispute.nonaggression_until <= snap.tick
      && dispute.nonaggression_offer !== clan,
    challenge: selected >= 0 && !!claims[selected].beliefs[actor.value],
    apologize: selected >= 0 && claims[selected].accused && claims[selected].author === actor.value,
    guard: war && !neutral, escort: war && !neutral, stand_down: war && !neutral,
    contribute: war && !neutral, supply: war && neutral, repair: dispute && !war,
    leave: dispute && !!actor.value && actor.value !== politics.leaders[clan],
  };
  for (const button of document.querySelectorAll("[data-clan-order]")) {
    button.disabled = !enabled[button.dataset.clanOrder];
  }
  const level = dispute?.tension || 0;
  const band = level >= 80 ? "Critical" : level >= 55 ? "Hostile" : level >= 30 ? "Uneasy" : "Peaceful";
  $("clan-status").textContent = dispute
    ? `${band} · ${level}/100 · ${war ? "At war" : "At peace"} · ${placeName(dispute.location)}`
    : snap.first_contact ? "Village diplomacy begins after the first encounter."
      : "Form clans, then schedule a storm in the experiment panel.";
  const detail = [];
  if (offer) {
    const terms = offer.endsWith(":peace") ? ` · ${dispute.peace_terms}` : "";
    detail.push(el("p", offer.replace(":", " offered ") + terms));
  }
  if (dispute?.governance[clan] && !neutral) {
    const votes = Object.values(dispute.ballots[clan] || {});
    detail.push(el("p", `${dispute.governance[clan]} rule · ${votes.filter(Boolean).length} for war · ${votes.filter(v => !v).length} against`));
  }
  if (dispute?.nonaggression_until > snap.tick) {
    detail.push(el("p", `Nonaggression through tick ${dispute.nonaggression_until - 1}.`));
  }
  if (dispute?.defense_pact) {
    detail.push(el("p", `Meadow has a defense pact with ${dispute.defense_pact}.`));
  }
  if (dispute?.truce_until > snap.tick) {
    detail.push(el("p", `Ceasefire through tick ${dispute.truce_until - 1}.`));
  }
  const speech = $("clan-speech");
  speech.textContent = politics.speech?.message || "";
  speech.hidden = !speech.textContent;
  if (dispute?.controller) detail.push(el("p", `${dispute.controller} controls the disputed site.`));
  if (war) detail.push(el("p", Object.entries(dispute.exhaustion)
    .map(([name, value]) => `${name} exhaustion ${value}/100`).join(" · ")));
  const agreement = dispute?.agreements.at(-1);
  if (agreement) detail.push(el("p", `Last agreement · ${agreement.term} · ${agreement.fulfilled ? "fulfilled" : "pending"}`));
  const claim = claims[selected];
  if (claim) {
    const beliefs = Object.values(claim.beliefs);
    const counts = ["believes", "unsure", "disbelieves"]
      .map(stance => `${beliefs.filter(value => value === stance).length} ${stance}`);
    detail.push(el("p", `${citizenName(claim.author)} · Tick ${claim.tick} · ${counts.join(" · ")}`));
    if (claim.derived_from !== null) {
      detail.push(el("p", `Derived from “${claims[claim.derived_from].text}”`));
    }
    const incident = politics.incidents[claim.incident];
    detail.push(el("p", `Observer record · ${incident.cause} · ${incident.food_lost} food lost`, "hint"));
    for (const r of claim.receptions.slice(-8)) {
      detail.push(el("p", `Tick ${r.tick} · ${citizenName(r.speaker)} → ${citizenName(r.listener)}`));
    }
    for (const finding of politics.findings.filter(f => f.claim === selected)) {
      detail.push(el("p", `${citizenName(finding.actor)} found the claim ${finding.result}.`));
    }
  }
  $("clan-detail").replaceChildren(...detail);
}

for (const id of ["clan-side", "clan-claim", "clan-citizen"]) {
  $(id).addEventListener("change", () => { if (state.snap) renderClans(state.snap); });
}
for (const button of document.querySelectorAll("[data-clan-order]")) {
  button.addEventListener("click", async () => {
    try {
      await api("/api/clans", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          action: button.dataset.clanOrder, clan: $("clan-side").value,
          claim: Number($("clan-claim").value),
          citizen: $("clan-citizen").value || null,
          site: $("clan-site").value || null,
          approve: button.dataset.approve !== "false",
          governance: $("clan-governance").value,
          term: $("clan-term").value,
          resource: $("clan-resource").value,
        }),
      });
      await refresh();
    } catch (err) {
      showError(err);
    }
  });
}

$("clan-perspective-open").addEventListener("click", async () => {
  const report = $("clan-perspective-report");
  const id = state.selected;
  if (!id) {
    report.textContent = "Select a citizen on the map or in the citizen list.";
    return;
  }
  try {
    const view = await api(`/api/clans/perspective/${encodeURIComponent(id)}`);
    const lines = [el("strong", citizenName(id))];
    for (const incident of view.firsthand) {
      lines.push(el("p", `Witnessed ${incident.cause} at ${placeName(incident.location)} · tick ${incident.tick}`));
    }
    for (const claim of view.claims) {
      const speakers = claim.sources.map(r => `${citizenName(r.speaker)} at tick ${r.tick}`);
      lines.push(el("p", `${claim.text} · ${claim.stance} · ${speakers.join(", ") || "own account"}`));
    }
    for (const finding of view.findings) {
      lines.push(el("p", `${citizenName(finding.investigator)} found “${finding.text}” ${finding.result}.`));
    }
    if (lines.length === 1) lines.push(el("p", "This citizen has no relevant accounts."));
    report.replaceChildren(...lines);
  } catch (err) {
    showError(err);
  }
});

function updateHeader(snap) {
  renderClans(snap);
  if (snap.frontier) {
    const planned = snap.buildings.filter(b => b.planned).length;
    const building = Object.keys(snap.frontier.construction).length;
    const crops = Object.values(snap.frontier.crops);
    $("frontier-status").textContent =
      `${planned} unfinished sites · ${building} under construction · ${crops.length} planted fields`
      + (snap.crop_weather_blocked ? " · Crops cannot grow in this weather." : "");
  } else {
    $("frontier-status").textContent = "Survey a site to open new land for construction.";
  }
  $("expansion-settlement").disabled = !snap.first_contact;
  const contact = snap.first_contact;
  $("first-contact").hidden = !contact;
  $("world").hidden = !worldView;
  canvas.hidden = !!worldView;
  document.querySelector(".camera-bar").hidden = !worldView;
  if (contact) {
    const meeting = contact.first_meeting === null
      ? "No cross-village encounter yet." : `First contact at tick ${contact.first_meeting}.`;
    const opening = contact.opened
      ? `Mountain pass opened at tick ${contact.open_tick}.`
      : `Mountain pass closed until tick ${contact.open_tick}.`;
    const relations = contact.tension === null ? "" :
      ` ${contact.at_war ? "At war" : "At peace"} · tension ${contact.tension}/100.`;
    $("pass-status").textContent = `${opening} ${meeting}${relations}`;
    $("settlement-stocks").replaceChildren(
      ...Object.entries(contact.settlements).map(([name, stock]) =>
        el("p", `${name} · ${stock.citizens.length} residents · ${stock.pantry} pantry food · ${stock.food} food held · ${stock.wood}/${stock.capacity} forest wood`)
      )
    );
    const chronicle = $("contact-chronicle");
    const latest = contact.chronicle.at(-1);
    const mark = latest ? latest.join("|") : "";
    if (chronicle.dataset.last !== mark) {
      chronicle.replaceChildren(...contact.chronicle.slice().reverse().map(([tick, text]) =>
        el("li", `Tick ${tick} · ${text}`)
      ));
      chronicle.dataset.last = mark;
    }
  }
  $("day").textContent = `Day ${snap.day}`;
  $("time-of-day").textContent = timeOfDayName(snap);
  $("population").textContent = `${snap.population} citizens`;
  const active = snap.active_events || [];
  $("event").textContent = active.length ? active.map((e) => EVENT_NAME[e.type]).join(" and ") : "no active event";
  $("event").classList.toggle("active", active.length > 0);
  updateActiveEvents(snap);
  $("woodlot").textContent = `forest: ${snap.woodlot_stock} wood, ${snap.open_offers} open ${snap.open_offers === 1 ? "offer" : "offers"}`
    + (snap.forest_limit ? `, limit ${snap.forest_limit} per person per day` : "")
    + (snap.model_calls ? `, ${snap.model_calls} model decisions` : "");
  const life = snap.community;
  $("village-life").textContent = [
    `Pantry · ${life.pantry} food`, life.sharing_custom ? `Sharing custom · ${life.contributors} donors` : null,
    snap.damaged_workshops?.length ? "Workshop closed · repair with 2 wood or 1 stone" : null,
    life.sheltered ? "Winter shelter built" : null,
    life.ballot ? `Forest vote open · ${life.votes} ballots` : null,
    ...life.technologies
  ].filter(Boolean).join("   /   ");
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
  if (!state.selected || !snap.citizens.some(c => c.id === state.selected)) {
    if (state.selected) $("inspector").replaceChildren(el("p", "Select a citizen.", "hint"));
    state.selected = null;
  }
  for (const id of Object.keys(listRows)) {
    if (!snap.citizens.some(c => c.id === id)) {
      listRows[id].button.parentElement.remove();
      delete listRows[id];
    }
  }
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
    row.button.querySelector(".dot").style.background = c.color;
    row.button.querySelector(".name").textContent = `${c.name}, ${c.occupation}`;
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
  if (!state.snap || state.selected !== c.id) return;
  const who = el("div", undefined, "who");
  who.append(el("strong", c.name), el("span", c.occupation));
  const parts = [who, el("p", c.personality, "personality"), tabs()];
  if (state.tab === "relationships") {
    box.replaceChildren(...parts, ...relationshipsView(c));
    return;
  }
  if (state.tab === "memory") {
    box.replaceChildren(...parts, ...memoryView(c));
    return;
  }

  if (state.tab === "decisions") {
    const history = el("div", undefined, "history");
    for (const g of c.goal_history.slice().reverse()) {
      history.append(el("p", `#${g.id} · ${g.data.previous} · reported ${g.data.reported_status}. ${g.summary} Next event #${g.data.next_event}.`));
    }
    for (const d of c.decisions.slice().reverse()) {
      const a = d.decision, seen = d.observation;
      history.append(el("strong", `Tick ${d.tick} · ${a.action.type.replaceAll("_"," ")} · #${d.event_id}`),
        el("p", a.summary || "No summary."),el("p", d.error || "Action accepted.", d.error?"error":"hint"));
      if (seen.inventory) history.append(el("p", `Observed at tick ${seen.tick} · ${seen.inventory.food} food · hunger ${seen.hunger} · energy ${seen.energy}. ${seen.events.join(", ")}`, "hint"));
    }
    if (!history.children.length) history.textContent = "No decisions recorded yet.";
    box.replaceChildren(...parts,history);
    return;
  }
  const dl = document.createElement("dl");
  const row = (term, value) => {
    dl.append(el("dt", term));
    const dd = document.createElement("dd");
    if (value instanceof Node) dd.append(value); else dd.textContent = value;
    dl.append(dd);
  };
  if (state.snap?.forest_limit) row("Forest", `${c.harvested_today} of ${state.snap.forest_limit} wood today`);
  if (c.activity.training_for) row("Studying", c.activity.training_for);
  if (c.weather_injury_until > state.snap.tick) {
    row("Health", `Recovering from a weather injury until tick ${c.weather_injury_until}`);
  }
  if (c.wealthy_merchant) row("Visitor", "Wealthy merchant");
  if (c.first_contact) {
    row("Settlement", c.first_contact.settlement);
    const contacts = c.first_contact.known_visitors.map(citizenName);
    row("Visitors met", contacts.join(", ") || "None yet");
    const reports = c.first_contact.warnings.map(citizenName);
    if (reports.length) row("Heard warnings about", reports.join(", "));
  }
  const knowledge = c.clan_knowledge;
  if (knowledge?.clan) {
    row("Clan", `${knowledge.clan} · ${knowledge.position} on war`);
    if (knowledge.duty) row("Clan duty", knowledge.duty);
    if (knowledge.injured) row("Health", "Recovering from an injury");
    for (const incident of knowledge.firsthand) {
      row("Firsthand", `${incident.cause} at ${placeName(incident.location)} · Tick ${incident.tick}`);
    }
    for (const claim of knowledge.claims) {
      const source = claim.sources.map(r => citizenName(r.speaker)).join(", ") || "own statement";
      row("Claim", `${claim.stance} · ${claim.text} · heard from ${source}`);
    }
  }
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
      talk.append(el("li", `t${m.sent_tick} ${m.offer_id || ""} ${who}: “${m.text}”`));
    }
    parts.push(el("h3", "Conversations", "recent-title"), talk);
  }
  const recent = el("ul", undefined, "recent");
  for (const e of c.recent_events.slice().reverse()) {
    recent.append(el("li", `t${e.tick} #${e.id} · ${e.message}`, e.success ? "" : "failed"));
  }
  parts.push(el("h3", "Recent actions", "recent-title"), recent);
  box.replaceChildren(...parts);
}

const TABS = [["overview", "Overview"], ["relationships", "Relationships"], ["memory", "Memory"], ["decisions", "Decisions"]];

function tabs() {
  const bar = el("div", undefined, "tabs");
  bar.setAttribute("role", "tablist");
  for (const [id, text] of TABS) {
    const b = el("button", text);
    b.type = "button";
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(state.tab === id));
    b.addEventListener("click", () => { state.tab = id; renderInspector(); });
    bar.append(b);
  }
  return bar;
}

const citizenName = (id) => state.snap?.citizens.find((x) => x.id === id)?.name || id;

function relationshipsView(c) {
  const out = [el("p", "Each side's own view, from what actually happened. Scores run from −100 to 100.", "hint")];
  for (const [other, both] of Object.entries(c.relationships)) {
    const box = el("div", undefined, "rel");
    const name = citizenName(other);
    box.append(el("h4", name));
    const line = (who, r) => {
      const p = el("p", undefined, "scores");
      p.append(`${who}: `, el("b", `trust ${r.trust}, affinity ${r.affinity}, respect ${r.respect}`), el("span", r.label, "tag"));
      return p;
    };
    box.append(line(`${c.name} → ${name}`, both.toward), line(`${name} → ${c.name}`, both.from));
    const history = both.toward.history.slice(-5).reverse();
    if (history.length) {
      const ul = el("ul", undefined, "recent");
      for (const h of history) {
        const li = el("li", `t${h.tick} ${h.dimension} ${h.delta > 0 ? "+" : ""}${h.delta}: ${h.reason}`);
        li.append(el("span", `evt-${h.event_id}`, "src"));
        ul.append(li);
      }
      box.append(ul);
    }
    out.push(box);
  }
  return out;
}

function memoryItem(m) {
  const li = el("li", `t${m.created_tick}: ${m.content}`);
  if (m.provenance === "reported_statement") li.append(el("span", "what they said", "tag reported"));
  if (m.provenance === "inference") li.append(el("span", "belief", "tag inference"));
  const sources = [...m.source_memory_ids, ...m.source_event_ids.map((id) => `evt-${id}`)];
  if (sources.length) li.append(el("span", `${m.memory_id} ← ${sources.join(", ")}`, "src"));
  return li;
}

function memoryView(c) {
  const out = [el("p", "Private to this citizen. Beliefs are their own conclusions and may be wrong.", "hint")];
  const section = (title, items) => {
    out.push(el("h3", title, "recent-title"));
    const ul = el("ul", undefined, "recent");
    if (!items.length) ul.append(el("li", "nothing yet"));
    for (const m of items.slice().reverse()) ul.append(memoryItem(m));
    out.push(ul);
  };
  section("Beliefs", c.memories.beliefs);
  section("Recent (working memory)", c.memories.working);
  section("Long-term memories", c.memories.episodic);
  return out;
}

// ---------- experiments, saves and figures ----------

function setStatus(text) { $("exp-status").textContent = text; }

async function refreshSaves() {
  try {
    const { saves } = await api("/api/saves");
    const list = $("save-list");
    const previous = list.value;
    const options = saves.map((s) => {
      const o = el("option", `${s.name} (day ${s.day}, tick ${s.tick})`);
      o.value = s.name;
      o.dataset.ticks = s.ticks_per_day;
      return o;
    });
    if (!options.length) { const o = el("option", "(none yet)"); o.value = ""; options.push(o); }
    list.replaceChildren(...options);
    if (options.some(o => o.value === previous)) list.value = previous;
  } catch (err) { showError(err); }
}

function table(headers, rows) {
  const t = document.createElement("table");
  const head = document.createElement("tr");
  for (const h of headers) head.append(el("th", h));
  t.append(head);
  for (const r of rows) {
    const tr = document.createElement("tr");
    r.forEach((cell, i) => tr.append(el("td", String(cell), i ? "num" : "")));
    t.append(tr);
  }
  return t;
}

async function refreshMetrics(snap) {
  if (snap.tick === state.metricsTick) return;
  state.metricsTick = snap.tick;
  let m;
  try { m = await api("/api/metrics"); } catch (err) { showError(err); return; }
  renderSocial(m, snap);
  const block = (title, ...content) => { const d = document.createElement("div"); d.append(el("h3", title), ...content); return d; };
  const offers = table(["Offers", "count"], Object.entries(m.offers_by_status).map(([k, n]) => [k, n]));
  const ex = m.exchanges.filter((e) => e.pair !== "mixed");
  const exchanges = ex.length
    ? table(["Pair", "traded", "rate"], ex.map((e) => {
        const [a, b] = e.pair.split("/");
        return [e.pair, `${e[a]} ${a} ↔ ${e[b]} ${b}`, `${e.ratio} ${e.unit}`];
      }))
    : el("p", "No completed trades yet.", "hint");
  const ids = Object.keys(m.stocks);
  const items = Object.keys(m.totals);
  const stocks = table(["Citizen", ...items, "hungry days"],
    ids.map(id => [citizenName(id), ...items.map(k => m.stocks[id][k] || 0), m.hungry_days[id]]));
  const jobs = table(["Job","people",...items,"hungry days"],
    Object.entries(m.by_job).map(([job,r]) => [job,r.citizens,...items.map(k=>r[k] || 0),r.hungry_days]));
  $("chronicle").replaceChildren(...m.chronicle.slice().reverse().map(e=>el("li",`#${e.id} · t${e.tick} · ${e.text}`)));
  const distribution = el("div");
  for (const k of items) {
    const bar = el("div",undefined,"distribution");
    distribution.append(el("strong", `${m.totals[k]} ${k}`),bar);
    for (const c of snap.citizens) {
      const share = el("span");
      const qty = m.stocks[c.id]?.[k] || 0;
      share.title = `${c.name} · ${qty} ${k}`;
      share.style.width = (100*qty/(m.totals[k] || 1))+"%";
      share.style.backgroundColor = c.color;
      bar.append(share);
    }
  }
  const changes = el("ul");
  for (const ch of m.relationship_changes.slice(-6).reverse()) {
    changes.append(el("li", `t${ch.tick} ${citizenName(ch.source)} → ${citizenName(ch.target)}: ${ch.dimension} ${ch.delta > 0 ? "+" : ""}${ch.delta} (evt-${ch.event_id})`));
  }
  if (!m.relationship_changes.length) changes.append(el("li", "none yet"));
  $("metrics").replaceChildren(
    block("Trade offers", offers, el("p", `${m.proposed} proposed, including counters`, "hint")),
    block("Distribution", distribution),
    block("By job", jobs),
    block("Actual exchanges", exchanges, el("p", `${m.gifts.length} gift${m.gifts.length === 1 ? "" : "s"} given`, "hint")),
    block("Stocks and hunger", stocks,
      el("p", `${m.pantry_meals} pantry meals served · ${snap.community.pantry} shared food · ${Object.values(m.hungry_days).reduce((a,b)=>a+b,0)} missed meals`, "hint"),
      el("p", `Combined food covers ${((m.totals.food+snap.community.pantry)/Math.max(1,snap.population*snap.community.meal_cost)).toFixed(1)} days at current daily rations if shared evenly.`, "hint"), el("p", `Totals: ${m.totals.food} food, ${m.totals.wood} wood, ${m.totals.tools} tools; forest ${m.woodlot_stock} wood`, "hint")),
    block("Relationship changes", changes),
  );
}

function select(id) {
  state.selected = id;
  if (state.snap) updateCitizenList(state.snap);
  renderInspector();
}

function addToFeed(events, snap) {
  for (const e of events) {
    if (HIDDEN_IN_FEED.has(e.type)) continue;
    const kind = !e.success ? "failed" : ENV.has(e.type) ? "env" : TALK.has(e.type) ? "talk" : TRADE.has(e.type) ? "trade" : OFFER.has(e.type) ? "offer" : "";
    const li = el("li", undefined, kind);
    const day = Math.floor(e.tick / snap.ticks_per_day);
    const detail = e.type === "voted" ? ` ${e.data.limit} wood per day. ${e.summary}` : "";
    li.append(el("time", `d${day} t${e.tick % snap.ticks_per_day}`), e.message+detail);
    state.feed.unshift(li);
  }
  state.feed.length = Math.min(state.feed.length, 80);
  $("feed").replaceChildren(...state.feed);
}

// ---------- polling ----------

// One refresh at a time: a click-triggered refresh racing the timer would fetch the same
// new events twice and show them twice in the feed.
let refreshing = false;
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const snap = await api("/api/snapshot");
    if (!state.snap || snap.tick !== state.snap.tick) {
      if (canvas.width !== snap.width * TILE || canvas.height !== snap.height * TILE) {
        canvas.width = snap.width * TILE;
        canvas.height = snap.height * TILE;
      }
      state.from = Object.fromEntries((state.snap?.citizens || snap.citizens).map((c) => [c.id, { x: c.x, y: c.y }]));
      state.glideStart = performance.now();
      state.glideMs = Math.min(400, 1000 / snap.speed);
    }
    const citizensChanged = !state.snap || snap.tick !== state.snap.tick
      || snap.last_event_id !== state.snap.last_event_id;
    if (snap.last_event_id > state.lastEventId) {
      const { events } = await api(`/api/events?since=${state.lastEventId}`);
      if (events.length) {
        state.lastEventId = events[events.length - 1].id;
        worldView?.signal(events,snap.tick);
        addToFeed(events, snap);
      }
    }
    if (citizensChanged) {
      state.snap = snap;
      updateCitizenList(snap);
      if (state.selected) renderInspector();
    }
    state.snap = snap;
    updateHeader(snap);
    refreshMetrics(snap);
    showError(null);
  } catch (err) {
    showError(err);
  } finally {
    refreshing = false;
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
  state.lastEventId = 0; state.feed = []; state.snap = null; state.metricsTick = -1;
  $("feed").replaceChildren();
  refresh();
});
$("expansion-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    await api("/api/expansion", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({kind: $("expansion-kind").value,
        settlement: $("expansion-settlement").value}),
    });
    await refresh();
  } catch (err) {
    showError(err);
  }
});

$("exp-type").addEventListener("change", (event) => {
  const drought = event.target.value === "drought";
  $("exp-days").disabled = !["winter","drought","harvest","wood_shortage","storm","hurricane"].includes(event.target.value);
  $("exp-severity").disabled = !drought;
  if (!drought) $("exp-severity").value = "mild";
});
$("exp-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const { event: e } = await api("/api/environment", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        type: $("exp-type").value,
        severity: $("exp-severity").value,
        duration_days: Number($("exp-days").value),
        start_tick: Number($("delay").value) > 1 ? state.snap.tick + Number($("delay").value) : null,
      }),
    });
    setStatus(`Scheduled from tick ${e.start_tick}: ${e.public_description}`);
  } catch (err) { setStatus(`Not applied: ${err.message}`); }
  refresh();
});
$("save").addEventListener("click", async () => {
  try {
    const name = $("save-name").value.trim();
    if (name && [...$("save-list").options].some(o => o.value === name) &&
        !window.confirm(`Replace save “${name}”? Its current state will be overwritten.`)) return;
    const r = await api("/api/save", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: $("save-name").value.trim() }),
    });
    setStatus(`Saved as “${r.name}”.`);
    await refreshSaves();
    $("save-list").value = r.name;
  } catch (err) { setStatus(`Not saved: ${err.message}`); }
});
$("load").addEventListener("click", async () => {
  const name = $("save-list").value;
  if (!name) { setStatus("Nothing to load yet: save first."); return; }
  try {
    await api("/api/load", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    state.lastEventId = 0; state.feed = []; state.snap = null; state.metricsTick = -1;
    $("feed").replaceChildren();
    setStatus(`Loaded “${name}”. The simulation is paused.`);
    refresh();
  } catch (err) { setStatus(`Not loaded: ${err.message}`); }
});

canvas.addEventListener("click", (event) => {
  if (!state.snap) return;
  const rect = canvas.getBoundingClientRect();
  const x = ((event.clientX - rect.left) / rect.width) * canvas.width;
  const y = ((event.clientY - rect.top) / rect.height) * canvas.height;
  // Hit-test the frame the user saw, even during a glide.
  const hits = (state.markers || []).filter(p => Math.hypot(p.x-x,p.y-y) <= p.r+2);
  const chooser = $("marker-choice");
  chooser.hidden = hits.length < 2;
  if (hits.length === 1) select(hits[0].id);
  if (!chooser.hidden) {
    chooser.replaceChildren(...hits.map(p => {
      const button = el("button", citizenName(p.id));
      button.onclick = () => { chooser.hidden = true; select(p.id); };
      return button;
    }));
  }
});

refresh();
refreshSaves();
setInterval(refresh, 200);
requestAnimationFrame(render);
