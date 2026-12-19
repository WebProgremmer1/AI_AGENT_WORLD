# Spec M4 step 1: Five Citizens Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move job rules into the village file, add Sophie (farmer) and Henry (lumberjack), and
measure how model calls and speed grow from 3 to 5 citizens.

**Architecture:** A `Job` table on `Village` replaces the hardcoded `WORKPLACE`/`PRODUCT`
constants and the per-job `if` branches; one generic work routine reads it. The three-citizen
village is frozen as `three_citizens.toml` with a golden-run test proving the refactor changes
nothing. A `CallCounter` policy wrapper counts the calls LLM mode would make without changing
mock decisions; `civilization village-report` prints one row per village.

**Tech Stack:** Python 3, pydantic, FastAPI, pytest, ruff; canvas page in `static/`.

**Spec:** `docs/superpowers/specs/2026-12-18-spec-m4-population-design.md`

## Global Constraints

- Engine owns state; every action validated; mock policy is scaffolding (spec §2).
- Mock policy depends on needs and job only, never personality (spec §2 rule 5).
- Keep expansion configuration-driven; no NPC-specific storylines (spec §15).
- The three-citizen village must behave exactly as before (design anti-goal).
- No new dependencies.
- Run everything with `uv run` from `~/Desktop/ai-virtual-civilization`. Lint: `uv run ruff check .`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **An older 3-citizen save loaded on the new 5-citizen server** must load with its own 3
   citizens and continue, not fail with "citizens don't match" (test in Task 3).
2. **A save written before jobs existed** (no `jobs` key) must load with the default jobs and
   continue identically (test in Task 2).
3. **A village file with a typo** in a job name, workplace or item must fail at load with a
   message naming it, not with a `KeyError` mid-run (tests in Task 2).
4. **Two lumberjacks finishing on the same tick with little wood left** must never take the
   forest below 0 or create wood (test in Task 3).
5. **No one else makes the good a citizen wants** (e.g. a village with no toolmaker, or only
   the citizen themself) must mean no offer, not a crash (test in Task 4).

---

### Task 1: Freeze the three-citizen village and its golden run

**Files:**
- Create: `src/civilization/village/three_citizens.toml` (byte-for-byte copy of the current `default_village.toml`)
- Modify: `src/civilization/village/model.py` (`load_village`)
- Modify: `src/civilization/village/engine.py` (`default_engine`)
- Modify: `tests/test_village.py`, `tests/test_village_social.py`, `tests/test_village_saves.py`, `tests/test_village_memory.py`, `tests/test_village_experiments.py`
- Create: `tests/test_village_golden.py`

**Interfaces:**
- Produces: `load_village(source: str | Path | None = None) -> Village`: `None` or `"default"` →
  bundled `default_village.toml`; a bare name matching a bundled `<name>.toml` → that file;
  anything else → a path. Unknown bare name with no such file → `FileNotFoundError` naming it.
- Produces: `BUNDLED_VILLAGES: tuple[str, ...]` in `model.py` = stems of bundled `*.toml`.
- Produces: `default_engine(village: Village | None = None) -> VillageEngine` (mock policies for that village; default village when `None`).
- Produces: `tests/test_village_golden.py::golden_digest(engine) -> list[tuple]`, one tuple per event: `(tick, type, actor, target, success, sorted deltas)`.

- [ ] **Step 1:** Copy `default_village.toml` to `three_citizens.toml`; change its header comment to say it is the original three-citizen village kept for comparison.
- [ ] **Step 2:** In every listed test file, replace `load_village()` with `load_village("three_citizens")`, and `default_engine()` / `create_village_app()` calls with ones built on `three_citizens` (`create_village_app(lambda village=None: default_engine(village or load_village("three_citizens")))`). Tests must not depend on what the default village contains.
- [ ] **Step 3: Write the failing tests**

```python
def test_bundled_names_and_paths_load():
    assert set(load_village("three_citizens").citizens) == {"emma", "arthur", "oliver"}
    assert "three_citizens" in BUNDLED_VILLAGES and "default_village" in BUNDLED_VILLAGES
    with pytest.raises(FileNotFoundError, match="nowhere"):
        load_village("nowhere")

def test_three_citizen_mock_run_is_unchanged():
    engine = default_engine(load_village("three_citizens"))
    engine.run(12 * 40)
    m = village_metrics(engine)
    assert m["offers"] == GOLDEN_OFFERS            # dict by status, recorded in Step 5
    assert {c.id: c.inventory for c in engine.village.citizens.values()} == GOLDEN_INVENTORIES
    assert hashlib.sha256(repr(golden_digest(engine)).encode()).hexdigest() == GOLDEN_SHA
```

(Use the real key names `village_metrics` returns for offers by status.)
- [ ] **Step 4:** Run `uv run pytest tests/test_village_golden.py -v`. Expected: FAIL (`load_village` takes no name / constants undefined).
- [ ] **Step 5:** Implement `load_village(source)`, `BUNDLED_VILLAGES`, `default_engine(village)`. Run the 12-day mock run once **on the unmodified engine** and paste its offer counts, final inventories and digest hash into the test as `GOLDEN_OFFERS`, `GOLDEN_INVENTORIES`, `GOLDEN_SHA`. (The M3 record says 19 accepted, 3 rejected over 12 days; if the counts differ, stop and report.)
- [ ] **Step 6:** Run `uv run pytest -q && uv run ruff check .`. Expected: 264 + 2 passed, lint clean.
- [ ] **Step 7:** Commit: `M4: freeze the three-citizen village and its golden mock run`.

---

### Task 2: Jobs defined in the village file

**Files:**
- Modify: `src/civilization/village/model.py` (add `Job`, `default_jobs`, `Village.jobs`, validation; remove `WORKPLACE`, `PRODUCT`, `Occupation`)
- Modify: `src/civilization/village/engine.py` (`validate` Work branch, `_apply` Work branch, `_complete_work`, `_missing_inputs`, `_observe*` to pass jobs)
- Modify: `src/civilization/village/observation.py` (`Observation.jobs`)
- Modify: `src/civilization/village/orchestrator.py` (`_routine` → module function `routine_decision`)
- Modify: `src/civilization/village/relationships.py` (own-product respect)
- Modify: `src/civilization/village/policy.py` (job rules by product/inputs, not job names)
- Modify: `src/civilization/village/prompts.py` (job line generated from `Job`)
- Test: `tests/test_village_jobs.py`

**Interfaces:**
- Consumes: Task 1's `load_village`, golden test.
- Produces, in `model.py`:

```python
class Job(BaseModel):
    workplace: str                     # building id
    product: str                       # one of ITEMS
    amount: int = Field(ge=1)          # base output per work action
    inputs: dict[str, int] = {}        # consumed per work action
    tool_helps: bool = False
    hunger_halves: bool = True
    draws_from_forest: bool = False    # output capped by and taken from woodlot_stock

def default_jobs(rules: Rules) -> dict[str, Job]   # farmer/lumberjack/toolmaker from rules
```

  `Village.jobs: dict[str, Job] = {}`; the `Village` validator fills it with
  `default_jobs(self.rules)` when empty, then checks: every citizen's `occupation` is a job;
  every job's `workplace` is a building; `product` and every `inputs` key are in `ITEMS`;
  inputs are positive. Errors name the citizen/job and the bad value.
  `Citizen.occupation: str`. `Village.job_of(cid: str) -> Job`.
  `load_village` reads an optional `[jobs.<name>]` table.
- Produces: `Observation.jobs: dict[str, Job] = {}` (filled by the engine for every observation).
- Produces: `orchestrator.routine_decision(last: Decision | None, obs: Observation) -> Decision | None` (the current `_routine` logic, workplace from `obs.jobs`). `TriggeredPolicy._routine` calls it.
- Produces: `prompts.job_line(job: Job, place_name: str, rules: Rules) -> str`.

Defaults (`default_jobs`): farmer `farm/food/rules.farm_yield`, tool_helps; lumberjack
`forest/wood/rules.wood_yield`, tool_helps, draws_from_forest; toolmaker
`workshop/tools/1`, inputs `{wood: rules.tool_wood_cost}`, hunger_halves false.

Generic completion (replaces the three branches, same results):
`bonus = tool_bonus if using a tool and job.tool_helps`; `conditions = food_multiplier(env)`
if `job.product == "food"` else 1; output `= _yield(job.amount + bonus, hungry and
job.hunger_halves, conditions)`; if `draws_from_forest`, cap at and subtract from
`woodlot_stock`; subtract inputs; delta lists inputs (negative) before the product. Feed notes
unchanged: "(hungry: output halved)" only when `hunger_halves`, "(conditions: output x…)"
only for food. Missing inputs: `"needs {Items(**inputs).describe()} to work as a {occupation}
(has {what they have of those items})"`; forest-empty message unchanged.

Mock policy, same behaviour expressed by product: "needs food" = my product isn't food and
food ≤ 1 (offer 3 wood if my product is wood and I have ≥ 3, else 1 tool); "needs wood" = my
job's wood input > my wood (offer 1 tool for 4 wood); "needs a tool" = my product is food,
no tools, none equipped, food ≥ 8 (offer 3 food). Reserves: food 6 if my product is food else
1; wood = my job's wood input. `_want` returns the wanted **item**; partner lookup keeps
today's "first citizen whose job makes it" until Task 4.

- [ ] **Step 1: Write the failing tests** in `tests/test_village_jobs.py`:

```python
def test_default_jobs_come_from_the_rules():
    v = load_village("three_citizens")
    assert v.jobs["farmer"] == Job(workplace="farm", product="food", amount=3, tool_helps=True)
    assert v.jobs["toolmaker"].inputs == {"wood": 2} and not v.jobs["toolmaker"].hunger_halves
    assert v.jobs["lumberjack"].draws_from_forest

def test_a_new_job_from_the_file_works(tmp_path):
    # three_citizens.toml plus [jobs] with farmer/lumberjack/toolmaker and a "forager"
    # (workplace forest, product food, amount 2); oliver's occupation set to forager.
    # Oliver at the forest door works 3 ticks -> +2 food, forest stock unchanged.

@pytest.mark.parametrize("change, message", [
    ("occupation = \"wizard\"", "wizard"),          # citizen with unknown job
    ("workplace = \"castle\"", "castle"),           # job at a missing building
    ("product = \"gold\"", "gold"),                 # unknown item
])
def test_bad_job_config_fails_at_load(tmp_path, change, message):
    with pytest.raises(ValueError, match=message): ...

def test_old_save_without_jobs_loads_and_continues(tmp_path):
    e = default_engine(load_village("three_citizens")); e.run(100)
    state = engine_state(e); del state["village"]["jobs"]
    fresh = default_engine(load_village("three_citizens")); restore_engine(fresh, state)
    e.run(100); fresh.run(100)
    assert golden_digest(fresh) == golden_digest(e)

def test_job_line_describes_the_job():
    rules = Rules()
    jobs = default_jobs(rules)
    assert "+3 food" in job_line(jobs["farmer"], "Farm", rules)
    assert "with a tool" in job_line(jobs["farmer"], "Farm", rules)
    assert "wood left in the forest" in job_line(jobs["lumberjack"], "Forest", rules)
    assert "2 wood into 1 tool" in job_line(jobs["toolmaker"], "Workshop", rules)
```

- [ ] **Step 2:** Run `uv run pytest tests/test_village_jobs.py -v`. Expected: FAIL (`Job` not defined).
- [ ] **Step 3:** Implement the model changes, then the engine, observation, orchestrator, relationships, policy and prompts changes listed above. `grep -rn "WORKPLACE\|PRODUCT\|\"farmer\"\|\"lumberjack\"\|\"toolmaker\"" src/civilization/village` must return only `default_jobs` and the TOML files. The system prompt's tool line lists the jobs with `tool_helps` instead of "farm and forest work".
- [ ] **Step 4:** Run `uv run pytest -q && uv run ruff check .`. Expected: all pass, **including the unchanged golden test**, lint clean.
- [ ] **Step 5:** Commit: `M4: jobs defined in the village file`.

---

### Task 3: The five-citizen village

**Files:**
- Modify: `src/civilization/village/default_village.toml`
- Modify: `src/civilization/village/factory.py`, `src/civilization/village/runner.py`, `src/civilization/village/api.py`, `src/civilization/cli.py`
- Test: `tests/test_village_five.py`

**Interfaces:**
- Consumes: Task 2's `Job`, `[jobs]` table; Task 1's `load_village`, `default_engine(village)`.
- Produces: `build_village(policy: str = "mock", village: str | Path | Village | None = None, background_decisions: bool = True) -> tuple[VillageEngine, CallBudget | None]`.
- Produces: engine factories are `Callable[[Village | None], VillageEngine]`; `VillageRunner.load(data)` builds the fresh engine with `engine_factory(Village.model_validate(data["village"]))`; `reset()` still calls `engine_factory(None)`.
- Produces: CLI `civilization village --village NAME_OR_PATH` (default `default`), passed to `build_village` for serving, `--ticks` and `--load`.

Village file contents:
- Explicit `[jobs.farmer]`, `[jobs.lumberjack]`, `[jobs.toolmaker]` equal to `default_jobs(Rules())`.
- Building `home_shared`, "Sophie and Henry's house", kind `home`, `x = 8, y = 8, w = 2, h = 2`, door `[8, 8]` (move it if the reachability test fails; any free bottom-row spot is fine).
- Sophie: farmer, home `home_shared`, colour `#9b5de5`, personality "Curious, creative, always looking for better methods", long-term goal "Discover more efficient ways of working and share what works.", current goal "Learn how the farm and the village trade work.", inventory `{food = 3, tools = 1}`, traits generosity 0.55, sociability 0.6, ambition 0.5, risk_tolerance 0.6, curiosity 0.9.
- Henry: lumberjack, home `home_shared`, colour `#f4a259`, personality "Cautious, hard-working, loyal", long-term goal "Keep my household secure and stand by those who treat me fairly.", current goal "Gather wood and keep a small reserve.", inventory `{food = 3, wood = 1}`, traits generosity 0.5, sociability 0.4, ambition 0.4, risk_tolerance 0.25, curiosity 0.35.

- [ ] **Step 1: Write the failing tests** in `tests/test_village_five.py`:

```python
def test_default_village_has_five_citizens():
    v = load_village()
    assert {c.name: c.occupation for c in v.citizens.values()} == {
        "Emma": "farmer", "Arthur": "lumberjack", "Oliver": "toolmaker",
        "Sophie": "farmer", "Henry": "lumberjack"}
    assert v.citizens["sophie"].home == v.citizens["henry"].home == "home_shared"
    assert len({c.color for c in v.citizens.values()}) == 5
    assert v.jobs == default_jobs(v.rules)

def test_every_building_is_reachable_from_every_home_in_the_default_village(): ...
    # same check as tests/test_village.py, on load_village()

def test_two_lumberjacks_never_overdraw_the_forest():
    # default village, Scripted policies: arthur and henry both at the forest door, both Work
    # on the same tick, woodlot_stock set to 4 first. After completion: stock == 0,
    # arthur.wood + henry.wood gained == 4, nobody negative.

def test_old_three_citizen_save_loads_on_the_five_citizen_server(tmp_path):
    old = default_engine(load_village("three_citizens")); old.run(50)
    write_save(tmp_path, "old", engine_state(old))      # use the real saves.py helper
    with TestClient(create_village_app(default_engine, saves_dir=tmp_path)) as client:
        assert len(client.get("/api/snapshot").json()["citizens"]) == 5
        assert client.post("/api/load", json={"name": "old"}).status_code == 200
        snap = client.get("/api/snapshot").json()
        assert {c["id"] for c in snap["citizens"]} == {"emma", "arthur", "oliver"}
        assert snap["tick"] == 50

def test_cli_village_option(capsys):
    main(["village", "--village", "three_citizens", "--ticks", "5"])
    assert "Sophie" not in capsys.readouterr().out
```

(Use the real names for the snapshot and save helpers in `api.py`/`saves.py`.)
- [ ] **Step 2:** Run `uv run pytest tests/test_village_five.py -v`. Expected: FAIL (one roster mismatch, load refused).
- [ ] **Step 3:** Edit the village file; implement `build_village(village=…)`, the factory signature, `VillageRunner.load` building from the save's village, and `--village`.
- [ ] **Step 4:** Run `uv run pytest -q && uv run ruff check .`. Expected: all pass, lint clean.
- [ ] **Step 5:** Commit: `M4: Sophie and Henry join the default village`.

---

### Task 4: Mock policy chooses among several makers

**Files:**
- Modify: `src/civilization/village/policy.py` (`_seek_trade`, new `_choose_partner`)
- Test: `tests/test_village_five.py`

**Interfaces:**
- Consumes: Task 2's `Observation.jobs`, product-based `_want`.
- Produces: `RoutinePolicy._choose_partner(self, obs: Observation, item: str) -> PublicCitizen | None`.

Rule, in order: candidates = other citizens whose job's product is `item`. If one of them
already has a pending offer from me, choose them. Drop candidates in `skip_until_day` for
today. Prefer a candidate at my location (`location` not `None` and equal to mine). Otherwise
sort by id and start at index `obs.day % len(candidates)`. No candidates → `None`. With a
single maker this is exactly today's behaviour (the golden test proves it).

- [ ] **Step 1: Write the failing tests:**

```python
def test_partner_is_whoever_has_my_pending_offer(): ...       # pending to sophie -> sophie
def test_skipped_partner_is_passed_over(): ...                # emma skipped today -> sophie
def test_partner_at_my_location_is_preferred(): ...           # sophie at market with me -> sophie
def test_partners_rotate_by_day(): ...                        # day 0 -> emma, day 1 -> sophie
def test_no_maker_means_no_offer():
    # village without a toolmaker; a farmer who wants a tool -> decide() returns no ProposeTrade
def test_five_citizen_mock_run():
    e = default_engine(); e.run(12 * 40)
    worked = {ev.actor for ev in e.events if ev.type == "work_completed"}
    assert worked == {"emma", "arthur", "oliver", "sophie", "henry"}
    traded = {o.proposer for o in e.village.offers.values()} | {o.recipient for o in e.village.offers.values()}
    assert {"sophie", "henry"} <= traded
    assert e.village.woodlot_stock >= 0
```

(Build observations for the unit tests from a real engine's `_observe_for_decision`, then
adjust `location`/`day`/offers.)
- [ ] **Step 2:** Run them. Expected: the choice tests FAIL (always first maker).
- [ ] **Step 3:** Implement `_choose_partner` and call it from `_seek_trade`.
- [ ] **Step 4:** Run `uv run pytest -q && uv run ruff check .`. Expected: all pass, golden unchanged.
- [ ] **Step 5:** Commit: `M4: mock citizens choose among several partners`.

---

### Task 5: Scaling report

**Files:**
- Create: `src/civilization/village/report.py`
- Modify: `src/civilization/village/orchestrator.py` (only if `routine_decision` needs exporting)
- Modify: `src/civilization/cli.py` (`village-report` command)
- Test: `tests/test_village_report.py`

**Interfaces:**
- Consumes: `orchestrator.triggers`, `orchestrator.routine_decision`, `build_village`, `village_metrics`.
- Produces:

```python
class CallCounter:
    """Wraps a policy; counts calls LLM mode would make. Never changes a decision."""
    def __init__(self, inner: Policy, max_calls_per_day: int = 20) -> None
    raw_calls: int        # decisions with a trigger (or no routine to continue)
    capped_calls: int     # the same, limited to max_calls_per_day per citizen per day
    reflections: int      # reflect() calls passed through
    decisions: int
    def decide(self, obs: Observation) -> Decision          # inner.decide(obs) unchanged
    def reflect(self, ctx: ReflectionContext) -> list[BeliefDraft]
    def state(self) -> dict / def load_state(self, data: dict) -> None   # delegate to inner

@dataclass
class ScalingRow:
    village: str; citizens: int; days: int; ticks: int; policy: str
    decisions: int; llm_calls: int; llm_calls_capped: int; reflections: int
    mean_tick_ms: float; max_tick_ms: float
    offers: dict[str, int]; gifts: int; hungry_days: int; forest: int
    inventories: dict[str, dict[str, int]]

def run_scaling(village: str, days: int, policy: str = "mock") -> ScalingRow
def format_report(rows: list[ScalingRow]) -> str
```

The counter mirrors `TriggeredPolicy.decide`: a call happens unless `triggers(prev, last,
obs)` is empty and `routine_decision(last, obs)` is not `None`; `prev`/`last` are the
observation and the **inner** decision. `llm_calls = raw_calls + reflections`. In `llm` mode
`run_scaling` uses `build_village("llm", village, background_decisions=False)`, stops when
the budget is spent, and reports `budget` usage as `llm_calls` (tokens are out of scope for
this step). Time per tick is `time.perf_counter()` around `engine.step()`.
CLI: `civilization village-report --villages three_citizens,default --days 12 [--policy mock|llm]`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_counter_never_changes_decisions():
    plain = default_engine(load_village("three_citizens")); plain.run(200)
    counted = counted_engine("three_citizens"); counted.run(200)   # helper wrapping RoutinePolicy
    assert golden_digest(counted) == golden_digest(plain)

def test_counter_counts_first_decisions_and_respects_the_cap():
    row = run_scaling("three_citizens", days=2)
    assert row.llm_calls_capped <= row.llm_calls - row.reflections
    assert row.llm_calls - row.reflections >= 3            # every citizen's first decision
    assert row.reflections == 3 * 2

def test_report_has_a_row_per_village():
    rows = [run_scaling("three_citizens", 1), run_scaling("default", 1)]
    assert [r.citizens for r in rows] == [3, 5]
    text = format_report(rows)
    assert "three_citizens" in text and "default" in text

def test_unknown_village_is_a_clear_error():
    with pytest.raises(FileNotFoundError, match="nowhere"):
        run_scaling("nowhere", 1)
```

- [ ] **Step 2:** Run `uv run pytest tests/test_village_report.py -v`. Expected: FAIL (no module).
- [ ] **Step 3:** Implement `report.py` and the CLI command.
- [ ] **Step 4:** Run `uv run pytest -q && uv run ruff check .`. Expected: all pass.
- [ ] **Step 5:** Commit: `M4: scaling report for 3 versus 5 citizens`.

---

### Task 6: Figures by job, page check with five citizens, results recorded

**Files:**
- Modify: `src/civilization/village/metrics.py` (`by_job`)
- Modify: `src/civilization/village/static/app.js` / `index.html` (by-job table, plus what the check finds)
- Modify: `docs/progress.md`, `README.md` (run commands)
- Test: `tests/test_village_five.py`

**Interfaces:**
- Produces: `village_metrics(engine)["by_job"]: dict[str, dict[str, int]]`, per job name: `citizens`, `food`, `wood`, `tools` (summed current inventories), `hungry_days` (summed, same definition as the existing per-citizen hungry days).

- [ ] **Step 0a: Write the failing test** `test_figures_by_job`: run `default_engine()` 2 days; `by_job["farmer"]["citizens"] == 2`, `by_job["toolmaker"]["citizens"] == 1`, and `by_job["farmer"]["food"] == emma.food + sophie.food`. Run it: FAIL (`KeyError: 'by_job'`).
- [ ] **Step 0b:** Implement `by_job`; add a "By job" table to the figures panel. Run the test: PASS.
- [ ] **Step 1:** Run `uv run civilization village-report --villages three_citizens,default --days 12` and keep the output.
- [ ] **Step 2:** Start the page on a free port with the default village, play to day 2 at speed 8, and check in the browser pane: 5 citizens in the list, Sophie and Henry's house labelled, two workers at the farm and forest both visible and clickable, figures panel rows fit, inspector works for Sophie and Henry, save → start over → load works, and loading `saves/before-demo.json` shows its 3 citizens. Fix anything that doesn't; screenshot before and after.
- [ ] **Step 3:** Add "Spec Milestone 4, step 1" to `docs/progress.md`: run commands, a table of what was built and where, the report table, what the 5-citizen run shows (forest, hunger, trades), "Not verified" (no live LLM run; page checked by hand), assumptions to confirm (house spot, Sophie/Henry start inventories and traits, partner-choice rule, counter mirrors the orchestrator), and the next step (contracts). Add `--village` and `village-report` to `README.md`.
- [ ] **Step 4:** Run `uv run pytest -q && uv run ruff check .`. Expected: all pass.
- [ ] **Step 5:** Commit: `Docs: spec milestone 4 step 1 progress and scaling results`.
