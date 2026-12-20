# Architecture

> Status: **v0.7**, matching the code after milestones M1–M7 (M8, the visual frontend, is not built yet).

## Core idea: the LLM proposes, the engine disposes

The key decision in this project is a hard boundary between **reasoning** and **simulation**:

- The **simulation engine** owns the world state. It is plain, deterministic Python and is the only code allowed to change state.
- A **mind** (rule-based or LLM-backed) only *reads* an observation and *returns a proposed action*.
- Every proposal is **untrusted input**. It passes two gates: Pydantic parses the tool call into a typed action (schema), then the engine's `validate` checks it against the world rules (legality). Only then is it applied.

Why this matters:
- **Correctness and safety:** an LLM can hallucinate items, places or people. That produces a rejected action with a reason, not corrupted state.
- **Testability:** the engine is tested with scripted minds, and LLM minds with a fake client. No test touches the network.
- **Replaceability:** the LLM provider, the prompts or the whole reasoning strategy can change without touching the simulation rules.

## One tick

```
 ┌──────────────────────── Simulation.step() ────────────────────────┐
 │ 0. Morning? roll today's weather (seeded), announce it            │
 │ 1. DECIDE  – build an Observation (deep copy) for every agent     │
 │             from the SAME pre-tick state; call mind.decide() for  │
 │             all of them (optionally in a thread pool)             │
 │ 2. RESOLVE – validate + apply proposals in fixed phases:          │
 │             self → gather → respond → give → offer → talk → move  │
 │             (seeded shuffle inside a phase settles conflicts)     │
 │ 3. UPDATE  – needs decay, offers expire, resources regrow         │
 │ 4. Events from this tick become next tick's perceptions           │
 └───────────────────────────────────────────────────────────────────┘
```

**Why phases instead of first-come-first-served:** the outcome depends only on the proposals and the seed, never on which LLM call returned first. Runs with a fake LLM are fully reproducible, and conflicts like two agents taking the last food are settled fairly. Movement goes last so agents interact where they started the tick. Trade answers go before new offers, and an offer can only be answered from the next tick on, so nobody reacts to something they could not have seen.

## Inside an LLM mind (`llm_mind.py`)

```
decide(observation)
 ├─ first turn of a day?  → reflect on yesterday (LLM, text) → insights into memory
 │                          → plan today (LLM, text)          → plan shown every turn
 ├─ bring to mind: recent memories + retrieve(older, situation keywords)
 ├─ store this tick's perceptions as first-person memories
 └─ tool loop (≤ max_steps calls)
      model → tool calls
        action tool (move, gather, say, offer_trade…) → parse → return Action
        recall(query)  → search memory → tool_result back to the model → loop
        nothing/invalid → nudge or is_error tool_result → loop
      budget spent / refusal / transient error → Wait
```

Concepts this demonstrates:

| Concept | Where |
|---|---|
| **Tool calling**: actions as strict JSON-schema tools; one call ends the turn | `agent_tools.py`, `llm_mind._tool_loop` |
| **Agent loop**: an info tool (`recall`) feeds its result back before acting | `llm_mind._tool_loop`, `_recall` |
| **Output validation**: schema (Pydantic) plus world rules (engine) | `agent_tools.parse_action_call`, `actions.validate` |
| **Memory stream**: first-person events with rule-based importance | `memory.py` |
| **Retrieval**: recency + importance + relevance (Generative Agents style) | `memory.retrieve` |
| **Reflection**: each day's memories condensed into lasting insights | `LLMMind._reflect`, `prompts.reflection_prompt` |
| **Planning**: a daily plan conditions every decision | `LLMMind._new_day`, `prompts.plan_prompt` |
| **Orchestration**: simultaneous decisions, thread pool, shared call budget | `engine._decide_all`, `llm/budget.py` |
| **Provider independence**: neutral message/tool types plus one adapter | `llm/types.py`, `llm/anthropic_client.py` |

Each decision is a *fresh, short conversation*. Continuity between ticks comes from memory, not from an ever-growing chat history. This keeps the context window small and cost per tick flat, and it makes the agent's knowledge explicit and inspectable (`GET /simulations/{id}/agents/{agent}/mind`).

## Modules (`src/civilization/`)

| Module | Responsibility | Depends on |
|---|---|---|
| `world.py` | Pydantic state: locations, agents, needs, inventory, relationships, offers, rules, recipes | – |
| `climate.py` | Daily weather conditions and their effects | – |
| `actions.py` | 10 actions (discriminated union) with `validate` (pure) and `apply` (mutating), including social side effects | `world`, `climate` |
| `events.py` | `Event` record and who perceives it | – |
| `observation.py` | The read-only view a mind receives | `world`, `events` |
| `engine.py` | Tick loop, phases, perception, weather, decay, expiry, regrowth | the above, `minds` (protocol only) |
| `minds.py` | `Mind` protocol and the simple rule-based `ScriptedMind` (3-person demo town) | `actions`, `observation` |
| `heuristic_mind.py` | Personality-driven social baseline for generated towns: remembers who holds what, barters, gifts, chats | `actions`, `observation` |
| `memory.py` | Memory stream, importance, retrieval | `events` |
| `prompts.py` | System, turn, reflection and plan prompts | `observation`, `memory` |
| `agent_tools.py` | Tool schemas and tool-call → Action parsing | `actions`, `llm.types` |
| `llm_mind.py` | The LLM agent loop | `llm`, `memory`, `prompts`, `agent_tools` |
| `llm/` | `types.py` (neutral API), `anthropic_client.py` (only SDK import), `fake.py`, `budget.py` | – |
| `scenario.py`, `town.py` | The 3-person demo town; the generated 10–20 person town | `world`, `minds` |
| `metrics.py` | Emergence report: trades, pairs, gifts, messages, Gini, relationship extremes | `world`, `events` |
| `persistence.py` | SQLite event log plus daily snapshots | `world`, `events` |
| `factory.py`, `cli.py`, `api.py`, `config.py` | Entry points and settings | everything |

Dependencies point one way. `engine` knows minds only through the `Mind` protocol, and only `llm/anthropic_client.py` imports the Anthropic SDK.

## LLM settings

- Model `claude-opus-5-5`, effort `low` (per-tick decisions are small, and effort is the main cost lever). Both can be overridden with `CIV_MODEL` and `CIV_EFFORT`.
- Tools use `strict: true`. `tool_choice` stays `auto`, because forcing a tool is rejected on current models, so the prompt asks for exactly one action tool and the loop nudges if none comes.
- The system prompt is cached (`cache_control`). Everything that changes per tick, including the weather news, lives in the turn prompt.
- Server-side refusal fallbacks are on by default (`CIV_FALLBACKS=0` turns them off). A refusal or a transient error makes the agent wait. Bad credentials stop the run.
- `CIV_MAX_LLM_CALLS` is a hard cap per run, and token usage is reported at the end.

## Decisions log

| # | Decision | Reason |
|---|---|---|
| 1 | No agent frameworks | Learning goal: understand the loop, prompts and parsing directly |
| 2 | Engine is the only writer of state | Correctness, testability, safety against hallucinated actions |
| 3 | Simultaneous turns: decide from one snapshot, resolve in fixed phases | Realistic, enables parallel LLM calls, stays deterministic |
| 4 | `src/` layout, single package | Standard and import-safe |
| 5 | Dependencies added only when needed | pydantic (M1), anthropic (M2), fastapi/uvicorn (M6) |
| 6 | Barter-only economy | Value emerges from needs, recipes and scarcity |
| 7 | One `say` per turn, delivered next tick | Uniform tick model; conversations unfold across ticks |
| 8 | Actions as tools; the first valid action call ends the turn | Teaches tool calling; one action per tick by construction |
| 9 | Memories live in the mind, relationships in the world | Memory is subjective; relationship scores are rule-driven and observable |
| 10 | Keyword relevance instead of embeddings | No extra dependency; the scoring function is swappable |
| 11 | Rule-based importance scores | Saves one LLM call per event; easy to inspect |
| 12 | Weather has its own RNG | Weather doesn't change when agents act differently, so runs stay comparable |
| 13 | Event log plus snapshots in SQLite (stdlib) | Simple, inspectable, no ORM |

## Known limitations

- LLM mind state (memories, plan) is not persisted, so a recorded run can be replayed and inspected but not resumed with the same minds.
- Relevance is keyword-based, so synonyms aren't matched.
- Nobody dies. At 0 satiety an agent is "starving" and loses energy faster.
- The offline baseline (`HeuristicMind`) trades and gifts but doesn't negotiate. See `docs/emergence.md` for what it produces.
