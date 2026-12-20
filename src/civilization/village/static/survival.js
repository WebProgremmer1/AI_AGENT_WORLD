// The "Winter & health" tab: preparation, houses, food, rationing, hidden food and illness.
// Reads /api/survival (an observer view). The only control is the sick traveler, which
// changes conditions; it never tells a villager what to do.

const SV_STATUS_CLASS = { "Well prepared": "ok", "Some supplies missing": "warn", "Critical shortage": "bad" };
const SV_TASK = { repair: "repairing", insulate: "insulating", preserve: "preserving food",
  medicine: "preparing medicine", treat: "treating", care: "looking after" };
const SV_SOURCE = { contact: "standing near", house: "sharing a house with", traveler: "a sick traveler", merchant: "a visiting merchant" };
const SV_PLAN = { firewood: "firewood first", preserve: "food first", repairs: "repairs first" };
const svName = (id) => citizenName(id);
let svData = null;

function svBadge(status) {
  return el("span", status, `sv-badge ${SV_STATUS_CLASS[status] || ""}`);
}

function svFact(label, value, note) {
  const d = el("div", undefined, "sv-fact");
  d.append(el("span", label, "sv-fact-label"), el("strong", value));
  if (note) d.append(el("span", note, "sv-fact-note"));
  return d;
}

function svSettlement(r, many) {
  const box = el("section", undefined, "sv-settlement");
  const head = el("div", undefined, "sv-head");
  if (many) head.append(el("h3", r.settlement));
  head.append(svBadge(r.status));
  box.append(head);
  const problems = el("ul", undefined, "sv-problems");
  for (const p of r.problems) problems.append(el("li", p));
  if (!r.problems.length) problems.append(el("li", "Nothing missing that anyone could count."));
  box.append(problems);
  const f = r.firewood, h = r.houses, food = r.food, hp = r.health;
  const grid = el("div", undefined, "sv-facts");
  grid.append(
    svFact("Firewood stacked", `${f.stacked}`,
      f.days == null ? "no fire needed" : `about ${f.days} winter days · ${f.winter_wood_per_day} a day · ${f.held_by_villagers} more carried`),
    svFact("Houses", `${h.lived_in} lived in`,
      `${h.damaged} need repairs · ${h.cold} cold · room for ${h.warm_places} in warm houses (${h.people} people)`),
    svFact("Food", food.all_days == null ? "–" : `about ${food.all_days} days`,
      `${food.shared} shared · ${food.private_fresh} fresh and ${food.private_preserved} preserved held by villagers · ${food.spoiling_soon} spoils by tomorrow`),
    svFact("Health", `${hp.sick} sick`,
      `${hp.cold_exposed} cold · ${hp.weak} too weak · ${hp.healthy_workers} able to work · ${hp.medicine} medicine`),
  );
  box.append(grid);
  return box;
}

function svHouses(houses, people) {
  const t = $("sv-houses");
  const head = document.createElement("tr");
  for (const h of ["House", "Who sleeps there", "Repair", "Insulation", "Firewood", "Inside"]) head.append(el("th", h));
  const rows = [head];
  for (const h of houses) {
    if (!h.occupants.length && !h.damaged) continue;
    const tr = document.createElement("tr");
    const who = h.occupants.map((id) => svName(id) + (h.guests.includes(id) ? " (guest)" : "")).join(", ") || "Empty";
    const warmth = h.indoor == null ? "–" : `${h.warmth[0].toUpperCase()}${h.warmth.slice(1)} · ${h.indoor}°C`;
    tr.append(
      el("td", h.name),
      el("td", who),
      el("td", h.damaged ? `Damaged (${h.condition})` : `Sound (${h.condition})`, h.damaged ? "sv-bad" : ""),
      el("td", `${h.insulation} of 2`),
      el("td", `${h.woodpile} · uses ${h.winter_wood_per_day}/winter day`, h.woodpile < h.winter_wood_per_day * 2 ? "sv-warn" : ""),
      el("td", warmth, h.warmth === "cold" ? "sv-bad" : ""),
    );
    if (h.at_risk.length) tr.title = `Cold: ${h.at_risk.map(svName).join(", ")}`;
    rows.push(tr);
  }
  t.replaceChildren(...rows);
}

function svRender(d) {
  svData = d;
  $("sv-off").hidden = d.enabled;
  $("sv-body").hidden = !d.enabled;
  for (const b of document.querySelectorAll(".survival-only")) b.hidden = !d.enabled;
  if (!d.enabled) return;
  const season = d.season[0].toUpperCase() + d.season.slice(1);
  $("sv-season").textContent = `${season}, day ${d.day_in_season + 1} of ${d.season_days} · ${d.temperature}°C outside · `
    + (d.days_until_winter ? `winter in ${d.days_until_winter} day${d.days_until_winter === 1 ? "" : "s"}` : "it is winter");
  const many = d.settlements.length > 1;
  $("sv-settlements").replaceChildren(...d.settlements.map((r) => svSettlement(r, many)));
  svHouses(d.houses, d.people);
  $("sv-shelf").textContent = String(d.shelf_days);

  const rations = Object.values(d.rations).map((r) => {
    const li = el("li");
    li.append(el("strong", r.group), ` (led by ${svName(r.leader)}): ${r.text}. Store: ${r.store} food, about ${r.days} days.`);
    if (r.plan) li.append(` Winter plan: ${SV_PLAN[r.plan]}.`);
    if (r.policy !== "normal") li.classList.add("sv-warn");
    return li;
  });
  $("sv-rations").replaceChildren(...(rations.length ? rations : [el("li", "No clan stores.", "hint")]));

  const stashes = d.stashes.map((s) => el("li",
    `${svName(s.owner)} has ${s.food} food hidden at ${placeName(s.house)}. `
    + (s.known_by.length ? `Found by ${s.known_by.map(svName).join(", ")}.` : "Nobody else knows.")));
  $("sv-stashes").replaceChildren(...(stashes.length ? stashes : [el("li", "Nobody is hiding food.", "hint")]));

  const healers = d.healers.map((h) => {
    const p = d.people[h];
    const busy = d.caring[h] ? ` Will treat ${svName(d.caring[h])} next.` : "";
    return el("li", `${svName(h)} is the healer, with ${p.medicine} medicine.${busy}`);
  });
  if (d.untreated.length) healers.push(el("li", `Sick and not yet treated: ${d.untreated.map(svName).join(", ")}.`, "sv-warn"));
  $("sv-healers").replaceChildren(...(healers.length ? healers : [el("li", "There is no healer.", "hint")]));

  const ill = d.illness.map((i) => {
    const label = i.state === "incubating" ? "caught it, no symptoms yet"
      : i.state === "sick" ? `${i.severity === "serious" ? "seriously ill" : "mildly sick"}` : "recovering";
    const from = i.source === "contact" || i.source === "house" ? `${SV_SOURCE[i.source]} ${svName(i.caught_from)}` : SV_SOURCE[i.source];
    const extras = [i.treated && "treated", i.isolating && "staying home"].filter(Boolean).join(", ");
    const li = el("li");
    li.append(el("strong", i.name), ` ${label} (since day ${i.since_day}; caught from ${from})${extras ? ` · ${extras}` : ""}`);
    if (!i.known_to_villagers) li.append(el("span", "nobody knows yet", "tag secret"));
    if (i.state === "sick") li.classList.add(i.severity === "serious" ? "sv-bad" : "sv-warn");
    return li;
  });
  $("sv-illness").replaceChildren(...(ill.length ? ill : [el("li", "Nobody is ill.", "hint")]));
}

// Rows for the villager card on the right.
function survivalRows(c, row) {
  const s = c.survival;
  row("Condition", `${s.status} · health ${s.health} · cold ${s.cold}`);
  if (s.work_block) row("Can't work", s.work_block);
  if (s.task) row("Doing", `${SV_TASK[s.task.task] || s.task.task}${s.task.target && SV_TASK[s.task.task] !== "preserving food" ? ` ${citizenName(s.task.target) || placeName(s.task.target)}` : ""}`);
  row("Sleeps at", `${placeName(s.sleeps_at)}${s.guest ? " (as a guest)" : ""}`);
  row("Food", `${s.fresh} fresh · ${s.preserved} preserved`
    + (s.hidden ? ` · ${s.hidden} hidden at home (${s.hidden_known_by.length ? `found by ${s.hidden_known_by.map(citizenName).join(", ")}` : "nobody knows"})` : ""));
  if (s.healer) row("Healer", `${s.medicine} medicine`);
  if (s.illness) {
    const i = s.illness;
    row("Fever", i.state === "incubating" ? "Caught it; no symptoms yet (they don't know)"
      : `${i.state}${i.state === "sick" ? `, ${i.severity}` : ""}${i.treated ? ", treated" : ""}${i.isolating ? ", staying home" : ""}`);
  }
}

async function refreshSurvival() {
  if (!state.snap) return;
  if (!state.snap.survival) {
    if (!svData || svData.enabled) svRender({ enabled: false });
    return;
  }
  const sv = state.snap.survival;
  const status = Object.entries(sv.status).map(([n, s]) => (n === "village" ? s : `${n}: ${s}`)).join(" · ");
  $("event").title = status;
  if ($("panel-survival").hidden && svData) return;
  try { svRender(await api("/api/survival")); } catch (err) { showError(err); }
}

$("sv-traveler").addEventListener("click", async () => {
  try {
    const r = await api("/api/survival/sick-traveler", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    $("sv-status").textContent = `A traveler passed through. Someone caught the fever, but nobody knows yet (it was ${citizenName(r.caught)}).`;
    refreshSurvival();
  } catch (err) {
    $("sv-status").textContent = err.message;
  }
});

setInterval(refreshSurvival, 1000);
