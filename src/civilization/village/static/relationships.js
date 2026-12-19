// The relationship map: everyone in a ring, grouped by village and clan, with a line for
// each pair that feels something about each other. Reads /api/metrics (network and the
// latest relationship changes) and the clan board; it never changes what villagers do.

const rel = { filter: "all", focus: null, key: "", last: null };

// How one villager feels about another: trust plus liking. Respect is left out on
// purpose: you can respect a rival.
const feeling = (r) => (r ? r.trust + r.affinity : 0);

const PAIR_WORDS = [
  [20, "close friends"], [6, "get on well"], [1, "friendly"],
  [-5, "don't get on"], [-19, "dislike each other"], [-Infinity, "bitter rivals"],
];
function pairWords(score) {
  if (score >= 1) return PAIR_WORDS.find(([at]) => score >= at)[1];
  return PAIR_WORDS.slice(3).find(([at]) => score >= at)[1];
}

const GOOD = "#2f7a4f", BAD = "#b0413e";
// The full map shows only the strongest ties (and none weaker than QUIET) so it stays
// readable with twenty villagers; a focused villager shows every tie they have.
const QUIET = 3, MOST_LINES = 30;

function relPairs(network) {
  const book = new Map(network.map((e) => [`${e.source}>${e.target}`, e]));
  const pairs = new Map();
  for (const e of network) {
    const [a, b] = [e.source, e.target].sort();
    const key = `${a}|${b}`;
    if (pairs.has(key)) continue;
    const ab = book.get(`${a}>${b}`), ba = book.get(`${b}>${a}`);
    const score = feeling(ab) + feeling(ba);
    if (score) pairs.set(key, { a, b, ab, ba, score });
  }
  return [...pairs.values()];
}

// Ring order: village, then clan (leader first), then everyone without a clan.
function relOrder(people) {
  const card = (id) => (typeof boardCard === "function" ? boardCard(id) : null);
  const clans = board.data?.clans || [];
  const clanIndex = new Map(clans.map((c, i) => [c.id, i]));
  const rank = (c) => {
    const m = card(c.id);
    return [m?.settlement || "", m?.clan ? clanIndex.get(m.clan) ?? 99 : 100, m?.role === "leader" ? 0 : 1, c.name];
  };
  return people.slice().sort((x, y) => {
    const [p, q] = [rank(x), rank(y)];
    for (let i = 0; i < p.length; i++) if (p[i] !== q[i]) return p[i] < q[i] ? -1 : 1;
    return 0;
  });
}

function svgNode(tag, attrs = {}, text) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text !== undefined) n.textContent = text;
  return n;
}

function describeOneWay(from, to, r) {
  if (!r || (!r.trust && !r.affinity)) return `${citizenName(from)} has no feelings about ${citizenName(to)}`;
  const f = feeling(r);
  const verb = f >= 6 ? "likes" : f > 0 ? "is warm toward" : f > -6 ? "is wary of" : "dislikes";
  return `${citizenName(from)} ${verb} ${citizenName(to)} (trust ${signed(r.trust)}, liking ${signed(r.affinity)})`;
}
const signed = (n) => (n > 0 ? `+${n}` : String(n));

function drawRelationships(m, snap) {
  rel.last = [m, snap];
  const people = relOrder(snap.citizens);
  const pairs = relPairs(m.network);
  const key = JSON.stringify([m.network, people.map((c) => c.id), board.data?.clans?.map((c) => [c.id, c.color]), rel.filter, rel.focus]);
  if (key === rel.key) return;
  rel.key = key;
  if (rel.focus && !people.some((c) => c.id === rel.focus)) rel.focus = null;

  // ---------- headline ----------
  const best = pairs.reduce((a, p) => (p.score > (a?.score ?? 0) ? p : a), null);
  const worst = pairs.reduce((a, p) => (p.score < (a?.score ?? 0) ? p : a), null);
  const head = $("rel-headline");
  head.replaceChildren();
  if (best) head.append(el("span", "Closest: ", "rel-k"), el("b", `${citizenName(best.a)} & ${citizenName(best.b)}`), ` (${pairWords(best.score)})`);
  if (best && worst) head.append(el("span", " · ", "rel-sep"));
  if (worst) head.append(el("span", "Worst feud: ", "rel-k"), el("b", `${citizenName(worst.a)} & ${citizenName(worst.b)}`), ` (${pairWords(worst.score)})`);
  if (!best && !worst) head.textContent = "Nobody has strong feelings yet. Let a few days pass.";

  // ---------- map ----------
  const W = 640, H = 560, cx = W / 2, cy = H / 2, R = 200;
  const svg = svgNode("svg", { viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": "Relationship map" });
  const at = new Map();
  people.forEach((c, i) => {
    const t = (i / people.length) * Math.PI * 2 - Math.PI / 2;
    at.set(c.id, { x: cx + R * Math.cos(t), y: cy + R * Math.sin(t), t });
  });
  const clanColor = (id) => {
    const m = typeof boardCard === "function" ? boardCard(id) : null;
    return (m?.clan && clanOf(m.clan)?.color) || "#9aa39a";
  };

  // Clan arcs: a soft band behind each clan's members.
  const runs = [];
  people.forEach((c, i) => {
    const color = clanColor(c.id);
    if (runs.length && runs.at(-1).color === color) runs.at(-1).end = i;
    else runs.push({ color, start: i, end: i, id: c.id });
  });
  const step = (Math.PI * 2) / Math.max(1, people.length);
  for (const run of runs) {
    if (run.color === "#9aa39a") continue;
    const t0 = run.start * step - Math.PI / 2 - step * 0.42, t1 = run.end * step - Math.PI / 2 + step * 0.42;
    const r = R + 2, large = t1 - t0 > Math.PI ? 1 : 0;
    svg.append(svgNode("path", {
      d: `M${cx + r * Math.cos(t0)} ${cy + r * Math.sin(t0)} A${r} ${r} 0 ${large} 1 ${cx + r * Math.cos(t1)} ${cy + r * Math.sin(t1)}`,
      fill: "none", stroke: run.color, "stroke-width": 22, "stroke-linecap": "round", opacity: 0.16,
    }));
  }

  const candidates = pairs.filter((p) => {
    if (rel.filter === "good" && p.score <= 0) return false;
    if (rel.filter === "bad" && p.score >= 0) return false;
    if (rel.focus) return p.a === rel.focus || p.b === rel.focus;
    return Math.abs(p.score) >= QUIET;
  }).sort((p, q) => Math.abs(q.score) - Math.abs(p.score));
  const shown = (rel.focus ? candidates : candidates.slice(0, MOST_LINES)).reverse(); // strongest drawn on top
  rel.hidden = candidates.length - shown.length;
  const linked = new Set(shown.flatMap((p) => [p.a, p.b]));

  const lines = svgNode("g", { class: "rel-lines" });
  for (const p of shown) {
    const A = at.get(p.a), B = at.get(p.b);
    if (!A || !B) continue;
    // Bend each line toward the middle so lines between neighbours stay visible.
    const mx = (A.x + B.x) / 2, my = (A.y + B.y) / 2;
    const qx = mx + (cx - mx) * 0.45, qy = my + (cy - my) * 0.45;
    const good = p.score > 0;
    const width = Math.min(7, 1.2 + Math.abs(p.score) / 5);
    const line = svgNode("path", {
      d: `M${A.x} ${A.y} Q${qx} ${qy} ${B.x} ${B.y}`, fill: "none",
      stroke: good ? GOOD : BAD, "stroke-width": width, "stroke-linecap": "round",
      "stroke-dasharray": good ? "none" : `${width * 2.2} ${width * 1.4}`,
      opacity: rel.focus ? 0.9 : 0.35 + Math.min(0.55, Math.abs(p.score) / 30),
      class: "rel-line",
    });
    line.append(svgNode("title", {}, `${citizenName(p.a)} & ${citizenName(p.b)}: ${pairWords(p.score)}.\n${describeOneWay(p.a, p.b, p.ab)}.\n${describeOneWay(p.b, p.a, p.ba)}.`));
    lines.append(line);
  }
  svg.append(lines);

  for (const c of people) {
    const { x, y, t } = at.get(c.id);
    const dim = rel.focus && c.id !== rel.focus && !linked.has(c.id);
    const g = svgNode("g", {
      class: `rel-node${c.id === rel.focus ? " is-focus" : ""}${dim ? " dim" : ""}`,
      role: "button", tabindex: 0, "aria-pressed": String(c.id === rel.focus),
      "aria-label": `${c.name}${c.id === rel.focus ? ", shown" : ""}`,
    });
    g.append(
      svgNode("circle", { cx: x, cy: y, r: c.id === rel.focus ? 11 : 8, fill: c.color, stroke: clanColor(c.id), "stroke-width": 3 }),
    );
    const cos = Math.cos(t), sin = Math.sin(t);
    const lx = x + cos * 18, ly = y + sin * 18 + 4;
    const anchor = Math.abs(cos) < 0.3 ? "middle" : cos > 0 ? "start" : "end";
    g.append(svgNode("text", { x: lx, y: ly + (Math.abs(cos) < 0.3 ? sin * 6 : 0), "text-anchor": anchor }, c.name));
    const pick = () => {
      rel.focus = rel.focus === c.id ? null : c.id;
      if (rel.focus) select(c.id);
      drawRelationships(...rel.last);
    };
    g.addEventListener("click", pick);
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    svg.append(g);
  }
  $("rel-map").replaceChildren(svg);
  drawRelSide(pairs, m.relationship_changes || []);
}

function drawRelSide(pairs, changes) {
  const side = $("rel-side");
  if (!rel.focus) {
    const good = pairs.filter((p) => p.score >= QUIET).length;
    const bad = pairs.filter((p) => p.score <= -QUIET).length;
    side.replaceChildren(
      el("h3", "The whole village"),
      el("p", `${good} friendship${good === 1 ? "" : "s"} and ${bad} feud${bad === 1 ? "" : "s"} in all.`
        + (rel.hidden ? ` The map shows the ${MOST_LINES} strongest.` : "")),
      legend(),
      el("p", "Hover a line to see how each of the two feels. Click a name to see all of their ties.", "hint"),
    );
    return;
  }
  const id = rel.focus;
  const mine = pairs.filter((p) => p.a === id || p.b === id)
    .map((p) => {
      const other = p.a === id ? p.b : p.a;
      const out = p.a === id ? p.ab : p.ba, back = p.a === id ? p.ba : p.ab;
      return { other, score: p.score, out: feeling(out), back: feeling(back) };
    });
  const row = (r) => {
    const li = el("li");
    li.append(typeof person === "function" ? person(r.other) : citizenName(r.other));
    const both = Math.sign(r.out) === Math.sign(r.back) && r.out && r.back;
    const note = both ? pairWords(r.score)
      : !r.back ? `only ${citizenName(id)} feels it`
      : !r.out ? `only ${citizenName(r.other)} feels it`
      : "mixed feelings";
    li.append(el("span", note, "rel-note"));
    return li;
  };
  const likes = mine.filter((r) => r.score > 0).sort((p, q) => q.score - p.score);
  const dislikes = mine.filter((r) => r.score < 0).sort((p, q) => p.score - q.score);
  const why = changes.filter((ch) => ch.source === id || ch.target === id).slice(-4).reverse();
  const back = el("button", "Show everyone", "quiet");
  back.type = "button";
  back.addEventListener("click", () => { rel.focus = null; drawRelationships(...rel.last); });
  const parts = [el("h3", citizenName(id)), back];
  parts.push(el("h4", "Gets on with"), likes.length ? listOf(likes.map(row), "rel-list good") : el("p", "Nobody yet.", "hint"));
  parts.push(el("h4", "Doesn't get on with"), dislikes.length ? listOf(dislikes.map(row), "rel-list bad") : el("p", "Nobody. No enemies so far.", "hint"));
  if (why.length) {
    parts.push(el("h4", "Lately"));
    parts.push(listOf(why.map((ch) => {
      const li = el("li");
      const good = ch.delta > 0;
      li.append(el("span", good ? "▲" : "▼", good ? "up" : "down"),
        ` Day ${dayOf(ch.tick)}: ${citizenName(ch.source)}'s ${ch.dimension === "affinity" ? "liking" : ch.dimension} for ${citizenName(ch.target)} ${good ? "rose" : "fell"}. “${ch.reason}”`);
      return li;
    }), "rel-why"));
  }
  side.replaceChildren(...parts);
}

function listOf(items, cls) {
  const ul = el("ul", undefined, cls);
  ul.append(...items);
  return ul;
}

function legend() {
  const box = el("div", undefined, "rel-legend");
  const swatch = (good, text) => {
    const s = svgNode("svg", { viewBox: "0 0 36 10", width: 36, height: 10, "aria-hidden": "true" });
    s.append(svgNode("path", { d: "M2 5H34", stroke: good ? GOOD : BAD, "stroke-width": 3, "stroke-linecap": "round", "stroke-dasharray": good ? "none" : "6 4" }));
    const item = el("span");
    item.append(s, text);
    return item;
  };
  box.append(swatch(true, "Friends"), swatch(false, "Feud"), el("span", "Thicker means stronger. The colored band is the clan.", "hint"));
  return box;
}

for (const button of document.querySelectorAll("[data-rel]")) {
  button.addEventListener("click", () => {
    rel.filter = button.dataset.rel;
    for (const b of document.querySelectorAll("[data-rel]")) b.setAttribute("aria-pressed", String(b === button));
    if (rel.last) drawRelationships(...rel.last);
  });
}
