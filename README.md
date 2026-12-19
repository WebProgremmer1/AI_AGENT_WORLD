# AI Virtual Civilization

A virtual town of autonomous AI agents with goals, personalities, memories and resources.
See `CLAUDE.md` for project rules and `docs/` for requirements, architecture and roadmap.

## Setup

```bash
uv sync
cp .env.example .env   # add your ANTHROPIC_API_KEY
```

## Running

The 2D village (CIVILIZATION_SPEC.md, milestones 1–3):

```bash
uv run civilization village                  # then open http://127.0.0.1:8000
uv run civilization village --policy llm     # citizens decide with Claude (uses the API)
uv run civilization village --load my-save   # start from a save made in the page
```

In the page, the Experiments panel triggers droughts, harvests and wood shortages and saves or
loads the village; the inspector shows each citizen's relationships and memories.

The older text-based engine:

```bash
uv run civilization run --ticks 48 --hide-waits                 # 3 scripted agents
uv run civilization run --agents 15 --ticks 96 --hide-waits     # 15 scripted agents, weather
uv run civilization run --mind llm --ticks 6 --show-thoughts    # 3 LLM agents (uses the API)
uv run civilization run --mind llm --agents 12 --ticks 24 --parallel 6 --db runs.sqlite
uv run civilization runs --db runs.sqlite
uv run civilization replay 1 --db runs.sqlite --show-thoughts
uv run civilization serve --db runs.sqlite                      # API docs at http://127.0.0.1:8000/docs
```

LLM runs need Anthropic credentials (`ant auth login`, or set `ANTHROPIC_API_KEY` in `.env`).
They cost money: every agent makes at least one call per tick, plus a plan and a reflection
per day. `CIV_MAX_LLM_CALLS` (default 500) is a hard cap per run.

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
