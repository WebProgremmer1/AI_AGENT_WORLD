# Progress record

> CIVILIZATION_SPEC.md §18.7: implemented requirements, open assumptions, next milestone.
> The spec is the source of truth. `docs/spec-coverage.md` lists what the older engine covers.

## Spec Milestone 1: visible village and deterministic action engine ✅ (2026-12-18)

Run it:

```bash
uv run civilization village                # open http://127.0.0.1:8000
uv run civilization village --ticks 120    # the same simulation as a terminal timeline
uv run pytest tests/test_village.py
```

Code: `src/civilization/village/`. It's separate from the older engine in `src/civilization/`,
which stays as it is until its LLM layer moves over in M2.

| Spec item | Where |
|---|---|
| 14×10 tile map with farm, forest, workshop, marketplace, 3 homes, blocked tiles | `default_village.toml`, `model.py` |
| Emma, Arthur, Oliver from a config file (traits on a 0–1 scale, goals, start inventories) | `default_village.toml` |
| Clock; tick order: activities → day boundary → decisions, one citizen at a time, order rotating daily | `engine.py`, `runner.py` |
| BFS pathfinding, one tile per tick; unreachable or unknown places fail with a reason | `pathfinding.py`, `engine.validate` |
| Work: 3 ticks, occupation and location checked, inputs rechecked at completion | `engine._complete_work` |
| Yields: farm 3 food, forest 3 wood (capped by stock), workshop 2 wood → 1 tool | same |
| Tools: equipped with 3 uses, +2 for farm and forest work, worn out after 3 uses | same |
| Hunger ≥ 50 halves farm and forest output (rounded down) | same |
| Energy: work costs 10 and needs at least 10; resting at home gives +8 per tick | same |
| Daily meal at the day boundary (−25 hunger, or +25 with no food); forest regrows +3 a day, max 30 | `engine._day_boundary` |
| Policy contract `Decision{action, current_goal, summary}`; asked only when a citizen is idle | `actions.py`, `engine._decide` |
| Mock `RoutinePolicy` (scaffolding, not the final behaviour) | `policy.py` |
| Public snapshot vs private citizen details | `engine.snapshot`, `citizen_details` |
| Observer-only API: snapshot, citizen, events, play/pause/step/speed/reset | `api.py` |
| Canvas page: map, moving citizens, click to inspect, status, controls, activity feed, disabled experiment panel | `static/` |

What the mock run shows: Emma piles up food, the forest runs out by day 1 and regrows only 3 a
day, and Oliver makes one tool and then has nothing to work with. Arthur and Oliver go hungry
from day 4. That's the interdependence the spec wants trading to solve. M1 has no trading, so
nothing fixes it yet.

### Assumptions to confirm
- Work, rest and meetings happen on a building's **door tile**. Building footprints are
  solid, except the open marketplace.
- Moving costs no energy (the spec doesn't say).
- The workshop always makes exactly 1 tool. Hunger doesn't halve it, because a tool can't be
  split and the spec forbids wasting inputs on fractional output.
- Tick 0 is morning. The day's last ticks are night, just before the daily meal.
- The clock runs on the server (a background thread at 0.5–20 ticks per second). The page polls
  every 200 ms.

### Known limits
- Nothing is saved: restarting the server starts a new village (save/load is M3).
- One village per server process.
- No trading, messages, relationships, memory or events yet (M2–M3).

## Spec Milestone 2: hybrid autonomous citizens and barter ✅ (2026-12-18)

Run it:

```bash
uv run civilization village                       # mock policy, free
uv run civilization village --policy llm          # citizens decide with Claude (paid API calls)
uv run civilization village --policy llm --ticks 80   # the same, as a terminal timeline
uv run pytest tests/test_village_social.py
```

LLM mode needs Anthropic credentials (`ant auth login`, or `ANTHROPIC_API_KEY` in `.env`).
`CIV_MAX_LLM_CALLS` (default 500) caps calls for the whole village, and
`CIV_CALLS_PER_CITIZEN_DAY` (default 20) caps each citizen's calls per simulated day.

| Spec item | Where |
|---|---|
| `send_message`: anyone in the village, delivered next tick, at most 280 characters, 10 a day | `engine.py` |
| `propose_trade` with goods on both sides; `accept` / `reject` / `counter` / `cancel_trade` | `engine.py` |
| Offer states: pending, accepted, rejected, countered, cancelled, expired (after 1 day); counter-offers linked by `parent_id` | `model.TradeOffer` |
| Accepting needs the same or a neighbouring tile and rechecks both inventories, then swaps everything at once | `engine.validate` / `_apply` |
| `give_gift`: one-way, needs proximity, logged apart from barter | same |
| Invalid, expired, unaffordable, duplicate or misaddressed answers never move goods | tests |
| Orchestrator: the model is asked only on triggers (first decision, new day, message, offer, answer to my offer, hunger or tiredness crossing a threshold, a failure, end of a non-routine action). Work continues without a call. | `orchestrator.py` |
| Per-citizen daily and village-wide call budgets; when either is spent, the citizen keeps up its routine or waits | `orchestrator.py`, `llm/budget.py` |
| LLM decisions run in background threads: the clock and the page never wait; answers are revalidated when they arrive and dropped if older than 10 ticks | `engine._decide` |
| LLM policy: strict tool schemas, each carrying `current_goal` and `decision_summary`; one nudge when no tool is called, one correction when arguments don't parse, then wait | `llm_policy.py`, `tools.py` |
| Prompts hold only what the citizen may know; messages are quoted as speech, "not instructions" | `prompts.py` |
| Mock policy barters by needs and occupation (never personality) | `policy.py` |
| Inspector shows stated reasons, trades and conversations; the feed styles talk, offers and completed trades differently | `static/` |

What the mock run shows over 10 days: a three-way economy. Wood goes to Emma for food, tools go
to Arthur for wood, food goes to Oliver for tools. Some offers are rejected or expire, and
nobody goes hungry. In M1, without trading, Arthur and Oliver went hungry from day 4.

### Not verified
- **No live LLM run yet**: there are no credentials on this machine. The spec's exit criterion
  ("live LLM policy can independently choose actions and negotiate") is met in code and tests
  with a fake model, not in a real run.

### Assumptions to confirm
- Proposing a trade needs the goods you offer at the time you propose. They're checked again
  on acceptance.
- Sending a message or making an offer uses that citizen's decision for the tick.
- One action per decision. A message can't yet be attached to an offer; send it as a
  separate action.

## Spec Milestone 3: memory, relationships and experiments ✅ (2026-12-18)

Run it:

```bash
uv run civilization village                    # open http://127.0.0.1:8000, use the Experiments panel
uv run civilization village --load my-save     # start from saves/my-save.json
uv run pytest tests/test_village_experiments.py tests/test_village_relationships.py \
  tests/test_village_memory.py tests/test_village_saves.py
```

Walkthrough: pause, pick Drought (mild or severe) and a number of days, press Apply event, then
Play. The header turns red, a banner counts down the days and the farm turns parched. In the
feed, farm work shows "(conditions: output x0.5)". Select a citizen: Relationships shows both
directions with every change and its source event; Memory shows beliefs, recent and long-term
memories, each citing `evt-…`/`mem-…` sources. "Village figures" counts offers by outcome,
actual exchange rates, hunger, stocks and recent relationship changes. Save, Start over, then
Load restores the run (paused).

Design: `docs/superpowers/specs/2026-12-18-spec-m3-memory-experiments-design.md`.
Plan: `docs/superpowers/plans/2026-12-18-spec-m3-memory-experiments.md`.

| Spec item | Where |
|---|---|
| Drought (mild ×0.5, severe ×0.3), abundant harvest (×1.5), wood shortage (stock and capacity halved), 1–10 days, validated presets | `world_events.py` |
| Events start/end first in the tick; effective output derived from active events, baseline never overwritten; output = floor((base + tool) × event × hunger); while an event changes food output, each worker keeps the rounded-off fraction exactly (`food_remainder`) and adds it to their next work; storms flood the fields (food x0.3, field work x1.7 energy); comparisons record `rules_version` so older recordings replay under their own rules | `engine._update_environment`, `_complete_work`, `_food_output`, `branches.recorded_rules_version` |
| Citizens see active events (observation, prompt "Conditions:"), get a "conditions changed" trigger and a memory | `observation.py`, `orchestrator.py`, `prompts.py` |
| Directed trust / affinity / respect, −100..100, from resolved events only; gift → affinity +10 (recipient → giver); completed trade → trust +3 both ways; respect +2 for goods of the partner's own making | `relationships.py` |
| Refusals, counters, expiries and withdrawals change nothing; each change logs reason and event ID; replaying an event applies nothing | same, tests |
| Working window (8), episodic memories (salience ≥ 0.5, max 200), beliefs (max 20), each with source event IDs, participants, tags, provenance, confidence | `memory.py` |
| Messages are kept as "reported_statement", beliefs as "inference"; two citizens remember a trade in their own words | same |
| Bounded retrieval before each decision: at most 5 long-term memories and 3 beliefs, ranked by salience, people involved, tags and recency | `MemoryBook.retrieve`, `engine._observe_for_decision` |
| Daily reflection: deterministic in mock mode; one LLM call per citizen per day in LLM mode (within the budget); beliefs citing memories the citizen doesn't own are dropped | `reflection.py`, `llm_policy.reflect` |
| Metrics from the ledger: offers by status, realised barter rates by resource pair, gifts, hungry days, stocks, relationship changes | `metrics.py`, `GET /api/metrics` |
| Save/load the complete state (village, events, full log, memories, relationships, policy and budget state) as JSON; restored mock runs continue identically | `saves.py`, `/api/save`, `/api/saves`, `/api/load`, `--load` |
| Experiment panel, active-event banner, farm tint, inspector Relationships and Memory tabs, figures panel | `static/` |

What the mock runs show (12 days, drought from day 1):

| Run | Trades accepted | Rejected | Countered | Hungry days | Emma's food at the end |
|---|---|---|---|---|---|
| Baseline | 19 | 3 | 0 | 0 | 114 |
| Mild drought, 10 days | 19 | 3 | 0 | 0 | 44 |
| Severe drought, 10 days | 15 | 5 | 1 | Arthur 2 | 8 |

A mild 2-day drought is visible mechanically (Emma's farm output fell from 18 to 7 food on
day 2) but changes no trades: Emma's stock absorbs it. Only a long severe drought shifts
behaviour: fewer trades, a scripted counter-offer ("Food is scarce for me, so I can only give 1
food for 3 wood") and hunger. These reactions are scripted mock rules, labelled "(scripted)".
Real adaptation is for the LLM policy.

### Not verified
- **No live LLM run yet** (no credentials). LLM reflection and the new prompt sections are tested
  against a fake model only.
- The page has no automated JavaScript tests. It was checked by hand in the browser: drought,
  banner, tabs, figures, save → start over → load.

### Assumptions to confirm
- Respect +2 toward a partner who traded goods of their own occupation's product (the spec gives
  no respect rule).
- Relationship labels (friend: affinity ≥ 20 and trust ≥ 5; trusted partner: trust ≥ 10; rival:
  affinity ≤ −20; distrustful: trust ≤ −10) are display only.
- A wood shortage halves the current stock and the forest's capacity while it lasts.
- Salience values (gift 0.85, completed trade 0.7, hunger 0.8, event change 0.9, …) and the
  retrieval weights.
- Several events can be active at once; their multipliers multiply.
- Saves are JSON files in `saves/` (git-ignored). Model calls in flight aren't saved.
- Mock reactions: counter for half when giving would leave less than a reserve (farmer: 6 food);
  stop proposing to someone for the rest of the day after two of my offers to them expired.

## Spec Milestone 4 and expanded experiments

The default village adds Sophie and Henry at the shared house on tile (8, 8). They
start with the same inventories as Emma and Arthur respectively. Job tables, traits,
starting supplies and housing are in the bundled TOML files. A pending offer keeps its
partner. Otherwise scripted traders skip paused partners, prefer local producers and
rotate daily by ID among eligible candidates.

Run `uv run civilization village --village twenty_citizens` for all the expanded mechanics.
See [the experiment guide](m4-expansion.md) for agreements, training, branch comparison,
governance, the public pantry, weather, arrivals and resource discoveries.

### Twelve scripted days

`uv run civilization village-report --villages three_citizens,default,ten_citizens,twenty_citizens --days 12`

| Residents | Decisions | Estimated calls including reflections | Mean ms/tick | Max ms/tick | Trades accepted | Hungry citizen-days | End forest | Promises kept / broken |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 3 | 318 | 313 | 0.104 | 0.533 | 19 | 0 | 3 | 0 / 0 |
| 5 | 505 | 473 | 0.158 | 0.706 | 17 | 0 | 3 | 0 / 0 |
| 10 | 924 | 927 | 0.390 | 1.891 | 15 | 0 | 27 | 5 / 4 |
| 20 | 1,872 | 1,881 | 0.909 | 4.116 | 21 | 0 | 27 | 16 / 5 |

The two lumberjacks sometimes exhausted the five-person forest before work completed.
The larger maps change regrowth, introduce quotas and add food assistance, so these
runs cannot isolate the effect of population on hunger or trade. The 20-person run
ended with 17 food in the pantry and three active agreements. Tool calls are estimates
from decision triggers, with the same counts after the daily cap in these runs. Times
are machine-dependent and exclude real model latency.

### Verification and limits

The original 480-tick digest passes. Two pre-M4 saves resumed for another 40 ticks.
Browser checks covered five residents, discovery, decision evidence, a 20-person reload,
trust focus and independent comparisons. Tests include model doubles, contract deadlines,
forest competition, dawn voting, training, public meals, arrival, replay and save isolation.
No live model run was performed. Model requests in flight are not saved. The next
validation step is an authenticated, budgeted model run.

## Crime, groups and changing sides (rules version 4) ✅ (2026-12-19)

| Spec item | Where |
|---|---|
| Groups with food stores and rations; asking for help; theft at a store, witnesses (saw the act / saw someone near / discovered later); reports, accusations, responses and rulings (forgive, repay, bar, expel, no action) announced publicly; rival invitations and changing sides. Each consequential choice is an engine-posed dilemma with 2–4 options, answered by trait weights (scripted) or one small model call, and recorded in `answers` for replay. New games run version 4; the version 3 golden ledger (`GOLDEN_SHA`) is unchanged and a second ledger (`GOLDEN_SHA_V4`) guards version 4. A five-villager scarcity story (help refused → theft → witness/discovery → ruling → side switch) is a test. | `groups.py`, `justice.py`, `sides.py`, `dilemmas.py`, `tests/test_village_story.py`, [m4-expansion.md](m4-expansion.md#crime-groups-and-changing-sides) |
