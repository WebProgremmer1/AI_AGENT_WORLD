"""Command line: run the default town and print a timeline.

uv run civilization run --ticks 50 --seed 1
uv run civilization run --mind llm --ticks 10 --show-thoughts
uv run civilization run --agents 15 --ticks 72 --hide-waits
"""

import argparse
from collections.abc import Callable

from civilization.config import load_dotenv, load_settings
from civilization.engine import Simulation
from civilization.events import Event
from civilization.llm.budget import CallBudget
from civilization.metrics import compute_metrics, format_metrics
from civilization.minds import Mind
from civilization.scenario import default_minds, default_world
from civilization.town import generate_town, scripted_minds
from civilization.world import World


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


def build_simulation(
    mind_kind: str, seed: int, agents: int = 0, parallel: int = 1
) -> tuple[Simulation, CallBudget | None]:
    """agents=0 means the small 3-person default town."""
    world = generate_town(agents, seed) if agents else default_world()
    if mind_kind == "scripted":
        minds = scripted_minds(world, seed) if agents else default_minds()
        return Simulation(world, minds, seed=seed, parallel_decisions=parallel), None
    from civilization.llm.anthropic_client import AnthropicClient
    from civilization.llm_mind import LLMMind

    settings = load_settings()
    client = AnthropicClient(
        model=settings.model, effort=settings.effort, use_fallbacks=settings.use_fallbacks
    )
    budget = CallBudget(settings.max_llm_calls)
    minds: dict[str, Mind] = {aid: LLMMind(client, budget) for aid in world.agents}
    return Simulation(world, minds, seed=seed, parallel_decisions=parallel), budget


def run(
    sim: Simulation,
    ticks: int,
    hide_waits: bool = False,
    show_thoughts: bool = False,
    budget: CallBudget | None = None,
    out: Callable[[str], None] = print,
) -> None:
    for _ in range(ticks):
        if budget is not None and budget.exhausted:
            out(f"(stopping: LLM call budget of {budget.max_calls} used up)")
            break
        for event in sim.step():
            if hide_waits and event.action == "wait":
                continue
            out(format_event(event, show_thoughts))
        if sim.world.tick % sim.world.ticks_per_day == 0:
            for line in format_summary(sim.world):
                out(line)
    if sim.world.tick % sim.world.ticks_per_day != 0:
        for line in format_summary(sim.world):
            out(line)
    for line in format_metrics(compute_metrics(sim.world, sim.events)):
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
    run_parser = commands.add_parser("run", help="run the default town")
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
    args = parser.parse_args(argv)

    if args.command == "run":
        load_dotenv()
        sim, budget = build_simulation(args.mind, args.seed, args.agents, args.parallel)
        run(sim, args.ticks, args.hide_waits, args.show_thoughts, budget)
    return 0
