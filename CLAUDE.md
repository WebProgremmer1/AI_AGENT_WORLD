# AI Virtual Civilization

## Project
Build a virtual town with autonomous AI agents that have
individual goals, personalities, memories and resources.
Agents interact, trade, communicate and develop relationships.

## Objectives
- Understand AI agent engineering from first principles.
- Explore multi-agent systems and emergent behaviour.
- Start with 3 agents and expand to 10–20.

## Tech Stack
- Python, FastAPI, Pydantic
- Anthropic SDK
- uv for dependency management
- SQLite initially
- React, TypeScript and Phaser.js later
- Pytest and Ruff

## Architecture
- Separate agent reasoning from simulation logic.
- The simulation engine owns the world state.
- Validate LLM outputs before executing actions.
- Keep the LLM provider replaceable.
- Implement the agent loop without agent frameworks initially.
- Prefer simple, modular and testable implementations.

## Development Rules
- Use type hints and descriptive names.
- Avoid unnecessary abstractions and dependencies.
- Never hardcode credentials.
- Write tests for new functionality.
- Mock external LLM calls in unit tests.
- Do not modify unrelated files.
- Ask before making major architectural changes.

## Workflow
1. Understand the requirements.
2. Present a concise implementation plan.
3. Implement the smallest working solution.
4. Run tests and linting.
5. Summarize changes and limitations.

## Learning Requirements
- Explain important architectural decisions.
- Explain new AI engineering concepts.
- Prioritize understanding over rapid implementation.
- Do not hide fundamental mechanisms behind frameworks.

## Documentation
- docs/architecture.md — system design
- docs/roadmap.md — development milestones
- docs/requirements.md — functional requirements

## Milestone 4 handoff

Work in the isolated checkout on `spec-m4-population`. The implementation is
at `332f3fa` and the playtest improvements are at `a95bb2d`. Both commits
are local. Keep the branch separate and obtain explicit approval before
merging or pushing.

### Run and verify

Run these commands from the repository root.

```sh
# Free scripted village at http://127.0.0.1:8000
uv run civilization village --village twenty_citizens --policy mock

# Reproduce the original 12-day baseline without starting the server
uv run civilization village --village three_citizens --policy mock --ticks 480

# Verify a saved comparison branch, substituting its actual name
uv run civilization village-replay trial-event

uv run pytest -q
uv run ruff check .
```

On macOS, `./Village.command` starts the 20-person village. The bundled
villages are `three_citizens`, `default_village` (five), `ten_citizens` and
`twenty_citizens`. Preserve the exact three-person 480-tick ledger in
`tests/test_village_golden.py`. Never regenerate its expected digest to
silence a regression.

### Implemented features

- **Population and jobs.** Emma, Arthur and Oliver form the original village.
  Sophie and Henry join the five-person village. TOML files define workplaces,
  inputs, outputs and tool benefits. Larger villages add foragers, builders,
  merchants, training and career changes.
- **Economy.** Toolmakers can buy wood with spare food while retaining a meal.
  Food producers request tools only when useful. Citizens withdraw offers
  they cannot fulfill and allow suppliers time to restock after refusals.
- **Relationships and contracts.** Residents exchange goods, gifts and
  messages. Meeting replies influence travel. Agreements require acceptance
  and track advances, deadlines, deliveries and defaults. Negative trust
  discourages further advances. Trade credit uses occupations at exchange,
  so retraining cannot retroactively award respect.
- **Community.** A pantry covers meal shortages when supplies allow.
  Repeated donations establish a sharing custom. Every fourth day residents
  vote on forest limits using stock, regrowth, demand and damage. The feed
  explains votes. Builders can provide winter shelter. Volunteers can repair
  a damaged workshop. Former specialists can resume training one at a time
  after two days of stable meals, prioritizing missing occupations.
- **Experiments.** Drought, harvest, wood shortage, winter, storms, quarry
  discovery, improved tools and arrivals of farmers or merchants are available.
  The two severe drought presets start next tick or after five days.
  Comparisons report actual exposure and flag shortened events.
- **Inspection and playback.** The interface includes a directional trust
  graph, agreement ledger, decision history, job figures, food coverage and
  pantry meals. Map labels distinguish residents with shared initials.
  Invalid movement paths are rejected before replacing the live world.

Comparisons fork a save into independent scripted baseline and event runs.
Keep `saves/.parents/` with new comparisons when moving or backing up saves.
It holds compressed snapshots so later source overwrites do not break replay.
Legacy comparisons still require their unchanged named source. Preserve the
original result and save continued play under another name.

### Verification at a95bb2d

Five independent testers covered economics, agreements, experiments, the
interface and governance. The last suite passed 327 tests and Ruff. Node
is needed for the JavaScript map regression. The table summarizes scripted
12-day runs before and after the playtest changes.

| Residents | Tool crafts before → after | Last crafting tick after | Broken promises before → after | Missed meals after |
| --- | --- | --- | --- | --- |
| 3 | 17 → 17 | 462 | 0 → 0 | 0 |
| 5 | 9 → 19 | 455 | 0 → 0 | 0 |
| 10 | 4 → 18 | 473 | 4 → 1 | 0 |
| 20 | 5 → 13 | 459 | 5 → 2 | 0 |

Across ten 30-day scenarios, all workshops were repaired within 16 ticks
and every resident returned to their original occupation by day 30. All
70 forest ballots completed. Offline JavaScript checks found zero incorrect
selections in 38,420 marker clicks across 1,921 frames. The updated page
still needs a visual browser check. The sandbox blocked the second preview
server, so the earlier running demo may show older code.

### Next decisions and known limitations

1. **Visual direction remains open.** Three concepts were explored, including
   pixel art, painted storybook art and a miniature 3D village. The proposed
   combination uses painted scenery with expressive miniature characters.
   The user has not selected a direction. No redesign has been implemented.
   Evaluate readability at 20 residents, especially around the market.
   Consider animated work and conversation, thought bubbles, changing light
   and weather, a full-screen map, a contextual inspector and separate statistics.
2. **Real Claude testing is pending.** All reported runs used scripted policies
   or mocked calls. Authenticate before a paid run, verify the approximately
   $5 budget and record actual usage separately from scripted results.
3. **Stress-test recovery.** A seven-day severe drought at tick 1 caused
   64 missed meals and 124 declined agreements in the 20-person run. Starting
   at tick 201 caused no missed meals. Investigate repeated requests and
   redistribution of unused tools after retraining.
4. **Long sessions.** Full histories grow with time. Profile decisions and
   event storage before changing retention, and preserve replay correctness.
   More advanced culture and governance remain future work.

See [the experiment guide](docs/m4-expansion.md) for mechanics. The isolated
workspace also contains the [initial playtest](../village-playtest.md) and
[final retest](../village-retest.md) alongside the checkout.
