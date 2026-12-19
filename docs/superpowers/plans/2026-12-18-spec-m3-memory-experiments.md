# Spec Milestone 3: memory, relationships and experiments — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The player can trigger a drought, harvest or wood shortage, then inspect changed
behaviour, memories, relationships and metrics, and save and load the whole village.

**Architecture:** Three new state holders sit beside `Village` in the engine:
environment events (on `Village`, public), `RelationshipBook` and `MemoryBook` (private).
Every logged `Event` passes through one engine hook, `_on_event`, which feeds relationships and
memory exactly once. Observations carry the citizen's own retrieved memories, beliefs and
edges. Saves are JSON dumps of all of it plus policy state.

**Tech Stack:** Python 3.12, Pydantic v2, FastAPI, vanilla JS canvas page, pytest, ruff, uv.

**Spec:** `docs/superpowers/specs/2026-12-18-spec-m3-memory-experiments-design.md`
(and `~/Desktop/CIVILIZATION_SPEC.md` §8–§10, §12–§16).

## Global Constraints

- The engine is the only code that changes world state; API endpoints are observer
  functions plus "trigger event", "save" and "load" (spec §14).
- Output formula: `floor((base + tool bonus) × event multiplier × hunger multiplier)`, hunger
  multiplier 0.5 when hunger ≥ `hungry_at`; zero allowed; toolmaker makes exactly 1 tool.
- Drought presets: mild `food_yield_multiplier` 0.5 (default), severe 0.3. Harvest 1.5.
  Wood shortage: stock halved at start, capacity halved while active. Duration 1–10 days,
  default 2.
- Relationship rules: gift → recipient→giver affinity +10; completed trade → trust +3 both
  ways; respect +2 toward a partner for goods of their own occupation's product. Scores
  clamped to −100..100. Refusals, counters, expiries and cancellations change nothing.
- Memory caps: working window 8; episodic ≥ 0.5 salience, max 200 per citizen; beliefs max
  20; retrieval returns at most 5 episodic and 3 beliefs.
- Messages are `reported_statement` memories; beliefs are `inference`; neither is a fact.
- No test calls a real model. `uv run pytest -q` and `uv run ruff check .` stay clean.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Triggering a second drought while one is active: both apply (0.5 × 0.5 = 0.25), and each
   ends on its own day. → test in Task 1.
2. Loading a save, then stepping: no duplicated relationship changes or memories for events
   that happened before the save. → test in Task 6.
3. Save names with path tricks (`../x`, empty, spaces) are refused with 422. → test in Task 6.
4. A wood shortage ending while stock is above the restored capacity: never negative,
   capacity back to baseline, stock untouched. → test in Task 1.
5. An LLM reflection that cites another citizen's memory IDs or invented IDs: those beliefs
   are dropped, the rest kept. → test in Task 3.

---

### Task 1: Environmental events

**Files:**
- Create: `src/civilization/village/world_events.py`
- Modify: `src/civilization/village/model.py` (Village gains `environment: list[EnvironmentEvent]`
  and `next_env_id: int = 1`; current capacity comes from `wood_capacity`, never stored)
- Modify: `src/civilization/village/engine.py`, `observation.py`, `orchestrator.py`, `prompts.py`
- Test: `tests/test_village_experiments.py`

**Interfaces:**
- Produces:
  - `EventType = Literal["drought", "harvest", "wood_shortage"]`
  - `class EventRequest(BaseModel): type: EventType; severity: Literal["mild","severe"] = "mild"; duration_days: int = Field(2, ge=1, le=10); start_tick: int | None = None`
  - `class EnvironmentEvent(BaseModel): id: str; type: EventType; start_tick: int; end_tick: int; parameters: dict[str, float]; public_description: str; status: Literal["scheduled","active","ended"] = "scheduled"`
  - `make_event(req: EventRequest, now: int, ticks_per_day: int, next_id: int) -> EnvironmentEvent` (raises `ValueError` for harvest/wood_shortage with severity "severe", or start in the past)
  - `food_multiplier(events: list[EnvironmentEvent]) -> float` (product over active)
  - `wood_capacity(events: list[EnvironmentEvent], base: int) -> int` (base // 2 per active shortage)
  - `VillageEngine.schedule_event(req: EventRequest) -> EnvironmentEvent`
  - `Observation.active_events: list[EnvironmentEvent]`; snapshot key `active_events` (list of dumps); `active_event` removed.
  - Log types `environment_scheduled`, `environment_started`, `environment_ended` with `data={"env_id": ...}`, actor None.

- [ ] **Step 1: Write the failing tests**

```python
def test_drought_halves_farm_output_then_restores():
    e = engine_with(emma=Scripted(*[Work()] * 10))
    place(e, "emma", "farm")
    e.schedule_event(EventRequest(type="drought", duration_days=1))
    e.run(4)                       # start applies at tick 1, work completes after 3 ticks
    assert last_work(e, "emma").data["food"] == 1      # floor(3 * 0.5)
    e.run(e.village.rules.ticks_per_day)
    assert events_of(e, "environment_ended")
    # next completed work after the end yields 3
    assert last_work(e, "emma").data["food"] == 3

def test_severe_drought_can_yield_zero():  # floor(3*0.3)=0, logged as +0 food, success True
def test_two_droughts_stack_and_end_separately():  # 0.25 multiplier; first ends day N, second day N+1
def test_harvest_raises_output():  # floor(3*1.5)=4; with tool floor(5*1.5)=7
def test_wood_shortage_halves_stock_and_caps_regrowth():
    # stock 30 -> 15 at start; after a day boundary stock <= 15; after end capacity == 30, stock unchanged at end
def test_invalid_event_requests_are_refused():  # severe harvest, start_tick < now, duration 0 / 11 -> ValueError / ValidationError
def test_citizens_observe_active_events_and_get_a_trigger():
    # Scripted sees obs.active_events non-empty after start; triggers(prev, last, obs) contains "conditions changed"
```

- [ ] **Step 2: Run `uv run pytest tests/test_village_experiments.py -q`** — Expected: FAIL (import error).
- [ ] **Step 3: Implement `world_events.py`, then the engine phase.** `step()` calls
  `self._update_environment()` right after `v.tick += 1`, before activities. Starting a wood
  shortage sets `woodlot_stock //= 2`; regrowth caps at `wood_capacity(...)`. `_complete_work`
  multiplies farm output by `food_multiplier`. Public description examples: "A drought has
  reduced farm yields by 50% for 2 days." Orchestrator trigger text:
  `"conditions changed: <descriptions>"` when the set of active event ids differs from `prev`.
  `turn_prompt` gains a "Conditions:" line listing active descriptions.
- [ ] **Step 4: Run the full suite** `uv run pytest -q` — Expected: all pass (update the M1
  snapshot test for `active_events`).
- [ ] **Step 5: Commit** `git commit -m "M3: environmental events (drought, harvest, wood shortage)"`

### Task 2: Directional relationships

**Files:**
- Create: `src/civilization/village/relationships.py`
- Modify: `engine.py` (hook), `model.py` (Rules), `observation.py`, `prompts.py`
- Test: `tests/test_village_relationships.py`

**Interfaces:**
- Consumes: `Event` (log), `Village.offers`, `WORKPLACE`/occupation product map.
- Produces:
  - `Rules` gains `gift_affinity: int = 10`, `trade_trust: int = 3`, `own_product_respect: int = 2`.
  - `PRODUCT: dict[str, str] = {"farmer": "food", "lumberjack": "wood", "toolmaker": "tools"}` in `model.py`.
  - `class RelationshipChange(BaseModel): event_id: int; tick: int; dimension: Literal["trust","affinity","respect"]; delta: int; reason: str`
  - `class Relationship(BaseModel): trust: int = 0; affinity: int = 0; respect: int = 0; history: list[RelationshipChange] = []`
  - `class RelationshipBook(BaseModel): edges: dict[str, Relationship] = {}; processed: set[str] = set()` with
    `get(src: str, tgt: str) -> Relationship`, `apply_event(event: Event, village: Village) -> list[tuple[str, str, RelationshipChange]]`, `toward(src: str) -> dict[str, Relationship]`.
  - `label(rel: Relationship) -> str`: "friend" (affinity ≥ 20 and trust ≥ 5), "trusted partner" (trust ≥ 10), "distrustful" (trust ≤ −10), "rival" (affinity ≤ −20), else "acquaintance" if any history else "stranger".
  - Edge key `f"{src}->{tgt}"`; processed key `f"{event_id}:{src}->{tgt}:{dimension}"`.
  - `VillageEngine.relationships: RelationshipBook`; `VillageEngine._on_event(event: Event) -> None` called at the end of `_log`.
  - `gift_given` events gain item counts in `data` (`food`, `wood`, `tools` when nonzero).
  - `Observation.relationships: dict[str, Relationship]` (my edges, history trimmed to last 3).
  - `citizen_details` gains `relationships: {target: {..., "label": str, "history": [...]}}` for both directions (`"toward"` and `"from"`).

- [ ] **Step 1: Write the failing tests**

```python
def test_gift_raises_recipient_affinity_toward_giver_only():
    # emma gives arthur 2 food -> book.get("arthur","emma").affinity == 10; get("emma","arthur").affinity == 0; oliver edges untouched
    # change.event_id == the gift_given event id
def test_completed_trade_raises_trust_both_ways_and_respect_for_own_product():
    # arthur (lumberjack) gives wood, emma (farmer) gives food: trust +3 both; emma->arthur respect +2, arthur->emma respect +2
def test_refusal_counter_expiry_and_cancel_change_nothing():
def test_replaying_an_event_applies_nothing():
    # book.apply_event(same_event, village) a second time returns [] and scores unchanged
def test_scores_are_clamped():  # 11 gifts -> affinity 100, not 110
def test_relationships_reach_the_prompt_and_inspector():
    # turn_prompt contains "Arthur: trust 3, affinity 0, respect 2"; citizen_details["relationships"]["arthur"]["toward"]["label"]
```

- [ ] **Step 2: Run** `uv run pytest tests/test_village_relationships.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.** `apply_event` handles `gift_given` and `trade_accepted`
  (look up the offer by `data["offer_id"]` to find goods each side gave). Respect toward X
  applies when X gave any of `PRODUCT[X.occupation]`. Prompt section "How you feel about
  people (your own view):".
- [ ] **Step 4: Run** `uv run pytest -q` — Expected: all pass.
- [ ] **Step 5: Commit** `git commit -m "M3: directional trust, affinity and respect with event provenance"`

### Task 3: Memory, retrieval and reflection

**Files:**
- Create: `src/civilization/village/memory.py`, `src/civilization/village/reflection.py`
- Modify: `engine.py`, `observation.py`, `prompts.py`, `policy.py` (mock `reflect`),
  `orchestrator.py` (pass-through `reflect`), `llm_policy.py` (`reflect`), `tools.py` (`BELIEF_TOOL`)
- Test: `tests/test_village_memory.py`

**Interfaces:**
- Produces:
  - `class MemoryRecord(BaseModel): memory_id: str; agent_id: str; kind: Literal["working","episodic","semantic"]; content: str; source_event_ids: list[int] = []; source_memory_ids: list[str] = []; created_tick: int; participants: list[str] = []; tags: list[str] = []; salience: float; provenance: Literal["personally_observed","reported_statement","inference"]; confidence: float = 1.0`
  - `class MemoryBook(BaseModel): records: dict[str, MemoryRecord] = {}; working: dict[str, list[str]] = {}; episodic: dict[str, list[str]] = {}; semantic: dict[str, list[str]] = {}; next_id: int = 1; processed: set[int] = set()` with
    - `record_event(event: Event, village: Village) -> list[MemoryRecord]` (no-op if `event.id` in `processed`)
    - `retrieve(cid: str, people: set[str], tags: set[str], now: int) -> Recall`
    - `add_beliefs(cid: str, drafts: list[BeliefDraft], now: int) -> list[MemoryRecord]` (drops drafts citing ids not in this citizen's records)
    - `of(cid: str) -> list[MemoryRecord]` (all, newest first)
  - `class Recall(BaseModel): working: list[MemoryRecord]; episodic: list[MemoryRecord]; beliefs: list[MemoryRecord]`
  - `class BeliefDraft(BaseModel): content: str; source_memory_ids: list[str]`
  - `class ReflectionContext(BaseModel): citizen_id: str; name: str; day: int; memories: list[MemoryRecord]` (that day's episodic + working)
  - Policies may define `reflect(ctx: ReflectionContext) -> list[BeliefDraft]`; the engine calls it at the day boundary for each citizen (synchronously without executor, in a background future with one).
  - `mock_reflect(ctx: ReflectionContext) -> list[BeliefDraft]` in `reflection.py`.
  - `VillageEngine.memory: MemoryBook`; `Observation.recall: Recall | None`.
- Who remembers: actor and target of an event; everyone for `environment_started/ended`.
  `message_delivered` → recipient gets `reported_statement` content
  `'<Sender> told me: "<text>"'`. Skip `wait_started`, `move_started`, `arrived`, `rested`,
  `rest_started`, `new_day`, `regrowth`, `goal_changed`.
- Salience: gift 0.85, trade_accepted 0.7, trade_rejected/countered 0.55, trade_expired 0.5,
  went_hungry 0.8, environment_* 0.9, message 0.6, rejected/failed 0.5, work_completed 0.2,
  daily_meal 0.1, other 0.3. Tags: item names in `data`, event type family (`trade`, `gift`,
  `hunger`, `drought`/`harvest`/`wood_shortage`, `message`), participants.
- Retrieval score: `salience + 0.5·|participants ∩ people|>0 + 0.2·|tags ∩ tags_q| + 0.3·exp(-(now - created_tick)/ (2·ticks_per_day))`; query people = senders/proposers of new messages and offers; query tags = active event types + items below 2 in my inventory.
- Mock reflection: one belief per resource pair traded that day
  ("I traded 3 wood for 3 food today: about 1 wood per food.") citing those trade memories;
  one per environment start memory with lowered output ("Conditions like the drought cut my
  output."), only when a work memory that day shows reduced output.
- LLM reflection: `VillageLLMPolicy.reflect` sends one call with `BELIEF_TOOL` (`record_beliefs`,
  `beliefs: [{content, source_memory_ids}]`, max 3), counts against `budget`; on any error returns `[]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_gift_creates_memories_for_both_sides_citing_the_event():
def test_unrelated_citizen_gets_no_memory():
def test_message_becomes_reported_statement():  # provenance == "reported_statement", content starts "Arthur told me"
def test_working_window_and_caps_are_bounded():
    # 2000 work events -> len(working["emma"]) == 8, episodic <= 200, retrieve() returns <= 5 episodic, <= 3 beliefs
def test_later_decision_recalls_earlier_interaction():
    # gift day 0; on day 2 arthur gets an offer from emma -> Scripted saw obs.recall.episodic containing the gift memory; prompt has "What you remember"
def test_two_citizens_remember_the_same_trade_differently():  # contents differ ("I gave..."/"Emma gave me...")
def test_mock_reflection_cites_real_memories():  # belief.provenance == "inference", source_memory_ids ⊆ emma's ids
def test_llm_reflection_drops_unknown_citations():  # FakeLLMClient returns 2 beliefs, one citing "mem-999" -> 1 stored
def test_replayed_event_creates_no_duplicate_memory():
```

- [ ] **Step 2: Run** `uv run pytest tests/test_village_memory.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.** `_on_event` calls `memory.record_event` after relationships.
  The engine's `_observe_for_decision` attaches `recall`. Prompt sections:
  "What you remember:" (`- tick N: content`) and
  "What you believe (your own conclusions; they may be wrong):". Remove `FEED_MEMORY` trimming.
- [ ] **Step 4: Run** `uv run pytest -q` — Expected: all pass.
- [ ] **Step 5: Commit** `git commit -m "M3: private memory with sources, bounded retrieval and daily reflection"`

### Task 4: Mock reactions to scarcity

**Files:**
- Modify: `src/civilization/village/policy.py`
- Test: `tests/test_village_experiments.py`

**Interfaces:**
- Consumes: `Observation.recent_results`, `obs.offers_for_me`, `obs.my_offers`.
- Produces: `RoutinePolicy` gains `expired_streak: dict[str, int]` and `skip_until_day: dict[str, int]`; `state() -> dict` / `load_state(data: dict) -> None` covering all its fields (used by Task 6).
- Rules: reserve per item `{"food": 6 if farmer else 1, "wood": tool_wood_cost if toolmaker else 0, "tools": 0}`.
  An affordable offer whose requested item would drop below reserve → `CounterTrade` with the
  same `gives` and that item's request halved (min 1), summary starting "(scripted) Food is
  scarce for me". Counter-offers to me are accepted if affordable (existing path). Two
  consecutive expiries of my offers to a partner → skip proposing to them until next day.

- [ ] **Step 1: Write the failing tests**

```python
def test_farmer_short_of_food_counters_for_less():  # emma has 7 food, offer asks 3 -> CounterTrade requests food=1 (3//2)
def test_farmer_with_plenty_accepts():  # 20 food -> AcceptTrade when adjacent
def test_two_expiries_pause_proposals_to_that_partner_for_the_day():
def test_mock_village_survives_a_mild_drought():  # build_village("mock"), drought day 1 for 2 days, run 6 days: counters occur, trades still complete, no citizen hunger 100
```

- [ ] **Step 2: Run** — Expected: FAIL. **Step 3: Implement.** **Step 4: Run full suite** — PASS.
- [ ] **Step 5: Commit** `git commit -m "M3: scripted scarcity reactions for the mock policy"`

### Task 5: Metrics

**Files:**
- Create: `src/civilization/village/metrics.py`
- Modify: `api.py` (`GET /api/metrics`)
- Test: `tests/test_village_experiments.py`

**Interfaces:**
- Produces: `village_metrics(engine: VillageEngine) -> dict` with keys
  `offers_by_status: dict[str,int]`, `exchanges: list[{"pair": "wood→food", "given": int, "received": int, "ratio": float, "count": int}]`
  (pair named from the accepted offer's single-item sides; mixed bundles grouped as `"mixed"`),
  `gifts: list[{"giver","receiver","items"}]`, `hungry_days: dict[str,int]`,
  `stocks: dict[str, dict[str,int]]`, `totals: dict[str,int]`, `relationship_changes: list[{"source","target","dimension","delta","reason","event_id","tick"}]` (last 50).

- [ ] **Step 1: Write the failing tests**

```python
def test_metrics_count_offers_and_realised_ratios():
    # 1 accepted (wood 3 -> food 3), 1 rejected, 1 expired -> offers_by_status == {"accepted":1,"rejected":1,"expired":1,...}; exchanges[0]["ratio"] == 1.0
def test_metrics_endpoint():  # TestClient GET /api/metrics -> 200 with all keys
```

- [ ] **Step 2–4:** run (FAIL), implement, run full suite (PASS).
- [ ] **Step 5: Commit** `git commit -m "M3: economic and social metrics"`

### Task 6: Save and load

**Files:**
- Create: `src/civilization/village/saves.py`
- Modify: `engine.py`, `orchestrator.py`, `llm/budget.py` (`state`/`load_state`), `api.py`, `runner.py`, `cli.py`, `.gitignore` (`saves/`)
- Test: `tests/test_village_saves.py`

**Interfaces:**
- Produces:
  - `SAVE_VERSION = 1`; `SAVE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")`
  - `engine_state(engine: VillageEngine) -> dict` keys: `version, policy_mode, village, events, next_event_id, relationships, memory, policies: {cid: dict|None}`
  - `restore_engine(engine: VillageEngine, data: dict) -> None` (raises `ValueError` on version or roster mismatch; skips policy state when `policy_mode` differs)
  - `write_save(engine, directory: Path, name: str) -> Path`; `read_save(directory: Path, name: str) -> dict`; `list_saves(directory: Path) -> list[dict]` (`name, tick, day, saved_at`)
  - `VillageEngine.policy_mode: str` ("mock" or "llm", set by factory; default "mock")
  - `TriggeredPolicy.state()/load_state()` (calls, calls_today, day, prev obs, last decision); `CallBudget.state()/load_state()` (calls)
  - `VillageRunner.load(data: dict) -> None` (pauses, builds a fresh engine, restores)
  - API: `POST /api/save {"name"}` → `{"name","path"}`; `GET /api/saves`; `POST /api/load {"name"}`; 422 on bad name, 404 on missing.
  - CLI: `civilization village --load NAME` (server mode).
  - Saves directory: `saves/` in the current working directory, overridable via `create_village_app(saves_dir=...)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_save_and_load_preserve_everything(tmp_path):
    # mock village, drought scheduled, run 3 days, write_save; build fresh engine, restore:
    # citizens/inventories/needs/activities, offers, messages, environment (status, end_tick),
    # relationships (scores+history+processed), memory records, events list and ids all equal.
def test_restored_run_continues_identically(tmp_path):
    # run A 3 days -> save -> run 2 more days; restore B from save -> run 2 days; A and B event messages equal (mock is deterministic)
def test_no_double_effects_after_load(tmp_path):  # replay events after restore -> relationships and memory counts unchanged
def test_bad_save_names_are_refused(tmp_path):  # "../x", "", "a b" -> ValueError; API -> 422
def test_load_missing_save_is_404(tmp_path):
def test_save_api_round_trip(tmp_path):  # POST save, GET saves lists it, POST load restores tick
```

- [ ] **Step 2–4:** run (FAIL), implement, run full suite (PASS). In-flight futures are not
  saved; `restore_engine` clears `_pending` and sets "thinking" citizens to idle.
- [ ] **Step 5: Commit** `git commit -m "M3: save and load the complete village"`

### Task 7: Experiment panel, inspector tabs and metrics view

**Files:**
- Modify: `src/civilization/village/api.py` (`POST /api/environment` taking `EventRequest`; 422 on invalid), `static/index.html`, `static/app.js`, `static/style.css`
- Test: `tests/test_village_experiments.py` (API only)

**Interfaces:**
- Consumes: `/api/snapshot.active_events`, `/api/citizens/{id}.relationships|memories`, `/api/metrics`, save/load endpoints.
- `citizen_details` gains `memories: {"working": [...], "episodic": [...last 20], "beliefs": [...]}`.

- [ ] **Step 1: Failing API tests**: `test_trigger_event_endpoint` (POST drought → 200, snapshot `active_events` after a step has 1); `test_trigger_event_rejects_bad_request` (severe harvest → 422).
- [ ] **Step 2–4:** run, implement endpoint and page: experiment panel (type, severity, days, Apply; save name + Save; saves dropdown + Load), banner with days left, farm tint (drought `#c8a85a` overlay, harvest `#7fbf4d`), inspector tabs Relationships and Memory (each item shows its sources: `evt-12`, `mem-4`), metrics panel. Full suite PASS.
- [ ] **Step 5: Browser check** with `uv run civilization village`: trigger a drought, watch output fall in the feed, open Emma's Memory and Relationships tabs, save, reset, load. Screenshot.
- [ ] **Step 6: Commit** `git commit -m "M3: experiment panel, inspector memory and relationships, metrics view"`

### Task 8: Progress record

**Files:** Modify `docs/progress.md`, `docs/spec-coverage.md`, `README.md`.

- [ ] **Step 1:** Add "Spec Milestone 3 ✅" with run commands, a table of spec item → file,
  what the mock drought run shows (with real numbers from a run), not verified (live LLM),
  assumptions to confirm (respect rule, label thresholds, salience values, wood shortage
  capacity halving, JSON saves).
- [ ] **Step 2:** `uv run pytest -q && uv run ruff check .` — PASS.
- [ ] **Step 3: Commit** `git commit -m "Docs: spec milestone 3 progress and coverage"`
