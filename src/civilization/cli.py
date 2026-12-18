"""Command line: run the default town and print a timeline.

uv run civilization run --ticks 50 --seed 1
"""

import argparse
from collections.abc import Callable

from civilization.engine import Simulation
from civilization.events import Event
from civilization.scenario import default_minds, default_world
from civilization.world import World


def format_event(event: Event) -> str:
    prefix = f"t{event.tick:03d}  {event.agent_id:<6}"
    if event.kind == "status":
        return f"{prefix} !! {event.detail}"
    if event.success:
        return f"{prefix} ok {event.action:<16} {event.detail}"
    return f"{prefix} NO {event.action:<16} rejected: {event.detail}"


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


def run(ticks: int, seed: int, hide_waits: bool, out: Callable[[str], None] = print) -> None:
    sim = Simulation(default_world(), default_minds(), seed=seed)
    for _ in range(ticks):
        for event in sim.step():
            if hide_waits and event.action == "wait":
                continue
            out(format_event(event))
        if sim.world.tick % sim.world.ticks_per_day == 0:
            for line in format_summary(sim.world):
                out(line)
    if sim.world.tick % sim.world.ticks_per_day != 0:
        for line in format_summary(sim.world):
            out(line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="civilization")
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="run the default town")
    run_parser.add_argument("--ticks", type=int, default=50)
    run_parser.add_argument("--seed", type=int, default=1)
    run_parser.add_argument("--hide-waits", action="store_true", help="omit 'wait' events")
    args = parser.parse_args(argv)

    if args.command == "run":
        run(ticks=args.ticks, seed=args.seed, hide_waits=args.hide_waits)
    return 0
