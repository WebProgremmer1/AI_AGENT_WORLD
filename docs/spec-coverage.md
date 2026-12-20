# Coverage of CIVILIZATION_SPEC.md

> **Note:** this page covers the older text engine. The new 2D village (`src/civilization/village/`)
> now implements spec milestones 1–3, including §8 relationships, §9 memory, §10 events, §12
> metrics and §13 save/load: see `docs/progress.md`.

> Checked 2026-12-18 against branch `emergence-baseline`.
> ✅ done · 🟡 partly done / done differently · ❌ missing

## Summary

The current code is a **headless** simulation engine: CLI and HTTP API only, with no 2D game.
It follows the spec's core rules (the engine owns state, actions are validated, barter only,
LLM behind an adapter, mock policy for tests, memory, reflection, relationships, weather).
But it was built from the earlier, shorter CLAUDE.md, so several concrete requirements in the
spec are missing or modelled differently. The biggest gaps:

1. **No 2D frontend** (the spec's first user-facing deliverable).
2. **The player can't trigger events.** Weather is rolled at random each day, and there's no
   experiment panel, pause, speed control or save/load endpoint.
3. **The economy is different.** Food, water and wood plus recipes, instead of food, wood and
   tools with durability. There are no occupations, multi-tick work or daily consumption.
4. **The trade lifecycle is thinner.** There's no counter, cancel or reject-as-its-own-action,
   and messages work only face to face (the spec wants village-wide messages).
5. **Relationships and memory are simpler.** One score instead of trust, affinity and respect.
   Memories have no source event IDs or provenance, and LLM memories aren't saved.
6. **No current-goal mechanism.** Agents have a fixed goal plus a daily plan, but can't
   change their current goal through the decision contract.

## Section by section

### §2 Engineering rules
| # | Rule | Status |
|---|---|---|
| 1 | Engine owns state | ✅ |
| 2 | Agents see only local observations and their own memory | ✅ |
| 3 | Every decision is a validated structured action | ✅ |
| 4 | Talk alone doesn't move inventory | ✅ |
| 5 | Personality doesn't script outcomes | 🟡 LLM mind ✅. `HeuristicMind` (offline baseline) does use trait branches such as "generous → give". That's fine as test scaffolding, but it isn't the product's autonomous behaviour. |
| 6 | Bounded model calls, no per-tile calls | 🟡 There's a call budget, but the LLM is called **every tick for every agent**. There are no action queues and no "call only on meaningful triggers". |
| 7 | Record decisions, outcomes and summaries | ✅ The event log stores `thought` as the decision summary. |
| 8 | Deterministic mock for tests; replay of resolved actions | 🟡 Mock ✅. The event log can be replayed as text, but there's no re-execution of resolved actions. |
| 9 | No secrets in browser, logs or repo | ✅ |
| 10 | Small vertical slices | ✅ |

### §3 Architecture components
| Component | Status |
|---|---|
| WorldState / AgentState / WorldEngine | ✅ `world.py`, `engine.py`, `actions.py` |
| AgentOrchestrator | 🟡 Inside `engine._decide_all`. It handles budgets and parallelism, but has no observation versioning and doesn't discard stale results. |
| AgentPolicy (LLM or mock) | ✅ `Mind` protocol: `LLMMind`, `ScriptedMind`, `HeuristicMind` |
| ActionRegistry | ✅ `actions.py` plus `agent_tools.py` |
| MemoryService | 🟡 `memory.py`, kept inside each LLM mind and not persisted |
| CommunicationService | 🟡 `say` only, same location only, no inbox |
| RelationshipService | 🟡 Rules live inside `actions.apply` |
| ExperimentService | ❌ Weather is random. There's no player-scheduled event with a duration or severity. |
| EventStore | 🟡 SQLite append-only log, but no stable event IDs or causal parent IDs |
| GameUI | ❌ |

### §4 First playable village
| Item | Status |
|---|---|
| 14×10 tile grid, BFS on tiles, blocked tiles | ❌ Locations form a graph. One move goes to a neighbouring location. |
| Emma / Arthur / Oliver roster from a config file | ❌ The demo town has Ada, Bram and Cleo, written in code. |
| Food, wood, tools + workshop | ❌ Food, water, wood. Crafting makes bread and meals, not tools. |
| Tool durability and production bonus | ❌ |
| Work takes 3 ticks; 40-tick day | ❌ Gathering takes 1 tick; a day is 24 ticks. |
| Daily consumption of 1 food; hunger ≥ 50 halves output | ❌ Satiety drops every tick; hunger doesn't affect output. |
| Energy: work costs it, rest restores it | 🟡 Energy drops every tick and moving costs extra; rest gives +20. |
| Woodlot stock 30, regrows 3 a day | 🟡 Resource nodes have caps and regrowth per tick. |
| First game screen (map, controls, inspector, feed, experiment panel) | ❌ The CLI timeline and the API's mind endpoint are the stand-ins. |

### §5 Agent state, perception and autonomy
| Item | Status |
|---|---|
| Traits on a 0–1 scale | 🟡 Personality is a word list. `HeuristicMind` turns words into 0–1 traits; the LLM sees the words. |
| Long-term goal | ✅ |
| Current goal, changeable by the agent | ❌ (a daily plan only) |
| Record of achieved or abandoned goals | ❌ |
| Occupation | ❌ (`HeuristicMind` has a workplace, but it isn't part of agent state) |
| Agents don't see others' inventories | ✅ They learn what others hold from what they see and hear. |
| Decision contract `{goal, decision_summary, action}` | 🟡 `thought` plus one action tool. There's no `goal` field. |
| Retry once on invalid output, then safe fallback | ✅ An error result goes back to the model and it retries up to `max_steps`; it falls back to Wait. |
| Per-agent and global budgets | 🟡 Global ✅, per-agent ❌ |
| LLM only on meaningful triggers | ❌ (every tick) |

### §7 Economy
| Action | Status |
|---|---|
| move_to | 🟡 One step to a neighbour. The engine doesn't walk an agent to a far destination over several ticks. |
| work (multi-tick, occupation-gated) | 🟡 `gather` and `craft`: 1 tick, anyone can do them. |
| send_message | 🟡 `say`, same location only |
| propose_trade / accept / reject | ✅ `offer_trade`, `respond_trade` (accept true or false) |
| counter_trade | ❌ |
| cancel_trade | ❌ |
| give_gift | ✅ `give` |
| consume / rest / wait | ✅ (rest and wait last one tick; no duration) |
| Multi-item offers (e.g. `gives: {wood: 5}`) | 🟡 One item type on each side |
| Atomic, conserving, no negative stock; stale or expired offers rejected | ✅ |
| Offer expiry of one day | 🟡 3-tick lifetime |
| No fixed prices or forced trades | ✅ |

### §8 Relationships
| Item | Status |
|---|---|
| Directional edges | ✅ |
| Trust, affinity and respect as separate scores | ❌ One score from -100 to 100 |
| Lawful refusal isn't treated as betrayal | 🟡 A decline costs -2 and an expired offer -1. Small, but still a penalty. |
| Only participants are affected | ✅ |
| Reason and event ID logged; no double-applying | ❌ No event IDs, so there's no protection against processing an event twice. |
| Visible in an inspector | 🟡 Through the API's world JSON |

### §9 Memory
| Item | Status |
|---|---|
| Working, episodic and semantic types | 🟡 observation, reflection, plan |
| Retrieval bounded by recency, salience and relevance | ✅ |
| Daily reflection into beliefs | ✅ (not checked against the observations it cites) |
| Source event IDs, provenance, confidence, tags, participants | ❌ |
| Memories survive save and restart | ❌ |
| Two agents remember the same event differently | ✅ (first-person wording, local perception) |

### §10 Environmental events
| Item | Status |
|---|---|
| Event record (start, duration, parameters, description) | 🟡 A daily condition with modifiers; one day long, not configurable |
| Drought, abundant harvest | ✅ (random) |
| Wood shortage | ❌ |
| Winter, storm | ✅ cold snap, storm (blocked locations) |
| Player triggers an event with severity and duration | ❌ |
| Modifiers derived from the baseline, which is restored afterwards | ✅ |

### §11 Communication
| Item | Status |
|---|---|
| Message ID, sender, recipient, tick, bounded length | 🟡 Stored as an event; no message ID |
| Delivered next tick | ✅ |
| Village-wide (remote) delivery | ❌ Same location only |
| Message text treated as data, not instructions | ✅ (quoted in the turn prompt) |
| Limit on messages per day | ❌ (only one action per tick) |
| Linked counter-offers | ❌ |

### §12 Experiment Lab and metrics
| Item | Status |
|---|---|
| Experiment panel, pause, apply event, resume | ❌ |
| Trades proposed, accepted, rejected and expired | 🟡 accept, decline and offer counts. Countered and expired aren't counted separately. |
| Realized barter ratios per resource pair | ❌ |
| Gifts, relationship changes, stocks, per-day breakdown | ✅ |
| Branching from snapshots | ❌ (later in the spec) |

### §13–14 Scheduling, persistence and API
| Item | Status |
|---|---|
| Single clock; tick order | ✅ (a different order: decide all at once, then resolve in phases) |
| No deaths | ✅ |
| Pause, single-step, speed | 🟡 The API step endpoint is a single step. No play/pause loop or speed. |
| Snapshots plus append-only log | ✅ |
| Save and load a complete simulation, including memories and offers | ❌ Can't resume from a snapshot. |
| Endpoints: snapshot, citizen details, event log | ✅ |
| Endpoints: trigger event, save/load, start/pause/speed | ❌ |

### §16 Required mechanical tests
| Test | Status |
|---|---|
| Pathfinding avoids blocked tiles; unreachable fails cleanly | 🟡 Graph adjacency and storm blocking are tested; there's no tile grid. |
| Work and production rules | ✅ (for gather and craft) |
| Barter conserves items; invalid trades can't change anything | ✅ |
| Messages reach only the intended recipient; oversized ones rejected | ✅ |
| Drought changes production, then baseline returns | ✅ |
| Daily boundary runs once | 🟡 (per-tick decay; weather once a day is tested) |
| Relationship provenance; no duplicates | ❌ |
| Bounded memory context | ✅ |
| Save/load preserves everything | ❌ |
| Pause/step | 🟡 |
| Malformed LLM output can't corrupt state | ✅ |

## Decisions that differ from the spec

The spec says (§18.8) to ask when it conflicts with an approved decision. These were approved
earlier in this project and conflict with the spec:

- **Simultaneous turns** (all agents decide, then phased resolution) vs the spec's
  "sequential, rotating order, revalidate against the latest state". Both meet the spec's
  intent; changing this would be a major architectural change.
- **Location graph** vs a **tile grid**.
- **Food, water, wood plus recipes** vs **food, wood, tools**.
- **An LLM decision every tick** vs **LLM calls only on meaningful triggers, with the engine
  running multi-tick routines**. The spec's version is cheaper and closer to its hybrid design.

## Suggested order to close the gaps (follows the spec's milestones)

1. **M1 of the spec:** tile grid, the three-citizen roster from config, occupations,
   food/wood/tools with durability, multi-tick work and walking, daily consumption, and a
   minimal Canvas page that polls the API (map, citizens, play/pause/step, activity feed).
2. **M2 of the spec:** an orchestrator that calls the LLM only on triggers; the decision
   contract with `goal` and `decision_summary`; village-wide messages; counter/cancel/reject;
   multi-item offers; a citizen inspector.
3. **M3 of the spec:** trust/affinity/respect with event IDs and idempotency; memory
   provenance; player-triggered drought, harvest and wood-shortage events; barter-ratio
   metrics; full save/load.
