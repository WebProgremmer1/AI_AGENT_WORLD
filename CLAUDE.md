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
