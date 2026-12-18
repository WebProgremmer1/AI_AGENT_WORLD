# Functional Requirements

> Status: **Draft v0.1**. Open questions are listed at the end and should be settled before Milestone 1.

## 1. World

- **FR-W1** The world is a small town made of named **locations** (e.g. home, farm, well, market, tavern) connected by paths.
- **FR-W2** Time advances in discrete **ticks**. A configurable number of ticks makes up one in-world day.
- **FR-W3** Locations can hold **resources** (e.g. food at the farm, water at the well) that regenerate over time.
- **FR-W4** The full world state can be serialised to JSON (for debugging, snapshots and tests).
- **FR-W5** A simulation run is reproducible given the same seed and the same (mocked) LLM responses.

## 2. Agents

- **FR-A1** Each agent has: id, name, **personality** (short trait description), **goals** (one long-term goal plus short-term goals), current location, **inventory** and **needs** (e.g. hunger, energy).
- **FR-A2** Each agent has a **memory** of things it observed, did, said and heard.
- **FR-A3** Each agent keeps **relationships** with other agents: a score from -100 to 100 plus short notes.
- **FR-A4** The first runs use 3 agents. The design must work with 10–20 agents without restructuring.

## 3. Perception

- **FR-P1** On its turn an agent receives an **observation** containing only what it could plausibly know: its own state, its location, the agents and resources at that location, and recent messages addressed to it.
- **FR-P2** Agents cannot see other agents' private state (inventory, goals, memories) unless it is revealed through interaction.

## 4. Actions

Each turn an agent proposes exactly one action:

| Action | Effect |
|---|---|
| `move(to_location)` | Move to an adjacent location |
| `gather(resource)` | Take an available resource at the current location |
| `consume(item)` | Use an item from inventory to satisfy a need |
| `rest()` | Recover energy |
| `say(to_agent, message)` | Send a message to an agent at the same location |
| `offer_trade(to_agent, give, want)` | Propose an exchange of items |
| `respond_trade(offer_id, accept)` | Accept or reject a pending offer |
| `wait()` | Do nothing this turn |

- **FR-X1** Every proposed action is **validated** by the simulation engine before it is applied (correct schema, existing target, enough resources, adjacency and so on).
- **FR-X2** Invalid actions are rejected without changing state. The rejection reason is recorded as an event and shown to the agent on its next turn.
- **FR-X3** Trades are atomic: both sides' inventories change together or not at all.

## 5. Events and observability

- **FR-E1** Every state change produces an **event** (who, what, when, where, outcome).
- **FR-E2** The event log can be printed as a readable timeline from the command line.
- **FR-E3** The prompt sent to the LLM, its raw response and the parsed action can be inspected for every agent turn.

## 6. LLM integration

- **FR-L1** Agent reasoning calls an LLM through a provider-neutral interface. Anthropic is the first implementation.
- **FR-L2** A fake/scripted LLM implementation exists for tests and offline runs.
- **FR-L3** The API key is read from the environment (`ANTHROPIC_API_KEY`) and is never hardcoded.
- **FR-L4** Each run has a configurable **budget**: a maximum number of ticks and a maximum number of LLM calls.
- **FR-L5** Malformed LLM output is retried a bounded number of times, then the agent falls back to `wait()`.

## 7. Later (not in the first milestones)

- Persistence of runs in SQLite (snapshots plus the event log).
- A FastAPI service to start, step and inspect simulations.
- A React + TypeScript + Phaser.js visual frontend.
- Memory retrieval, reflection and daily planning.

## Non-functional requirements

- **NFR-1 Testability:** unit tests never call a real LLM.
- **NFR-2 Separation:** agent reasoning code never mutates world state directly.
- **NFR-3 Transparency:** no agent frameworks. The agent loop, prompts and parsing are plain, readable code.
- **NFR-4 Cost awareness:** token usage is logged per call and per run.

## Decisions (settled 2026-12-18)

1. **Economy: barter only.** There is no currency. Value comes from what agents need and what they hold.
2. **Needs: hunger and energy** are the initial drivers of behaviour.
3. **Turn order: simultaneous.** In each tick, every agent decides from the same snapshot of the world, and the engine then resolves all actions together using fixed conflict rules (see `architecture.md`, "Simultaneous resolution").
4. **Conversations: one `say` per agent per turn.** A message is delivered to the recipient's observation on the next tick.

## Consequences for requirements

- **FR-T1** All agents in a tick observe the same pre-tick state. No agent sees another agent's action from the same tick.
- **FR-T2** Conflicting actions (for example two agents gathering the last unit of food) are resolved by documented rules with a seeded RNG, so runs stay reproducible.
- **FR-T3** An action can be valid when it is proposed and invalid once it is resolved (for example a trade partner who moved away). It is then rejected with a reason, just like any invalid action.
