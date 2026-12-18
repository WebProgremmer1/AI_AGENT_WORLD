# Architecture

> Status: **Draft v0.1**. This describes the target shape. Modules are added only when a milestone needs them.

## Core idea: the LLM proposes, the engine disposes

The most important decision in this project is a hard boundary between **reasoning** and **simulation**:

- The **simulation engine** owns the world state. It is plain, deterministic Python and is the only code allowed to change state.
- The **agent mind** (LLM-backed) only *reads* an observation and *returns a proposed action*.
- Every proposal is treated as **untrusted input**: it is parsed into a typed model, validated against the world rules, and only then applied.

Why this matters:
- **Safety and correctness:** an LLM can hallucinate items, locations or agents. Validation means a hallucination becomes a rejected action, not corrupted state.
- **Testability:** the engine can be tested with scripted agents and no LLM at all.
- **Replaceability:** swapping the LLM, the prompt or the whole reasoning strategy doesn't touch the simulation rules.

## The agent loop (one turn)

```
          ┌──────────────── Simulation engine (owns state) ────────────────┐
          │                                                                │
 world ──►│ 1. build_observation(agent)  ──►  Observation (read-only view) │
 state    │                                         │                      │
          └─────────────────────────────────────────┼──────────────────────┘
                                                    ▼
          ┌──────────────── Agent mind (no state access) ──────────────────┐
          │ 2. build prompt (persona + goals + memories + observation)     │
          │ 3. LLMClient.complete(...)          ──►  raw response          │
          │ 4. parse into ActionProposal (Pydantic), retry if malformed    │
          └─────────────────────────────────────────┬──────────────────────┘
                                                    ▼
          ┌──────────────── Simulation engine ─────────────────────────────┐
          │ 5. validate(proposal, world)  ── invalid ──► Rejected event    │
          │ 6. apply(action)  ──►  state change + Events                   │
          │ 7. events become memories for the agents who perceived them    │
          └────────────────────────────────────────────────────────────────┘
```

A **tick** has two halves:

1. **Decide:** steps 1–4 run for **every agent against the same frozen snapshot** of the world. These calls are independent, so they can later run concurrently.
2. **Resolve:** steps 5–7 run for all proposals together, using the rules below. After that come world updates such as need decay and resource regeneration.

## Simultaneous resolution

Because everyone acts "at once", two actions can clash. The engine resolves proposals in **fixed phases**, so the outcome never depends on whose LLM call returned first:

| Phase | Actions | Conflict rule |
|---|---|---|
| 1. Self | `consume`, `rest`, `wait` | Only touch the agent's own state, so no conflicts |
| 2. Gather | `gather` | If demand exceeds the supply at a location, units are handed out one at a time in a seeded random order. Agents who get nothing receive a rejection with "resource ran out" |
| 3. Trade | `respond_trade`, then `offer_trade` | Responses refer only to offers made in **earlier** ticks. They are re-checked against current inventories and locations, and executed atomically. New offers become pending and are visible next tick |
| 4. Talk | `say` | Requires both agents at the same location *before* movement. Delivered next tick |
| 5. Move | `move` | Applied last, so the agent's other interactions this tick happen where it started |

Each phase validates against the state *as it stands after the previous phases*. That is how an action that looked valid in the snapshot can still be rejected (FR-T3).

**Why phases instead of "first come, first served":** the result depends only on the proposals and the seed, never on timing. Runs are reproducible, and resolution can be tested with plain lists of proposals.

## Planned modules (`src/civilization/`)

| Module | Responsibility | Depends on |
|---|---|---|
| `world.py` | Pydantic models for world state: `World`, `Location`, `AgentState`, `Inventory`, `Relationship` | nothing |
| `actions.py` | Action schemas (a discriminated union of `Move`, `Say`, `OfferTrade` …), validation rules and appliers | `world` |
| `events.py` | `Event` model and event log | `world` |
| `observation.py` | `Observation`: the copied, read-only view an agent gets on its turn | `world`, `events` |
| `engine.py` | Tick loop (decide/resolve), phased conflict resolution, observation building, world updates | `world`, `actions`, `events` |
| `minds.py` | The `Mind` protocol (`decide(observation) -> ActionProposal`). Implementations: `ScriptedMind`, `LLMMind` | `actions`, `llm`, `memory` |
| `memory/` *(M3+)* | Per-agent memory stream; later retrieval and reflection | `events` |
| `llm/` | The `LLMClient` protocol, `AnthropicClient`, `FakeLLMClient`, usage tracking | nothing |
| `config.py` *(M2)* | Settings read from the environment (model name, budgets, seed) | nothing |
| `scenario.py` | The default town and residents | `world`, `minds` |
| `cli.py` | Run a simulation and print the timeline | everything |
| `persistence/` *(later)* | SQLite storage for snapshots and events | `world`, `events` |
| `api/` *(later)* | FastAPI app | `engine`, `persistence` |

Dependencies point **one way**: `world` ← `actions` ← `engine`, and `minds` never imports `engine`. A module is a single file until it outgrows one. The engine depends on the `Mind` *protocol*, not on any LLM code.

## Key interfaces (sketch)

```python
class LLMClient(Protocol):
    def complete(
        self, system: str, messages: list[Message], tools: list[ToolSpec] | None
    ) -> LLMResponse: ...


class Mind(Protocol):
    def decide(self, observation: Observation) -> ActionProposal: ...
```

- `LLMClient` keeps the provider replaceable (FR-L1). The Anthropic SDK is imported **only** in `llm/anthropic_client.py`.
- `Mind` lets scripted agents and LLM agents live side by side. This is useful for testing and for cheap background characters.

## Getting structured actions from the LLM

The LLM must return an action that maps onto our Pydantic schemas. Options to evaluate in Milestone 2 (check the current Anthropic API docs first):

1. **Tool use:** each action is a tool, and the model "calls" one. Its JSON input is validated by Pydantic.
2. **Structured output / JSON mode:** a single response schema.
3. **Plain JSON in text:** parse it ourselves. This is the most fragile option, but the most educational to start with.

Whichever we choose, step 4 still validates the result. Schema compliance does not guarantee the action is legal in the world.

## State and determinism

- All randomness goes through one seeded `random.Random` owned by the engine.
- With `FakeLLMClient`, a run is fully reproducible, which makes engine bugs debuggable.
- State is in memory for now. SQLite arrives in Milestone 6 as an *event log plus periodic snapshots*, not an ORM-heavy schema.

## Cost and scaling notes

- Every LLM call is recorded with input/output tokens so cost per tick is visible.
- Hard budgets (max ticks, max calls) stop runaway loops.
- For 10–20 agents: run independent agent decisions concurrently (`asyncio`), use prompt caching for the stable persona and rules part of the prompt, and keep observations short.

## Decisions log

| # | Decision | Reason |
|---|---|---|
| 1 | No agent frameworks | Learning goal: understand the loop, prompts and parsing directly |
| 2 | Engine is the only writer of state | Correctness, testability, safety against hallucinated actions |
| 3 | Simultaneous turns: decide from one snapshot, resolve in fixed phases | More realistic, makes concurrent LLM calls natural, and stays deterministic thanks to phases plus a seed |
| 6 | Barter-only economy | Simpler model. Value emerges from needs and scarcity |
| 7 | One `say` per turn, delivered next tick | Keeps the tick model uniform. Conversations unfold across ticks |
| 4 | `src/` layout, single package `civilization` | Standard and import-safe. Easy to split later |
| 5 | Runtime deps added only when a milestone needs them | "Avoid unnecessary dependencies" |
