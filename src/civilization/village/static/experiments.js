// Quick picks fill in the event form with a sensible setup; "Apply event" still sends it.
const PRESETS = {
  drought: {type: "drought", severity: "severe", days: 7},
  storm: {type: "storm", days: 2},
  winter: {type: "winter", days: 4},
  harvest: {type: "harvest", days: 3},
  wealthy_trader: {type: "wealthy_trader"},
};
// "Hard times" is the scarcity story: two severe droughts and a winter at once. Hunger
// makes villagers ask for help, get refused, steal from clan stores and switch clans.
async function hardTimes(button) {
  button.disabled = true;
  try {
    for (const [type, severity] of [["drought", "severe"], ["drought", "severe"], ["winter", "mild"]]) {
      await api("/api/environment", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({type, severity, duration_days: 10, start_tick: null}),
      });
    }
    setStatus("Hard times have begun: two severe droughts and a winter for ten days. Watch the Clans tab.");
    refresh();
  } catch (err) { setStatus(`Not applied: ${err.message}`); }
  finally { button.disabled = false; }
}

for (const button of document.querySelectorAll("[data-preset]")) {
  if (button.dataset.preset === "hard_times") { button.onclick = () => hardTimes(button); continue; }
  button.onclick = () => {
    const p = PRESETS[button.dataset.preset];
    $("exp-type").value = p.type;
    $("exp-type").dispatchEvent(new Event("change"));
    if (p.severity) $("exp-severity").value = p.severity;
    if (p.days) $("exp-days").value = p.days;
    $("delay").value = "0";
    setStatus(`${button.textContent} is set up below. Press “Apply event” to start it.`);
    $("exp-form").querySelector("button[type=submit]").focus();
  };
}

// Both branches run on the server. The live clock and the original save stay untouched.
$("fork").addEventListener("submit", async event => {
  event.preventDefault();
  const source = $("save-list").value, box = $("comparison");
  if (!source) { box.textContent = "Save the village first, then choose that save above."; return; }
  $("compare").disabled = true;
  box.textContent = "Running both versions… this can take a few seconds.";
  const request = {
    // "Starts" is in days; a comparison counts ticks from the save's own clock.
    delay: 1 + Number($("delay").value) * Number($("save-list").selectedOptions[0].dataset.ticks || 40),
    source, prefix: $("prefix").value.trim(), days: Number($("run-days").value),
    event: {type: $("exp-type").value, severity: $("exp-severity").value,
            duration_days: Number($("exp-days").value)},
  };
  try {
    const result = await api("/api/compare", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(request),
    });
    const [a,b] = result.runs;
    const labels = {stone:"Stone",pantry:"Pantry stock",pantry_meals:"Pantry meals served",food:"Food", wood:"Wood", tools:"Tools", forest:"Forest stock",
      trades:"Trades", hungry_days:"Missed meals", kept:"Promises kept",
      broken:"Promises broken", job_changes:"Job changes", trust:"Total trust"};
    const rows = Object.entries(labels).map(([k, label]) => {
      const d = b.figures[k] - a.figures[k];
      return [label, a.figures[k], b.figures[k], d > 0 ? "+" + d : d];
    });
    const span = result.exposure;
    const details = span ? ` and lasts ${request.event.duration_days} days.` : " and stays for good.";
    const tpd = Number($("save-list").selectedOptions[0]?.dataset.ticks || 40);
    const day = t => Math.floor(t / tpd);
    const description = `From “${source}”, day ${day(result.start)} to day ${day(result.end)}. The ${request.event.type.replaceAll("_", " ")} starts on day ${day(result.start + request.delay)}`;
    box.replaceChildren(el("p", description+details), table(["", "Without the event", "With the event", "Difference"], rows));
    if (span?.truncated) {
      const warning = el("p", "The comparison ended before the event finished. ", "error");
      if (span.required_days <= Number($("run-days").max)) {
        const extend = el("button", `Prepare ${span.required_days}-day run`);
        extend.onclick = () => {
          $("run-days").value = span.required_days;
          $("prefix").value = request.prefix.slice(0,27)+"-full";
          $("delay").value = String(Math.round((request.delay - 1) / Number($("save-list").selectedOptions[0]?.dataset.ticks || 40)));
          $("exp-type").value = request.event.type;
          $("exp-type").dispatchEvent(new Event("change"));
          $("exp-severity").value = request.event.severity;
          $("exp-days").value = request.event.duration_days;
          $("save-list").value = source;
          $("compare").focus();
        };
        warning.append(extend);
      } else warning.append("Use a shorter delay or duration to fit within 12 days.");
      box.prepend(warning);
    }
    await refreshSaves();
    $("save-list").value = source;
  } catch (err) { box.textContent = err.message; }
  finally { $("compare").disabled = false; }
});

function renderSocial(m, snap) {
  drawRelationships(m, snap);
  const goods = bundle => Object.entries(bundle).filter(([,n]) => n)
    .map(([item,n]) => `${n} ${item==="tools" && n===1?"tool":item}`).join(", ") || "—";
  // The server sends open agreements plus the newest finished ones; rebuild only on change.
  const key = JSON.stringify([m.agreements, m.agreements_total]);
  if ($("agreements").dataset.key === key) return;
  $("agreements").dataset.key = key;
  const agreements = m.agreements.slice().reverse();
  if (!agreements.length) {
    $("agreements").textContent = "No promises proposed yet.";
    return;
  }
  const tpd = snap.ticks_per_day;
  const t = table(["Who promised whom", "Promised", "Paid up front", "Due", "Outcome"],
    agreements.map(k => [`${citizenName(k.proposer)} → ${citizenName(k.recipient)}`,
      goods(k.delivery), goods(k.advance), `day ${Math.floor(k.due_tick / tpd)}`, k.status]));
  agreements.forEach((k,i) => t.rows[i+1].className = k.status);
  const total = m.agreements_total ?? agreements.length;
  if (total <= agreements.length) {
    $("agreements").replaceChildren(t);
    return;
  }
  const counts = Object.entries(m.agreements_by_status || {}).filter(([, n]) => n)
    .map(([status, n]) => `${n} ${status}`).join(" · ");
  const note = el("p", `Showing ${agreements.length} of ${total}: all open deals and the latest finished ones. All time: ${counts}.`, "hint");
  $("agreements").replaceChildren(note, t);
}
