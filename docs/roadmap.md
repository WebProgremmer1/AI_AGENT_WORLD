# Roadmap

> Status: **v0.7**. M0–M7 are implemented and tested with fake LLM clients. Still to do: tuning from runs against the real API, and M8.
> Each milestone ends with something runnable, passing tests and a short summary of what was learned.

## M0: Project setup ✅
- uv project (`src/civilization`), git, Ruff, Pytest, `.env.example`, docs drafts.
- **Done when:** `uv run pytest` and `uv run ruff check .` pass.

## M1: World and deterministic engine (no LLM) ✅
- Pydantic world models: locations, agents, inventory, needs.
- Actions `move`, `gather`, `consume`, `rest`, `wait`, with validation and appliers.
- Simultaneous tick loop: all agents decide from one snapshot, then the engine resolves actions in fixed phases (seeded tie-breaking). Need decay, resource regeneration, event log.
- `ScriptedMind` agents and a CLI that prints a timeline.
- **Concepts:** simulation vs reasoning separation, actions as data, validation as a trust boundary, simultaneous-move conflict resolution.
- **Done when:** 3 scripted agents run 50 ticks reproducibly, with tests for every action rule and every conflict case (for example contested gathers).
- **Known limits:** scripted agents hoard without limit (no carrying capacity), nobody dies at 0 needs, and water and wood have no use until trading arrives.

## M2: One LLM-driven agent ✅
- `LLMClient` protocol, `AnthropicClient`, `FakeLLMClient`, token/usage logging.
- `LLMMind`: prompt construction (persona, goals, observation), structured action output, parsing, bounded retries, fallback to `wait()`.
- Inspect prompts and responses per turn (FR-E3).
- **Concepts:** the agent loop, prompt design, structured outputs / tool use, handling malformed output, cost.
- **Done when:** 1 LLM agent and 2 scripted agents survive a day. Unit tests use only the fake client.

## M3: Three LLM agents that talk ✅
- `say` action; messages appear in the recipient's observation.
- Memory stream v1: the agent sees its last N memories.
- **Concepts:** multi-agent perception, information asymmetry, short-term memory and context-window limits.
- **Done when:** 3 LLM agents hold sensible short exchanges grounded in what they saw.

## M4: Trade, resources and relationships ✅
- Barter: `offer_trade` / `respond_trade` with atomic execution. No currency.
- Relationship scores updated by interactions (successful trades, refusals, messages).
- Resource scarcity to create pressure to cooperate.
- **Concepts:** negotiation, emergent economy, relationship modelling.
- **Done when:** agents trade to satisfy needs, and relationships visibly change over a run.

## M5: Long-term memory, reflection and planning ✅
- Memory retrieval scored by recency, importance and relevance (introduce embeddings here if needed).
- Daily reflection: the agent summarises its day into higher-level insights.
- Daily plans that guide per-tick decisions.
- **Concepts:** retrieval-augmented memory, reflection, hierarchical planning (see the "Generative Agents" paper, Park et al. 2023).
- **Done when:** agents refer to past days and pursue multi-day goals.

## M6: Persistence and API ✅
- SQLite: event log plus periodic snapshots, and replay of a run.
- FastAPI: create, step, pause and inspect a simulation, and stream events.
- **Done when:** a run can be stopped, resumed and inspected over HTTP.

## M7: Scale to 10–20 agents ✅
- Concurrent agent decisions (`asyncio`), prompt caching, observation trimming.
- Cost dashboard per tick and per agent. Mixed scripted and LLM populations.
- **Concepts:** throughput vs cost, rate limits, emergent group behaviour.
- **Done when:** 15+ agents run a full day within a set budget.
- **Built:** generated towns (traits, goals, no storyline), daily weather (drought, bumper harvest, cold snap, storm), threaded decisions, emergence metrics. M7 was built before M6 because the API reuses the town generator.
- **Emergence baseline:** `HeuristicMind` (rules shaped by personality traits) produces trade networks, repeat partnerships, gift or barter economies depending on the population, friendships and weather-driven scarcity. See `docs/emergence.md`.
- **Open:** a real 15-agent LLM run to compare against the baseline and measure cost.

## M8: Visual town
- React + TypeScript + Phaser.js frontend fed by the API's event stream.
- Map, agent sprites, speech bubbles and an inspector panel (memories, relationships, last prompt).
- **Done when:** a run can be watched live in the browser.
