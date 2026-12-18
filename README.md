# AI Virtual Civilization

A virtual town of autonomous AI agents with goals, personalities, memories and resources.
See `CLAUDE.md` for project rules and `docs/` for requirements, architecture and roadmap.

## Setup

```bash
uv sync
cp .env.example .env   # add your ANTHROPIC_API_KEY
```

## Checks

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```
