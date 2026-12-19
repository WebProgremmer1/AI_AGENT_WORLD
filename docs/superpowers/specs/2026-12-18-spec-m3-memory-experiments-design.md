# Spec Milestone 3: memory, relationships and experiments (design)

Approved in conversation on 2026-12-18. Source of truth: `~/Desktop/CIVILIZATION_SPEC.md`
§8–§10, §12–§16 (Milestone 3).

## Intent

Make the spec's drought experiment work end to end: the player pauses, applies a shock,
resumes, and can see (a) the exact mechanical effect in the 2D village, (b) how citizens'
context and behaviour changed, and (c) the recorded consequences: trades, hunger,
relationships and memories, each traceable to the events that caused them.

Exit criterion (spec §15): the player can trigger a shock, inspect changed behaviour and
context, and see actual consequences in the 2D world.

## Goals

1. Environmental events: drought, abundant harvest, wood shortage, triggered from an
   experiment panel, with an active-event indicator.
2. Directional trust, affinity and respect, changed only by resolved events, each change
   logged with its reason and source event, never applied twice.
3. Private memory per citizen: a recent window, long-term episodic memories and semantic
   beliefs, with source event IDs, bounded retrieval and daily reflection.
4. Economic and social metrics computed from the ledger.
5. Save and load of the complete state, verified by tests.

## Non-goals

- Winter, storms, discoveries, new citizens (spec "Next"/"Later" events).
- Gossip and secondhand relationship sources, contracts, broken commitments.
- Branching or comparing runs. Embeddings or vector search.
- A live LLM run (no credentials on this machine). The LLM side is tested with a fake model.

## Anti-goals

- Events that dictate behaviour: an event changes conditions only (spec §10).
- Personality deciding friendships or rivalries.
- Punishing a lawful refusal as betrayal.
- Unbounded prompts: retrieval stays capped however long the history is.
- Beliefs or reported statements presented as verified facts.

## Approaches considered

For the mock (free) citizens, which today trade at fixed ratios:

- **A. Keep the mock simple.** A drought only shows lower output and hunger. Honest, but no
  adaptation can be seen until an LLM run is possible.
- **B. Light, scripted reactions (chosen).** Mock citizens raise their price when they are
  short of what is asked, and stop proposing for a day to someone who let their last two
  offers expire. Reactions depend only on a citizen's own stock and history, never on
  personality or on the event type, and are labelled as scripted in their summaries.

Chosen: B, so the experiment is observable in the free mode.

For save files: SQLite (as the old engine does) vs one JSON file per save. Chosen: JSON in
`saves/`, one file per save, because it is easy to inspect and the state is small.

## Design

### Environmental events (`village/world_events.py`)

- Model `EnvironmentEvent {id, type, start_tick, end_tick, parameters, public_description,
  status: scheduled|active|ended}`. Named to avoid clashing with the log's `Event`.
- Presets:
  - drought: `food_yield_multiplier` 0.5 (mild, default) or 0.3 (severe).
  - abundant harvest: `food_yield_multiplier` 1.5.
  - wood shortage: at start the forest loses half its current stock, and its capacity is
    halved for the duration (regrowth continues up to the lower cap); capacity is restored
    when it ends.
  - Duration in days, 1 to 10, default 2. Start: the next tick (the API also accepts a later
    start tick).
- Tick order gains a first phase (spec §13): start or end scheduled events, log
  `environment_started` / `environment_ended` with the public description.
- Output at work completion: `floor((base + tool bonus) × event multiplier × hunger
  multiplier)`, where hunger multiplier is 0.5 when hungry. Zero output is allowed. The
  baseline rules are never overwritten; effective values are derived from active events.
  The toolmaker still makes exactly 1 tool.
- Several events may be active at once; multipliers of the same kind multiply. Validation
  rejects unknown types, parameters outside presets, and durations out of range.
- Citizens learn of start and end through the observation (`active_events` with public
  descriptions) and a memory; the orchestrator adds a trigger "conditions changed".
- Snapshot: `active_events` replaces the `active_event: None` placeholder.

### Relationships (`village/relationships.py`)

- Directed edges `source -> target` with `trust`, `affinity`, `respect`, each clamped to
  −100..100, starting at 0. Each edge keeps a history of changes
  `{event_id, tick, dimension, delta, reason}`.
- Rules (configurable in `Rules`):
  - gift: recipient → giver affinity +10.
  - completed trade: trust +3 both ways.
  - respect +2 toward a trade partner for goods they made themselves (their occupation's
    product). Builder's note: this rule is our call, not the spec's.
  - rejected, countered, expired or cancelled offers: no change.
- Only participants are updated. A processed set of `(event_id, source, target, dimension)`
  prevents double application; replaying an event is a no-op.
- Derived display labels from the scores (e.g. friend, trusted partner, distrustful,
  rival, acquaintance), for the inspector only.
- Observations include the citizen's own edges toward the people they know.

### Memory (`village/memory.py`, separate from the old engine's `civilization/memory.py`)

- Record per spec §9: `memory_id, agent_id, kind (working|episodic|semantic), content,
  source_event_ids, source_memory_ids, created_tick, participants, tags, salience,
  provenance (personally_observed|reported_statement|inference), confidence`.
- Created as events are logged: each citizen who experienced an event (actor, target, or
  everyone for public events like environment changes and new days with notable
  conditions) gets a memory in their own words. Received messages become
  `reported_statement` memories quoting the speaker, never facts.
- Stores per citizen: a working window of the last 8; long-term episodic memories with
  salience ≥ 0.5, capped at 200 (lowest salience and oldest dropped first); beliefs capped
  at 20 (newest replace oldest).
- Salience by event type (e.g. gift received 0.85, completed trade 0.7, went hungry 0.8,
  environment change 0.9, failed action 0.5, routine work 0.2).
- Retrieval before each decision: score = salience + participant overlap + tag overlap +
  recency, with query tags drawn from the situation (people with offers or messages,
  items I'm short of, active event types). Capped at 5 episodic and 3 beliefs, plus the
  working window.
- Reflection at the day boundary:
  - mock: deterministic beliefs from the citizen's own memories, e.g. realised barter
    ratios this day, who completed trades with them, what conditions cut their output;
    each cites the memory IDs used, provenance `inference`.
  - LLM: one reflection call per citizen per day through the shared budget, with a
    `record_beliefs` tool `[{content, source_memory_ids}]`. Beliefs citing memory IDs the
    citizen doesn't own are dropped. Runs in the background like decisions.
- The prompt gains "What you remember" and "What you believe (your own conclusions, may be
  wrong)" sections and the relationship scores.

### Mock reactions (approach B)

- Answering an affordable offer: if giving the requested item would leave my stock of it
  below a reserve (food: 6 for the farmer), counter by asking for less of it (half, at least
  1) for the same goods. Accept counter-offers that are affordable and give me what I wanted.
- Proposing: skip a partner for the rest of the day when they let my last two offers expire.
- Summaries say "(scripted)" for these choices.

### Metrics (`village/metrics.py`, endpoint `/api/metrics`)

From the offers and the event log: offers by status; completed exchange quantities and
realised ratios by resource pair; gifts by giver and receiver; hungry days per citizen;
stock per citizen and village totals per resource; relationship changes with source events.

### Save and load (`village/saves.py`)

- One JSON file per save in `saves/` (git-ignored), with a format version: the village
  (citizens, inventories, needs, activities, offers, messages, ids, woodlot), environment
  events, the full event log, memories, relationships and processed set, policy state
  (routine policy memory; orchestrator counters and last observation; budget usage).
- The engine keeps the full event log (the 5,000 cap is removed; the feed endpoint stays
  bounded). Retrieval never scans the whole log.
- In-flight LLM decisions are not saved; those citizens resume idle.
- Load builds a fresh engine for the current policy mode and restores the state into it.
  Restoring a save made in another mode skips the policy state.
- API: `POST /api/save {name}`, `GET /api/saves`, `POST /api/load {name}`; names are
  validated (letters, digits, dash, underscore). CLI: `civilization village --load NAME`.
- The village has no random generator today, so no random state is stored.

### Page

- Experiment panel: event type, severity, duration, Apply; Save (name) and Load (list).
- Active-event banner with days left; the farm tiles tint dry during a drought and lush
  during a harvest; forest stock already shows.
- Inspector tabs: Relationships (both directions, label, change history linked to feed
  events), Memory (working, long-term, beliefs, each citing sources).
- Metrics panel with the figures above.

## Build order

Each step is a tested commit: environment events → relationships → memory and reflection
→ mock reactions → metrics → save and load → page → progress docs and browser check.

## Left to the builder

Exact salience values, label thresholds, tag vocabulary, panel layout and styling, and the
wording of memories and beliefs.
