"""Actions are data: minds propose them, the engine validates and applies them.

`validate` answers "is this legal right now?" and never changes anything.
`apply` changes state and must only be called after `validate` returned None.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from civilization.world import AgentState, World, clamp_need


class ActionBase(BaseModel):
    # Optional one-line reasoning from the mind; logged, never interpreted.
    thought: str = ""


class Move(ActionBase):
    kind: Literal["move"] = "move"
    to: str


class Gather(ActionBase):
    kind: Literal["gather"] = "gather"
    item: str


class Consume(ActionBase):
    kind: Literal["consume"] = "consume"
    item: str


class Rest(ActionBase):
    kind: Literal["rest"] = "rest"


class Wait(ActionBase):
    kind: Literal["wait"] = "wait"


class Say(ActionBase):
    kind: Literal["say"] = "say"
    to: str  # an agent id
    message: str


MAX_MESSAGE_LENGTH = 280


# A "discriminated union": the `kind` field tells Pydantic which model to build.
# In M2 this lets us parse untrusted LLM JSON straight into a typed action.
Action = Annotated[Move | Gather | Consume | Rest | Wait | Say, Field(discriminator="kind")]
ACTION_TYPES = (Move, Gather, Consume, Rest, Wait, Say)


def target_of(action: Action) -> str:
    """The other agent an action is aimed at, or '' if none."""
    match action:
        case Say(to=to):
            return to
    return ""


def describe(action: Action) -> str:
    """Short human-readable label, e.g. 'move to farm'."""
    match action:
        case Move(to=to):
            return f"move to {to}"
        case Gather(item=item):
            return f"gather {item}"
        case Consume(item=item):
            return f"consume {item}"
        case Rest():
            return "rest"
        case Wait():
            return "wait"
        case Say(to=to):
            return f"say to {to}"


def validate(action: Action, agent: AgentState, world: World) -> str | None:
    """Return the reason the action is illegal, or None if it is legal now."""
    here = world.locations[agent.location]
    match action:
        case Move(to=to):
            if to not in here.neighbors:
                return f"{to!r} is not adjacent to {agent.location!r}"
            if agent.needs.energy < world.rules.move_energy_cost:
                return "too exhausted to move"
        case Gather(item=item):
            node = here.resources.get(item)
            if node is None:
                return f"there is no {item} at {agent.location}"
            if node.amount <= 0:
                return f"no {item} left at {agent.location}"
        case Consume(item=item):
            if agent.count(item) <= 0:
                return f"has no {item}"
            if item not in world.rules.nutrition:
                return f"{item} is not edible"
        case Say(to=to, message=message):
            if to == agent.id:
                return "cannot talk to yourself"
            if to not in world.agents:
                return f"there is nobody called {to!r}"
            if world.agents[to].location != agent.location:
                return f"{to} is not here"
            if not message.strip():
                return "said nothing"
            if len(message) > MAX_MESSAGE_LENGTH:
                return f"message longer than {MAX_MESSAGE_LENGTH} characters"
        case Rest() | Wait():
            pass
    return None


def apply(action: Action, agent: AgentState, world: World) -> str:
    """Change the world. Returns a short description of what happened."""
    rules = world.rules
    match action:
        case Move(to=to):
            agent.location = to
            agent.needs.energy = clamp_need(agent.needs.energy - rules.move_energy_cost)
            return f"arrived at {to}"
        case Gather(item=item):
            world.locations[agent.location].resources[item].amount -= 1
            agent.add_item(item)
            return f"now holds {agent.count(item)} {item}"
        case Consume(item=item):
            agent.remove_item(item)
            gain = rules.nutrition[item]
            agent.needs.satiety = clamp_need(agent.needs.satiety + gain)
            return f"satiety +{gain}"
        case Rest():
            agent.needs.energy = clamp_need(agent.needs.energy + rules.rest_energy_gain)
            return f"energy +{rules.rest_energy_gain}"
        case Wait():
            return "idle"
        case Say(message=message):
            return f'"{message.strip()}"'
