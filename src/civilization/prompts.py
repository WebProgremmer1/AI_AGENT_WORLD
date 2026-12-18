"""Prompt construction for LLM agents.

The system prompt holds what never changes for an agent (identity, rules,
map), so it can be cached. The turn prompt holds what changes every tick.
"""

from civilization.memory import MemoryEntry, describe_event
from civilization.observation import Observation
from civilization.world import AgentState, Rules


def system_prompt(me: AgentState, rules: Rules, town_map: dict[str, list[str]]) -> str:
    roads = "\n".join(f"- {place}: connects to {', '.join(n)}" for place, n in town_map.items())
    edible = ", ".join(f"{item} (+{gain} satiety)" for item, gain in rules.nutrition.items())
    return f"""You are {me.name}, a resident of a small town shared with other people.
Personality: {me.personality or "ordinary"}
Long-term goal: {me.goal or "live well"}

How the world works:
- Time passes in ticks. Every tick, all residents act at the same time.
- Needs run from 0 (desperate) to 100 (fully satisfied). Each tick satiety drops by \
{rules.satiety_decay} and energy by {rules.energy_decay}. Moving costs {rules.move_energy_cost} \
extra energy. Resting restores {rules.rest_energy_gain} energy.
- Edible items: {edible}.
- Resources regrow slowly; others may take them first.
- If an action is impossible it is rejected and you will be told why next turn.

Town roads:
{roads}

Each turn, decide what to do and act by calling exactly ONE action tool. \
You can talk to people at your location with the say tool; others may \
help you, trade with you, or compete with you. Stay in character and pursue \
your goals while keeping yourself alive."""


def turn_prompt(observation: Observation, memories: list[MemoryEntry] | None = None) -> str:
    me = observation.me
    inventory = ", ".join(f"{n} {item}" for item, n in sorted(me.inventory.items())) or "nothing"
    resources = (
        ", ".join(f"{item} ({n} left)" for item, n in sorted(observation.resources_here.items()))
        or "none"
    )
    others = ", ".join(observation.others_here) or "nobody"
    lines = [
        f"Day {observation.day}, tick {observation.tick}.",
        f"You are at the {observation.location}. Adjacent: {', '.join(observation.neighbors)}.",
        f"Satiety {me.needs.satiety}/100, energy {me.needs.energy}/100.",
        f"You carry: {inventory}.",
        f"Resources here: {resources}.",
        f"Also here: {others}.",
    ]
    if memories:
        lines.append("Things you remember (oldest first):")
        lines += [f"- [tick {m.tick}] {m.text}" for m in memories]
    if observation.recent_events:
        lines.append("What happened last tick:")
        for event in observation.recent_events:
            text = describe_event(event, me.id)
            if event.agent_id == me.id and not event.success:
                text = f"REJECTED - {text}"
            lines.append(f"- {text}")
    lines.append("What do you do?")
    return "\n".join(lines)
