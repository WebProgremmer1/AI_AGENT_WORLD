# Crime, Communities and Changing Sides Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Under rules version 4, villagers in every village belong to groups with food stores, ask for help, may steal, are seen or not, are judged by their group, and may accept a rival group's invitation; consequential choices are engine-posed dilemmas.

**Architecture:** New state lives on `Village` (groups, open dilemmas, help requests) and `Citizen` (group, drawn_today, four traits). A new `dilemmas.py` defines dilemmas and the trait-weighted scripted answer; the engine poses dilemmas, asks the citizen's policy, records each answer in a new `engine.answers` list that saves and replay compare. Everything new is gated by `engine.rules_version >= 4`.

**Tech Stack:** Python 3.13, Pydantic 2, FastAPI, pytest, Ruff, uv. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-18-crime-communities-design.md`

## Global Constraints

- Work only in `ai-virtual-civilization-backend/` on `m4-backend`; never edit `src/civilization/village/static/` or `demos/` (Astra's).
- API changes are additive only; no field renamed or removed.
- `GOLDEN_SHA` in `tests/test_village_golden.py` is never changed. The existing golden test pins `rules_version = 3`.
- `tests/fixtures/replays` v1/v2 recordings must keep replaying; never regenerate them.
- No LLM call per tick; dilemmas only at the moments the spec lists. Tests mock all LLM calls (`civilization.llm.fake.FakeLLMClient`).
- No randomness module: scripted answers use `sha256(f"{citizen}:{tick}:{kind}")`.
- Traits weight choices, never decide them: every scripted option keeps a nonzero chance unless it is invalid.
- Before each commit: `PYTHONPATH=src .venv/bin/python -m pytest -q` exits 0 and `.venv/bin/ruff check . && .venv/bin/ruff format --check .` pass. Check pytest's exit code, not a piped tail. (`uv sync` re-hides the `.pth` file on macOS; keep `PYTHONPATH=src`.)
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A villager out of sight learns nothing.** A citizen 4+ tiles away from a theft, or inside a different building, gains no memory of it, and never gets a report or ruling dilemma about it except through the public ruling. (Task 5 test.)
2. **Loading an older save mid-game under version 4.** A version 3 live save (no groups, no new traits) restores and runs 40 ticks without error, with no dilemmas posed (it has no groups). (Task 1 test.)
3. **A dilemma whose options became invalid before it was answered** (async LLM answer arrives after the store was emptied or the citizen moved): the engine re-validates and falls back to "leave"/no action, logging `dilemma_expired`, never applying an impossible transfer. (Task 3 test.)
4. **A group's leader is the thief or the suspect.** No self-ruling: if the suspect is the leader, the ruling dilemma is not posed and the complaint is logged as `complaint_unheard`. (Task 6 test.)
5. **A villager leaves while owing repayment.** The repayment contract stays with the original leader; changing sides does not cancel it. (Task 7 test.)

---

### Task 1: Rules version 4, new traits, and replay stripping

**Files:**
- Modify: `src/civilization/village/world_events.py`, `model.py`, `branches.py`, all four bundled `*.toml`
- Test: `tests/test_village_golden.py`, `tests/test_village_replay_versions.py`, `tests/test_village_saves.py`

**Interfaces:**
- Produces: `world_events.RULES_VERSION == 4`; `Traits.greed/honesty/loyalty/fairness: float = Field(0.5, ge=0, le=1)`; `branches.strip_newer_fields(actual: dict, version: int) -> None` used by replay (moves the existing `food_remainder`/`food_carry` stripping into it).

- [ ] **Step 1: Write failing tests**
  - `test_three_citizen_mock_run_is_unchanged`: add `engine.rules_version = 3` before `engine.run`; digest stays `GOLDEN_SHA`.
  - `test_new_traits_default_for_old_saves`: `Traits(generosity=.5, sociability=.5, ambition=.5, risk_tolerance=.5, curiosity=.5).honesty == 0.5`.
  - `test_bundled_villagers_have_all_traits`: for every name in `BUNDLED_VILLAGES`, every citizen's TOML `traits` table has the 9 keys.
  - `test_old_live_save_runs_under_v4` (Review Focus 2): write a three-villager save, delete the four new trait keys from each citizen in the JSON, restore into a fresh engine, `run(40)` without error, and no event type starts with `dilemma`.
- [ ] **Step 2: Run; expect the trait tests to fail.**
- [ ] **Step 3: Implement.** Bump `RULES_VERSION` to 4 with a `#   4: groups, help, theft, rulings, changing sides` line in its comment. Add the traits. Hand-pick values in every TOML that fit each villager's `personality` text (e.g. Emma generous, community-minded → honesty .8, loyalty .8, fairness .75, greed .2). Add `strip_newer_fields` (version < 4 pops `groups`, `dilemmas`, `help_requests` from the village, `group`, `drawn_today` and the four traits from each citizen; version < 3 and < 2 as today).
- [ ] **Step 4: Run the full suite; expect pass (no v4 behaviour exists yet).**
- [ ] **Step 5: Commit** "Add rules version 4 and four new traits".

### Task 2: Groups, stores, rations and deposits

**Files:**
- Create: `src/civilization/village/groups.py` (validate/apply for group actions, like `community.py`)
- Modify: `model.py`, `actions.py`, `engine.py`, `observation.py`, `policy.py`, `tools.py`, bundled TOMLs
- Test: `tests/test_village_groups.py`

**Interfaces:**
- Produces:
  - `model.Group(BaseModel)`: `id: str, name: str, purpose: str, founder: str, leader: str, members: list[str], store_food: int = Field(0, ge=0), store_door: str` (building id), `ration_per_day: int = 1, barred: dict[str, int] = {}` (citizen → tick barring ends), `history: list[int] = []`.
  - `Village.groups: dict[str, Group] = {}`; `Citizen.group: str | None = None`; `Citizen.drawn_today: int = 0` (reset at the day boundary with `harvested_today`).
  - `Village.group_of(cid) -> Group | None`; `Village.store_at(building_id) -> Group | None`.
  - Actions `DrawRation(type="draw_ration")`, `Deposit(type="deposit", food: int = Field(ge=1))`; both added to `AnyAction` and as LLM tools in `tools.py`.
  - `Observation.rules_version: int` and `Observation.my_group: Group | None`.
  - Events: `ration_drawn`, `food_deposited` (actor = citizen, `group=<id>`, `food=n`).
- TOML: `[[groups]]` tables with `id, name, purpose, leader, members, store_door`; founder = leader. Three villagers: Emma (leader) + Arthur; Oliver alone with store at `home_oliver`. Five/ten/twenty: two groups each, roughly balanced, leaders with high sociability or ambition, 1–3 independents.

- [ ] **Step 1: Write failing tests**
  - `test_groups_load_from_village_files`: three villagers → 2 groups; Emma's group members `["emma", "arthur"]`; each citizen's `group` matches.
  - `test_member_draws_one_ration_per_day`: member at `store_door` with store 3: `DrawRation` → +1 food, store 2; second `DrawRation` same day rejected ("already drew today"); next day allowed.
  - `test_non_member_and_barred_cannot_draw`; `test_deposit_moves_food_into_store`.
  - `test_group_actions_rejected_before_v4`: `rules_version = 3` → `validate` returns "not available under these rules".
  - `test_scripted_member_deposits_spare_food`: under v4, a member holding more than `3 + round(5 * generosity)` food deposits the excess when at the store door; `RoutinePolicy` never issues group actions when `obs.rules_version < 4`.
- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement** the model, loader (`[[groups]]`, unknown member or door → `ValueError`), `groups.validate/apply`, engine dispatch (as for `community.CivicAction`), day reset, observation fields, tools, and the scripted rules: deposit spare food; when hungry with no food and own store non-empty, go to the store and draw.
- [ ] **Step 4: Run the full suite. Many v4 numbers may move (deposits change inventories). For each failing test: if it tests an unrelated mechanic with fixed numbers, pin it with `engine.rules_version = 3` and say so in a comment; if it tests something groups should not affect, fix the code. Record the list in the commit message.**
- [ ] **Step 5: Commit** "Add groups with food stores, rations and deposits".

### Task 3: Dilemmas, recorded answers and the LLM answer

**Files:**
- Create: `src/civilization/village/dilemmas.py`
- Modify: `engine.py`, `saves.py`, `branches.py`, `policy.py`, `llm_policy.py`, `prompts.py`, `model.py`
- Test: `tests/test_village_dilemmas.py`

**Interfaces:**
- Produces:
  - `Option(BaseModel)`: `id: str, text: str, weight: float` (scripted base weight ≥ 0).
  - `Dilemma(BaseModel)`: `id: int, kind: Literal["help", "theft", "report", "response", "ruling", "recruit", "join"], citizen: str, tick: int, options: list[Option], context: list[str], subject: str | None = None` (the other villager), `group: str | None = None`, `amount: int = 0`, `about_event: int | None = None`.
  - `Village.dilemmas: list[Dilemma] = []`, `Village.next_dilemma_id: int = 1`.
  - `scripted_answer(d: Dilemma) -> str`: pick by weighted sampling with `u = int(sha256(f"{d.citizen}:{d.tick}:{d.kind}").hexdigest()[:8], 16) / 2**32`.
  - `Policy` protocol gains optional `answer(dilemma: Dilemma) -> tuple[str, str]` (option id, reason). `RoutinePolicy.answer` → `(scripted_answer(d), "scripted")`. Engine uses `scripted_answer` when a policy lacks `answer`.
  - `VillageLLMPolicy.answer(d)`: one `client.complete` with a single tool `choose(option: enum[option ids], reason: str)`; prompt from `prompts.dilemma_prompt(d)`; budget via `try_acquire`/`record`. No tool, bad id, `LLMError` or no budget → `(scripted_answer(d), "fallback: <why>")`.
  - `VillageEngine.pose(d_kind, citizen, options, context, **fields) -> Dilemma` (appends, logs `dilemma_posed`); `VillageEngine._resolve: dict[str, Callable[[Dilemma, str], None]]` handlers registered by later tasks; `engine.answers: list[dict]` rows `{"tick", "citizen", "dilemma_id", "kind", "answer", "reason"}`.
  - Engine flow: in `_advance`, an idle citizen with an open dilemma answers it instead of deciding (sync without executor; with an executor, submit and resolve like decisions, reusing `max_decision_age`). Before applying, the handler re-validates; if invalid → log `dilemma_expired` and do nothing.
  - Saves: `engine_state` adds `"answers"`; `restore_engine` reads `data.get("answers", [])`. Branch gains `"answer_start"`. Replay's recorded policy answers from a second deque of answer rows (checking `(tick, citizen, dilemma_id)`), and compares `answers` when the saved file has them.
- Events: `dilemma_posed` and `dilemma_answered` go in `memory.NOT_REMEMBERED`.

- [ ] **Step 1: Write failing tests** using a test-only kind registered in the test (a handler that logs `test_resolved`):
  - `test_scripted_answer_is_repeatable_and_weighted`: same dilemma → same answer; over 200 ticks an option with weight 3 is chosen more often than one with weight 1, and both occur.
  - `test_zero_weight_option_is_never_chosen`.
  - `test_engine_answers_before_next_decision_and_records_it`: after `pose`, the next `step` logs `dilemma_answered`, `engine.answers` has one row, and the citizen's `decide` was not called that tick.
  - `test_llm_answer_is_validated`: `FakeLLMClient([tool_response("choose", option="b", reason="r")])` → `("b", "r")`; bad option id → fallback with reason starting "fallback"; budget of 0 → fallback without a call.
  - `test_expired_dilemma_does_nothing` (Review Focus 3): handler's validity check returns an error → `dilemma_expired`, no state change.
  - `test_answers_save_and_replay`: a comparison whose event run poses a test dilemma replays exactly; tampering with one answer row → `ValueError`.
- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** "Add engine-posed dilemmas with recorded answers".

### Task 4: Asking for help

**Files:** Modify `actions.py`, `engine.py`, `groups.py`, `policy.py`, `tools.py`, `memory.py`, `relationships.py`, `model.py`. Test: `tests/test_village_help.py`.

**Interfaces:**
- Consumes: `pose`, `_resolve`, `scripted_answer` (Task 3); `Group`, `group_of` (Task 2).
- Produces: action `AskForHelp(type="ask_for_help", to: str, food: int = Field(1, ge=1, le=3))`; `Village.help_requests: list[HelpRequest]` with `HelpRequest(id, asker, helper, food, tick, answered: bool = False)`; help dilemma options `from_store` (only if helper leads a group with `store_food >= food`), `own_food` (only if helper has `food + daily_food` or more), `refuse`. Events `help_requested`, `help_given` (data `source="store"|"own"`, `food`), `help_refused` (data `timeout=1` when unanswered by the end of the next day). Memory: all three remembered by both people (salience 0.85 for given/refused). Relationships: given → asker affinity +`r.gift_affinity`, trust +2; refused → asker affinity −2 (no trust change: refusing is lawful).
- Scripted weights: `own_food`: generosity × reserve factor × (1 + affinity/50); `from_store`: generosity + fairness, ×1.5 if asker is a member; `refuse`: (1 − generosity) + greed. The scripted asker asks its own leader first, then the citizen it has highest affinity with; at most one open request per asker.

- [ ] **Step 1: Write failing tests:** `test_leader_gives_from_store`, `test_unanswered_request_counts_as_refused` (run two day boundaries; `help_refused` with `timeout`), `test_refusal_is_remembered_by_both`, `test_ask_rejected_before_v4`, `test_store_option_absent_when_store_empty`.
- [ ] **Steps 2–4:** run (fail), implement, run full suite.
- [ ] **Step 5: Commit** "Let villagers ask for help and remember refusals".

### Task 5: Theft, witnesses and discovery

**Files:** Modify `engine.py`, `groups.py`, `policy.py`, `memory.py`, `model.py`. Test: `tests/test_village_theft.py`.

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces:
  - Theft dilemma posed in `_advance` to an idle citizen at a store door when: `rules_version >= 4`, `hunger >= hungry_at`, `count("food") == 0`, and they may not draw (non-member, barred, or `drawn_today >= ration_per_day`); at most once per citizen per day. Options: `take` (amount = `daily_food`, capped by `store_food`, absent if store empty), `ask_leader`, `leave`.
  - Scripted weights: `take`: hunger/100 × (1 − honesty) × (0.5 + greed) × (0.5 + risk_tolerance) × (0.4 if anyone within 3 tiles else 1) × (1.5 if they remember a refusal in the last 2 days); `ask_leader`: honesty + fairness; `leave`: honesty.
  - Event `food_stolen` (actor = thief, target `None`, data `group`, `food`); remembered by the thief only; no relationship rule. Constant `HIDDEN_EVENT_TYPES = {"food_stolen"}` in `events.py`.
  - `MemoryBook.record_witness(cid: str, event: Event, evidence: Literal["saw_act", "saw_near", "discovered"], content: str, village: Village) -> MemoryRecord`: provenance `personally_observed`, `details={"evidence": evidence, "group": ..., "food": ..., "thief": <id only for saw_act>}`, salience 0.9.
  - Witnesses at the theft tick, by Chebyshev distance from the thief's tile, excluding the thief and anyone inside a building (activity resting/working at another building): ≤1 → `saw_act`, 2–3 → `saw_near`.
  - `Group.unseen_losses: list[int]` (theft event ids); when the group leader stands at `store_door`, each becomes a `discovered` memory for the leader (log `food_missing_noticed`, actor leader, target `None`, not hidden) and the list clears.

- [ ] **Step 1: Write failing tests:** `test_hungry_outsider_at_store_gets_theft_dilemma`; `test_member_with_ration_left_gets_no_theft_dilemma`; `test_theft_moves_food_and_is_hidden`; `test_witness_distance_sets_evidence` (place witnesses at 1, 3 and 4 tiles: `saw_act`, `saw_near`, nothing — Review Focus 1); `test_leader_discovers_missing_food_on_next_visit`; `test_honest_villager_rarely_steals` (honesty 0.95 vs 0.05 over 100 posed dilemmas: counts of `take` strictly ordered, both > 0).
- [ ] **Steps 2–4:** run (fail), implement, run full suite.
- [ ] **Step 5: Commit** "Add food theft, witnesses and discovery".

### Task 6: Reports, accusations, responses and rulings

**Files:** Modify `engine.py`, `groups.py`, `memory.py`, `relationships.py`, `contracts.py`. Test: `tests/test_village_justice.py`.

**Interfaces:**
- Consumes: Tasks 3–5.
- Produces, in this order of play:
  1. **Report dilemma** posed to a `saw_act` witness at their next turn: `tell_leader` (sends a structured `report` message; leader stores a `reported_statement` memory naming source and thief), `stay_silent`, `confront` (message to thief; thief remembers being seen). Weights: tell = fairness + trust-in-leader/50 − loyalty × affinity-to-thief/100; silent = loyalty × max(0, affinity-to-thief)/50 + (1 − courage[=risk_tolerance]); confront = risk_tolerance.
  2. **Accusation** (code, not a choice): a leader with a `discovered` memory and a suspect logs `accused` (actor leader, target suspect). Suspect = the thief named in a report; else a member or outsider whose help request the leader refused in the last 2 days. If the suspect is the leader (Review Focus 4) log `complaint_unheard` instead.
  3. **Response dilemma** for the accused: `admit`, `deny`. Weights: admit = honesty (+0.5 if a report exists and they were confronted); deny = 1 − honesty. Denial by someone who did not steal is truthful. Events `admitted`, `denied`.
  4. **Ruling dilemma** for the leader: `forgive`, `repay`, `bar` (3 days), `expel` (only if the suspect is a member), `no_action`. Weights depend on evidence (report = strong, motive only = weak): strong → repay/bar likelier; weak → forgive/no_action likelier; fairness raises repay over expel; trust in suspect lowers punishment; a denial against a report from a witness the leader trusts (trust ≥ 5) gives the leader trust −5 toward the accused.
  5. **Consequences:** `repay` creates an active `Contract` from suspect to leader for the amount, due in 2 days, delivered into the store; `bar` sets `barred[suspect] = tick + 3 * ticks_per_day`; `expel` removes membership. Event `ruling_announced` (actor leader, target suspect, data `ruling`, `group`) is added to `memory.PUBLIC` and remembered by everyone as a `reported_statement`. Relationships: suspect → leader trust −3 for bar/expel, +3 for forgive.

- [ ] **Step 1: Write failing tests:** `test_witness_report_reaches_leader_as_reported_statement`; `test_report_leads_to_accusation_and_response`; `test_motive_only_suspicion_from_refused_help`; `test_leader_never_rules_on_self` (Review Focus 4); `test_repay_creates_contract_into_store`; `test_bar_and_expel_apply`; `test_ruling_is_public_but_theft_stays_hidden` (every citizen has a `ruling_announced` memory; only thief and witnesses have theft memories).
- [ ] **Steps 2–4:** run (fail), implement, run full suite.
- [ ] **Step 5: Commit** "Add reports, accusations and group rulings".

### Task 7: Invitations and changing sides

**Files:** Modify `engine.py`, `groups.py`, `memory.py`, `relationships.py`. Test: `tests/test_village_sides.py`.

**Interfaces:**
- Consumes: Tasks 3, 4, 6.
- Produces:
  - **Recruit dilemma** for a group leader who, in the last 2 days, remembers a `ruling_announced` of bar/expel/repay about a non-member, or a `help_refused` they heard about via a help request to them from a non-member. Options: `invite_with_gift` (gives `daily_food * 2` if they have it), `invite`, `ignore`. Weights: generosity + ambition for inviting; gift needs generosity > 0.5 and the food.
  - **Join dilemma** for the invitee: `accept`, `decline`. Weights: accept = hunger/100 + harshness (expel 1, bar .7, repay .4, none 0) + trust-in-inviter/50 + (0.5 if gifted); decline = loyalty + max(0, trust-in-own-leader)/50.
  - Event `changed_sides` (actor villager, data `from_group`, `to_group`) in `memory.PUBLIC`. Relationship rule: each former group member M: if M remembers the ruling and M.fairness ≥ 0.6, M → old leader trust −3; otherwise M → villager trust −round(6 × M.loyalty), affinity −round(4 × M.loyalty).
  - An open repayment contract is untouched (Review Focus 5). A villager who leaves a one-person group as its only member dissolves it (store food goes with them).

- [ ] **Step 1: Write failing tests:** `test_harsh_ruling_prompts_rival_invitation`; `test_accepting_moves_membership_and_is_public`; `test_former_members_react_by_loyalty_and_fairness`; `test_repayment_survives_changing_sides` (Review Focus 5); `test_loyal_villager_usually_declines` (loyalty .95 vs .05 over 100 posed dilemmas).
- [ ] **Steps 2–4:** run (fail), implement, run full suite.
- [ ] **Step 5: Commit** "Add rival invitations and changing sides".

### Task 8: What the player can see

**Files:** Modify `api.py`, `engine.py` (`citizen_details`), `../WORKTREES.md` (outside the repo, in `outputs/`). Test: `tests/test_village_groups_api.py`.

**Interfaces:**
- Produces: `GET /api/groups` → `{"groups": [{id, name, purpose, leader, members, store_food, barred, recent: [event dicts, last 10]}]}`; `/api/events` rows gain `"hidden": bool` (`type in HIDDEN_EVENT_TYPES`); `/api/citizens/{id}` gains `traits` (all 9), `group`, `role` (`"leader"|"member"|None`), `knowledge`: that citizen's memories tagged theft/help/ruling/sides, newest 15, each with `content`, `provenance`, `evidence` (or null), `tick`.

- [ ] **Step 1: Write failing tests:** `test_groups_endpoint`, `test_events_flag_hidden_theft`, `test_citizen_knowledge_shows_only_their_own` (a non-witness's `knowledge` has no theft entry).
- [ ] **Steps 2–4:** run (fail), implement, run full suite.
- [ ] **Step 5:** Add an Astra section to `outputs/WORKTREES.md` listing the new endpoint and fields. Commit (repo files only) "Expose groups, hidden events and villager knowledge".

### Task 9: Version 4 golden, the story scenario, and docs

**Files:** Modify `tests/test_village_golden.py`, `docs/m4-expansion.md`, `docs/progress.md`. Create `tests/test_village_story.py`.

- [ ] **Step 1: Story scenario test** `test_scarcity_produces_theft_report_ruling_and_side_switch`: five villagers, v4; empty the food of the citizen with the lowest honesty and set their hunger to `hungry_at`; schedule two overlapping severe droughts plus winter from tick 1; run up to 12 days. Assert the log contains, in causal order (each after the one it depends on): `help_refused`, `food_stolen`, a witness memory or `food_missing_noticed`, `ruling_announced`, and either `changed_sides` or a `join` answer `decline`. Tune Task 4–7 weights (allowed by the spec) until it passes; record the final weights in `docs/m4-expansion.md`.
- [ ] **Step 2: Version 4 golden** `test_three_citizen_v4_run_is_frozen`: run the three-villager village 480 ticks under v4 and freeze its digest as `GOLDEN_SHA_V4` (computed once from this run, then never changed).
- [ ] **Step 3: Replay** `test_v4_comparison_with_theft_replays`: from the story setup saved at tick 1, a 10-day comparison replays exactly (answers included).
- [ ] **Step 4: Docs:** a "Crime, groups and changing sides" section in `docs/m4-expansion.md` (rules, dilemmas, who knows what, version 4); a row in `docs/progress.md`.
- [ ] **Step 5: Full suite and Ruff; commit** "Freeze the version 4 ledger and test the scarcity story".
