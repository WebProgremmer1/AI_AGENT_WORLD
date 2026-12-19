# AI Virtual Civilization

A virtual town of autonomous AI agents with goals, personalities, memories and resources.
See `CLAUDE.md` for project rules and `docs/` for requirements, architecture and roadmap.

## Quick start on macOS

Double-click `Village.command` and open http://127.0.0.1:8000 in a browser.
The launcher starts the twenty-person village in free scripted mode. Stop the server
with Control-C in its Terminal window. It uses the local environment when present
and otherwise installs the locked dependencies with uv.

The launcher accepts the same arguments as the console command. For example, run
`./Village.command village --village three_citizens` for the original village or
`./Village.command village-report --days 12` for a comparison.

## Setup

```bash
uv sync
```

## Running

The 2D village runs locally in free scripted mode by default. Open http://127.0.0.1:8000.

```bash
uv run civilization village                  # five citizens
uv run civilization village --village three_citizens
uv run civilization village --village ten_citizens
uv run civilization village --village twenty_citizens
uv run civilization village-report --villages three_citizens,default,ten_citizens,twenty_citizens --days 12
uv run civilization village --policy llm     # citizens decide with Claude (uses the API)
uv run civilization village --load my-save   # start from a save made in the page
```

Start one server at a time. Choose Play, then select a citizen to inspect decisions and
memories. In Experiments, save the village and select an event. Compare from save creates
two scripted branches with the same duration and displays their differences. Load either
branch to continue it. See [the experiment guide](docs/m4-expansion.md) for rules and replay.

Village reports count estimated calls during scripted runs, including daily reflections.
With `--policy llm` the report uses actual calls and shares one call budget across all rows.
The village calls a model on decision triggers. A call limit does not guarantee a dollar cost.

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
In the older text engine every agent makes at least one call per tick, plus a plan and a reflection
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
