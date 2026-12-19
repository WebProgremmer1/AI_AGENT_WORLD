"""Command line interface.

uv run civilization run --ticks 50 --seed 1
uv run civilization run --agents 15 --ticks 72 --hide-waits --db runs.sqlite
uv run civilization run --mind llm --agents 12 --ticks 24 --parallel 6 --show-thoughts
uv run civilization runs --db runs.sqlite
uv run civilization replay 1 --db runs.sqlite
uv run civilization serve --db runs.sqlite
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from civilization.config import load_dotenv
from civilization.engine import Simulation
from civilization.events import Event
from civilization.factory import build_simulation
from civilization.llm.budget import CallBudget
from civilization.metrics import compute_metrics, daily_breakdown, format_daily, format_metrics
from civilization.persistence import Recorder, RunStore
from civilization.world import World

if TYPE_CHECKING:
    from civilization.village.model import Village


def format_event(event: Event, show_thoughts: bool = False) -> str:
    prefix = f"t{event.tick:03d}  {event.agent_id:<6}"
    if event.kind == "status":
        return f"{prefix} !! {event.detail}"
    if event.success:
        line = f"{prefix} ok {event.action:<16} {event.detail}"
    else:
        line = f"{prefix} NO {event.action:<16} rejected: {event.detail}"
    if show_thoughts and event.thought:
        line += f'\n{"":13}"{event.thought}"'
    return line


def format_summary(world: World) -> list[str]:
    lines = [f"--- day {world.day}, tick {world.tick} ---"]
    for agent in world.agents.values():
        inventory = ", ".join(f"{n} {item}" for item, n in sorted(agent.inventory.items()))
        lines.append(
            f"  {agent.name:<6} at {agent.location:<7} "
            f"satiety {agent.needs.satiety:>3}  energy {agent.needs.energy:>3}  "
            f"[{inventory or 'empty'}]"
        )
    return lines


def run(
    sim: Simulation,
    ticks: int,
    hide_waits: bool = False,
    show_thoughts: bool = False,
    budget: CallBudget | None = None,
    recorder: Recorder | None = None,
    out: Callable[[str], None] = print,
) -> None:
    for _ in range(ticks):
        if budget is not None and budget.exhausted:
            out(f"(stopping: LLM call budget of {budget.max_calls} used up)")
            break
        events = sim.step()
        if recorder:
            recorder.record(sim.world, events)
        for event in events:
            if hide_waits and event.action == "wait":
                continue
            out(format_event(event, show_thoughts))
        if sim.world.tick % sim.world.ticks_per_day == 0:
            for line in format_summary(sim.world):
                out(line)
    if recorder:
        recorder.finish(sim.world)
    if sim.world.tick % sim.world.ticks_per_day != 0:
        for line in format_summary(sim.world):
            out(line)
    for line in format_metrics(compute_metrics(sim.world, sim.events)):
        out(line)
    if sim.world.tick >= sim.world.ticks_per_day:
        for line in format_daily(daily_breakdown(sim.events, sim.world.ticks_per_day)):
            out(line)
    if budget is not None:
        u = budget.usage
        out(
            f"LLM calls: {budget.calls}  tokens in/out: {u.input_tokens}/{u.output_tokens}  "
            f"cache read/write: {u.cache_read_tokens}/{u.cache_write_tokens}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="civilization")
    commands = parser.add_subparsers(dest="command", required=True)

    run_parser = commands.add_parser("run", help="run a simulation")
    run_parser.add_argument("--ticks", type=int, default=50)
    run_parser.add_argument("--seed", type=int, default=1)
    run_parser.add_argument("--mind", choices=["scripted", "llm"], default="scripted")
    run_parser.add_argument(
        "--agents", type=int, default=0, help="generate a town with N residents (2-20)"
    )
    run_parser.add_argument(
        "--parallel", type=int, default=1, help="decide for up to K agents at once"
    )
    run_parser.add_argument("--hide-waits", action="store_true", help="omit 'wait' events")
    run_parser.add_argument("--show-thoughts", action="store_true", help="print agent reasoning")
    run_parser.add_argument("--db", help="record the run in this SQLite file")

    runs_parser = commands.add_parser("runs", help="list recorded runs")
    runs_parser.add_argument("--db", required=True)

    replay_parser = commands.add_parser("replay", help="print a recorded run")
    replay_parser.add_argument("run_id", type=int)
    replay_parser.add_argument("--db", required=True)
    replay_parser.add_argument("--show-thoughts", action="store_true")

    serve_parser = commands.add_parser("serve", help="start the HTTP API")
    serve_parser.add_argument("--db", help="record API runs in this SQLite file")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8000)

    village_parser = commands.add_parser("village", help="open the 2D village (spec milestone 1)")
    village_parser.add_argument("--host", default="127.0.0.1")
    village_parser.add_argument("--port", type=int, default=8000)
    village_parser.add_argument(
        "--ticks", type=int, help="run this many ticks in the terminal instead of serving the page"
    )
    village_parser.add_argument(
        "--policy",
        choices=["mock", "llm"],
        default="mock",
        help="mock: deterministic rules (free); llm: citizens decide with Claude (uses the API)",
    )
    village_parser.add_argument(
        "--village",
        default="default",
        help="a bundled village name or a path to a village file (a --load save brings its own)",
    )
    village_parser.add_argument(
        "--pass-after", type=int, default=120, help="first_contact opening tick"
    )
    village_parser.add_argument(
        "--contact-village",
        default="ten_citizens",
        help="first_contact: bundled village copied for each side (ten_citizens: 20 residents)",
    )
    village_parser.add_argument("--riverside-food", type=int, default=14)
    village_parser.add_argument("--hill-food", type=int, default=5)
    village_parser.add_argument("--riverside-wood", type=int, default=10)
    village_parser.add_argument("--hill-wood", type=int, default=30)
    village_parser.add_argument("--load", help="start from this save in the saves/ folder")

    playback = commands.add_parser("village-replay", help="verify a saved comparison branch")
    playback.add_argument("name")
    report = commands.add_parser("village-report", help="compare village populations")
    report.add_argument("--villages", default="three_citizens,default")
    report.add_argument("--days", type=int, default=12)
    report.add_argument("--policy", choices=["mock", "llm"], default="mock")

    args = parser.parse_args(argv)
    load_dotenv()

    if args.command == "run":
        sim, budget = build_simulation(args.mind, args.seed, args.agents, args.parallel)
        recorder = None
        if args.db:
            store = RunStore(args.db)
            run_id = store.create_run(args.seed, len(sim.world.agents), args.mind)
            recorder = Recorder(store, run_id)
            print(f"(recording as run {run_id} in {args.db})")
        run(sim, args.ticks, args.hide_waits, args.show_thoughts, budget, recorder)
    elif args.command == "runs":
        for info in RunStore(args.db).runs():
            print(
                f"run {info.id}: {info.created_at}  {info.agents} agents, {info.mind}, "
                f"seed {info.seed}, {info.events} events, last tick {info.last_tick}"
            )
    elif args.command == "replay":
        store = RunStore(args.db)
        events = store.events(args.run_id)
        for event in events:
            print(format_event(event, args.show_thoughts))
        world = store.latest_snapshot(args.run_id)
        if world is not None:
            for line in format_summary(world) + format_metrics(compute_metrics(world, events)):
                print(line)
    elif args.command == "serve":
        import uvicorn

        from civilization.api import create_app

        store = RunStore(args.db) if args.db else None
        uvicorn.run(create_app(store), host=args.host, port=args.port)
    elif args.command == "village-replay":
        from civilization.village.branches import replay

        try:
            result = replay(Path("saves"), args.name)
            print(f"Verified {result['events']} events through tick {result['tick']}.")
        except (FileNotFoundError, ValueError) as err:
            parser.error(str(err))
    elif args.command == "village-report":
        from civilization.village.report import run_report

        try:
            print(run_report(args.villages.split(","), args.days, args.policy))
        except (FileNotFoundError, ValueError) as err:
            parser.error(str(err))
    elif args.command == "village":
        scenario = args.village
        if scenario in {"first_contact", "first_contact_frontier"} and not args.load:
            from civilization.village.first_contact import build

            founding = scenario == "first_contact_frontier"
            scenario = build(
                args.pass_after,
                args.riverside_food,
                args.hill_food,
                args.riverside_wood,
                args.hill_wood,
                args.contact_village,
            )
            if founding:
                from civilization.village.frontier import found

                scenario = found(scenario)
        run_village(args.host, args.port, args.ticks, args.policy, args.load, village=scenario)
    return 0


def run_village(
    host: str,
    port: int,
    ticks: int | None,
    policy: str = "mock",
    load: str | None = None,
    saves_dir: Path = Path("saves"),
    village: str | Path | Village | None = None,
) -> None:
    from civilization.village.factory import build_village
    from civilization.village.model import Village
    from civilization.village.saves import read_save, restore_engine

    save = read_save(saves_dir, load) if load else None
    if ticks is not None:
        # With a save, its own village wins: the engine is built from it.
        engine, budget = build_village(
            policy,
            Village.model_validate(save["village"]) if save is not None else village,
            background_decisions=False,
        )
        if save is not None:
            restore_engine(engine, save)
        per_day = engine.village.rules.ticks_per_day
        quiet = {"message_delivered", "wait_started"}
        for _ in range(ticks):
            for event in engine.step():
                if event.type in quiet:
                    continue
                mark = "" if event.success else "  [failed]"
                why = f'  ("{event.summary}")' if event.summary and policy == "llm" else ""
                stamp = f"day {event.tick // per_day} t{event.tick % per_day:02d}"
                print(f"{stamp}  {event.message}{mark}{why}", flush=True)
        for c in engine.village.citizens.values():
            print(f"{c.name}: {c.inventory}, hunger {c.needs.hunger}, energy {c.needs.energy}")
        if budget is not None:
            u = budget.usage
            print(
                f"model calls: {budget.calls}; tokens in {u.input_tokens}, out {u.output_tokens}, "
                f"cache read {u.cache_read_tokens}"
            )
        return
    import uvicorn

    from civilization.village.api import create_village_app

    app = create_village_app(
        lambda v: build_village(policy, v if v is not None else village)[0], saves_dir=saves_dir
    )
    if save is not None:
        app.state.runner.load(save)
    print(f"Village running at http://{host}:{port} ({policy} policy)")
    uvicorn.run(app, host=host, port=port)
