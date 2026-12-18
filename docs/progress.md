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

## Next: spec Milestone 2
LLM policy adapter for the village (reusing `civilization/llm/`), called only on meaningful
triggers. Typed tools matching the actions, with strict validation. Village messages,
structured trades (propose, accept, reject, counter, cancel) with proximity checks, gifts, and
an inspector that shows decision summaries and conversations.
