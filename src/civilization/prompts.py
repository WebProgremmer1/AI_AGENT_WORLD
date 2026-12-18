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
    recipes = "; ".join(
        f"{name} = " + " + ".join(f"{n} {item}" for item, n in r.inputs.items())
        for name, r in rules.recipes.items()
    )
    return f"""You are {me.name}, a resident of a small town shared with other people.
Personality: {me.personality or "ordinary"}
Long-term goal: {me.goal or "live well"}

How the world works:
- Time passes in ticks. Every tick, all residents act at the same time.
- Needs run from 0 (desperate) to 100 (fully satisfied). Each tick satiety drops by \
{rules.satiety_decay} and energy by {rules.energy_decay}. Moving costs {rules.move_energy_cost} \
extra energy. Resting restores {rules.rest_energy_gain} energy.
- Edible items: {edible}.
- Recipes (craft tool): {recipes}.
- There is no money. People barter with offer_trade / respond_trade, or give gifts.
- Resources regrow slowly; others may take them first.
- If an action is impossible it is rejected and you will be told why next turn.

Town roads:
{roads}

Each turn, decide what to do and act by calling exactly ONE action tool. \
You may first call recall to search your memory. \
You can talk to people at your location with the say tool; others may \
help you, trade with you, or compete with you. Stay in character and pursue \
your goals while keeping yourself alive."""


def turn_prompt(
    observation: Observation, memories: list[MemoryEntry] | None = None, plan: str = ""
) -> str:
    me = observation.me
    inventory = ", ".join(f"{n} {item}" for item, n in sorted(me.inventory.items())) or "nothing"
    resources = (
        ", ".join(f"{item} ({n} left)" for item, n in sorted(observation.resources_here.items()))
        or "none"
    )
    others = ", ".join(observation.others_here) or "nobody"
    lines = [
        f"Day {observation.day}, tick {observation.tick}. {observation.news}",
        f"You are at the {observation.location}. Adjacent: {', '.join(observation.neighbors)}.",
        f"Satiety {me.needs.satiety}/100, energy {me.needs.energy}/100.",
        f"You carry: {inventory}.",
        f"Resources here: {resources}.",
        f"Also here: {others}.",
    ]
    if observation.offers_for_me:
        lines.append("Trade offers made to you (answer with respond_trade):")
        lines += [
            f"- {o.id}: {o.from_agent} gives {o.give_qty} {o.give_item} "
            f"for your {o.want_qty} {o.want_item}"
            for o in observation.offers_for_me
        ]
    if observation.my_offers:
        lines.append(
            "Your open offers: "
            + "; ".join(
                f"{o.id} to {o.to_agent}: {o.give_qty} {o.give_item} for {o.want_qty} {o.want_item}"
                for o in observation.my_offers
            )
        )
    if me.relationships:
        lines.append("How you feel about people (-100..100):")
        lines += [
            f"- {other}: {rel.score} ({rel.trades} trades, {rel.conversations} talks, "
            f"{rel.gifts_received} gifts from them)"
            for other, rel in sorted(me.relationships.items())
        ]
    if plan:
        lines.append("Your plan for today:")
        lines += [f"- {step}" for step in plan.splitlines()]
    if memories:
        lines.append("Things you remember (oldest first):")
        labels = {"reflection": ", insight", "plan": ", plan"}
        lines += [f"- [tick {m.tick}{labels.get(m.kind, '')}] {m.text}" for m in memories]
    if observation.recent_events:
        lines.append("What happened last tick:")
        for event in observation.recent_events:
            text = describe_event(event, me.id)
            if event.agent_id == me.id and not event.success:
                text = f"REJECTED - {text}"
            lines.append(f"- {text}")
    lines.append("What do you do?")
    return "\n".join(lines)


def situation_query(observation: Observation) -> str:
    """Keywords describing the agent's current concerns, used for retrieval."""
    me = observation.me
    parts = [observation.location, *observation.others_here, me.goal]
    if me.needs.satiety < 50:
        parts += ["food", "hungry", "eat", "meal", "bread"]
    if me.needs.energy < 40:
        parts += ["rest", "tired"]
    parts += [o.from_agent for o in observation.offers_for_me]
    return " ".join(parts)


def reflection_prompt(me: AgentState, day: int, memories: list[MemoryEntry]) -> str:
    diary = "\n".join(f"- [tick {m.tick}] {m.text}" for m in memories) or "- (nothing happened)"
    return f"""Day {day} is over. Here is what you, {me.name}, noticed today:
{diary}

Reflect on your day. Write 2 to 4 short insights, one per line, about the people
you met, how the town's economy works, and how you are doing toward your goal.
Each line should be a lesson you will want to remember tomorrow. No preamble."""


def plan_prompt(observation: Observation, reflections: list[MemoryEntry]) -> str:
    me = observation.me
    lessons = "\n".join(f"- {r.text}" for r in reflections) or "- (none yet)"
    inventory = ", ".join(f"{n} {item}" for item, n in sorted(me.inventory.items())) or "nothing"
    return f"""A new day ({observation.day}) begins. You are at the {observation.location}, \
satiety {me.needs.satiety}, energy {me.needs.energy}, carrying {inventory}.
Your long-term goal: {me.goal or "live well"}.
Lessons you have learned:
{lessons}

Write a short plan for today: 3 to 5 concrete steps, one per line, \
that keep you alive and move you toward your goal. No preamble."""
