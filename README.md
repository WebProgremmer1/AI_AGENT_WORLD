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
something on this Mac (most likely iCloud "Desktop & Documents" syncing) marks files
inside dot-folders such as `.venv` as hidden, and Python 3.13 skips hidden `.pth`
files, which is how the editable install finds `src/`. Tests are unaffected
(`pythonpath = ["src"]` in pyproject). Fixes, from quick to permanent:

```bash
chflags -R nohidden .venv                                    # quick, may recur
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/ai-virtual-civilization"   # venv outside iCloud
```

Or move the project to a folder that is not synced (e.g. `~/Projects`).
