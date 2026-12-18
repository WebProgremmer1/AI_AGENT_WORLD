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

## Next: spec Milestone 3
Short-term, episodic and semantic memory with source IDs and bounded retrieval; reflection.
Directional trust, affinity and respect with event provenance and no double counting.
Player-triggered drought, harvest and wood-shortage events from the experiment panel. Metrics
(trade counts by status, realised barter ratios). Save and load.
