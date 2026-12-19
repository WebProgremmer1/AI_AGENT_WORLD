# Spec Milestone 4, step 1: five citizens and jobs from the village file

Approved 2026-12-18. Source: `CIVILIZATION_SPEC.md` §4, §7, §15 (Milestone 4).

## Intent

Milestone 4 grows the village. Before deeper systems (contracts, training, shared-resource
rules, governance), first check that the barter economy holds up with more people, and how
the number of model calls grows with population. This step goes from 3 citizens to 5.

Milestone 4 as a whole is several projects, done in this order, each designed separately:

1. **Five citizens** (this document).
2. Contracts: promises, delayed delivery and debts as explicit agreements (spec §11).
3. Relationship network view, branching saves and comparison of experiments (spec §12, §15).
4. 10–20 citizens on a bigger map, job training/changes and shared-resource management.

Culture and governance wait until those work (spec §15, §17).

## Goals

- Jobs (farmer, lumberjack, toolmaker) are defined in the village file, not in engine code
  (spec §15: "keep expansion configuration-driven").
- Two new citizens:
  - **Sophie**: curious, creative, wants to discover more efficient methods (spec §4). A
    **farmer**.
  - **Henry**: a new profile (cautious, hard-working, loyal). A **lumberjack**.
- They share one new house.
- Two lumberjacks draw from one forest that regrows only 3 wood a day, a natural first test of
  a shared resource, without adding any new rule for it.
- A **scaling report**: 3 versus 5 citizens over the same number of days, measuring the calls
  the LLM mode would make, decisions, time per tick, trades and hungry days. It runs free in
  mock mode now and with Claude once credentials exist.

## Non-goals

- No new job types, no builder/merchant, no structures.
- No job changes or training.
- No rules about sharing the forest (quotas, ownership). Scarcity is left to play out.
- No bigger map and no 10–20 citizens (step 4).
- No contracts (step 2).

## Anti-goals

- Hardcoding the new citizens' behaviour or a storyline for them (spec §15).
- Binding job to personality: Sophie's curiosity must not change how her job works.
- Changing what the existing three-citizen village does. Its runs, tests and saves must give
  the same results as before.

## Approaches considered

For the new citizens' jobs:

| Option | Trade-off |
|---|---|
| **Second farmer + second lumberjack (picked)** | No new rules, just more people. Forest competition appears on its own. Doesn't add anything for Sophie's "better methods" yet. |
| Sophie as a builder | New and fitting, but needs a whole structures system first. |
| Sophie as a merchant | No production; in mock mode her trading would be entirely scripted, so it would show little. |

The user picked the first option.

For where job rules live: keep the per-job `if` branches in the engine and add none (can't
add jobs without code), or a job table in the village file read by one generic work routine
(picked: every later step needs it).

## Design

### Jobs in the village file

A `[jobs.<name>]` table per job:

| Field | Meaning | farmer | lumberjack | toolmaker |
|---|---|---|---|---|
| `workplace` | building id where the work happens | `farm` | `forest` | `workshop` |
| `product` | item produced | `food` | `wood` | `tools` |
| `amount` | base output per work action | 3 | 3 | 1 |
| `inputs` | items consumed per work action | – | – | `{wood = 2}` |
| `tool_helps` | a tool adds `rules.tool_bonus` | true | true | false |
| `hunger_halves` | hunger ≥ 50 halves output | true | true | false |
| `draws_from_forest` | output is capped by, and taken from, the forest stock | false | true | false |

- Environmental food multipliers apply to jobs whose product is `food`; the wood shortage
  works through the forest stock as now.
- `Citizen.occupation` becomes any job name defined in the file; loading fails with a clear
  message for an unknown job, a workplace that isn't a building, or an unknown item.
- The engine's work validation, completion and missing-input checks, the prompt's job line,
  the mock policy's "who makes X", relationships' "own product" respect rule and the
  orchestrator's "still at my workplace" check all read the job table.
- If the village file has no `[jobs]`, the three default jobs are used, built from the
  existing `Rules` numbers (`farm_yield`, `wood_yield`, `tool_wood_cost`). Existing saves
  (which don't contain jobs) load and continue exactly as before.

### Villages

- `default_village.toml` gains the job table, Sophie, Henry and a shared house
  (`home_shared`, "Sophie and Henry's house") in free space on the bottom row, reachable from
  the paths.
- The current three-citizen village is kept as `three_citizens.toml` for comparison.
- `civilization village --village <file>` picks a village file (a path, or the name of a
  bundled one).
- Citizen colours: Sophie and Henry get colours distinct from the other three.

### Mock policy

The mock policy currently finds "the farmer" as the first citizen with that job. With two of
a job it picks among them: skip anyone who has had two of my offers expire today (existing
rule), then prefer someone at the same place as me, then go by a daily rotation so neither
partner is always first. Still needs and job only, never personality (spec §2 rule 5).

### Scaling report

`civilization village-report --villages three_citizens,default --days 12` runs each village
in mock mode, with no page, and prints one row per village:

- citizens, days, ticks
- decisions taken by policies
- **calls the LLM mode would make**: a counting wrapper applies the orchestrator's trigger
  rules to every decision and counts how many would reach the model, with and without the
  per-citizen daily cap, plus one reflection call per citizen per day. It never changes the
  mock decisions, so trades and hunger match a normal mock run.
- mean and slowest time per tick (ms)
- trades accepted / rejected / countered / expired, gifts
- hungry citizen-days, end-of-run forest stock, each citizen's food/wood/tools at the end

`--policy llm` runs the same with Claude, stops at the village-wide call cap and reports actual
calls (token counts are left for a later step). Results go into `docs/progress.md`.

### Page

The figures panel gains a "By job" table: citizens, current food/wood/tools and hungry days
summed per job. The page already lists any number of citizens and spreads crowded ones on a
tile. Check with 5:
the citizen list fits, the figures panel's per-citizen rows fit, and two workers at one door are
both visible and clickable. Fix what doesn't.

## Constraints

- Spec §2: engine owns state, actions validated, mock policy is scaffolding.
- Existing 264 tests keep passing unchanged except where they name job internals that moved.
- No new dependencies.

## Left to the builder

- The exact house tile and Henry's colour and trait numbers (Sophie: high curiosity).
- How the counting wrapper is plugged in (it must not alter decisions).
- Starting inventories for Sophie and Henry: same as the other farmer and lumberjack, unless
  the run shows that breaks the economy at day 1. Report what was chosen.
- What goes into "Assumptions to confirm" in `docs/progress.md`.
