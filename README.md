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

## Troubleshooting

`ModuleNotFoundError: No module named 'civilization'` when running the CLI on macOS:
the virtual environment's files got the "hidden" flag, and Python 3.13 skips hidden
`.pth` files (which is how the editable install finds `src/`). Clear the flag:

```bash
chflags -R nohidden .venv        # quick fix
rm -rf .venv && uv sync          # or rebuild the environment
```
