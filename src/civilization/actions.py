"""Actions are data: minds propose them, the engine validates and applies them.

`validate` answers "is this legal right now?" and never changes anything.
`apply` changes state and must only be called after `validate` returned None.
Social side effects (relationship changes) are simulation rules too, so they
live here as part of `apply`.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from civilization.climate import CONDITIONS
from civilization.world import AgentState, TradeOffer, World, clamp_need

MAX_MESSAGE_LENGTH = 280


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


class Craft(ActionBase):
    kind: Literal["craft"] = "craft"
    recipe: str


class Say(ActionBase):
    kind: Literal["say"] = "say"
    to: str  # an agent id
    message: str


class Give(ActionBase):
    kind: Literal["give"] = "give"
    to: str
    item: str
    qty: int


class OfferTrade(ActionBase):
    kind: Literal["offer_trade"] = "offer_trade"
    to: str
    give_item: str
    give_qty: int
    want_item: str
    want_qty: int


class RespondTrade(ActionBase):
    kind: Literal["respond_trade"] = "respond_trade"
    offer_id: str
    accept: bool


# A "discriminated union": the `kind` field tells Pydantic which model to build,
# which lets us parse untrusted LLM JSON straight into a typed action.
Action = Annotated[
    Move | Gather | Consume | Rest | Wait | Craft | Say | Give | OfferTrade | RespondTrade,
    Field(discriminator="kind"),
]
ACTION_TYPES = (Move, Gather, Consume, Rest, Wait, Craft, Say, Give, OfferTrade, RespondTrade)


def target_of(action: Action, world: World) -> str:
    """The other agent an action is aimed at, or '' if none."""
    match action:
        case Say(to=to) | Give(to=to) | OfferTrade(to=to):
            return to
        case RespondTrade(offer_id=offer_id):
            offer = world.find_offer(offer_id)
            return offer.from_agent if offer else ""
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
        case Craft(recipe=recipe):
            return f"craft {recipe}"
        case Say(to=to):
            return f"say to {to}"
        case Give(to=to, item=item, qty=qty):
            return f"give {qty} {item} to {to}"
        case OfferTrade(to=to, give_item=gi, give_qty=gq, want_item=wi, want_qty=wq):
            return f"offer {to} {gq} {gi} for {wq} {wi}"
        case RespondTrade(offer_id=offer_id, accept=accept):
            return f"{'accept' if accept else 'decline'} offer {offer_id}"


def _check_partner(agent: AgentState, other: str, world: World) -> str | None:
    if other == agent.id:
        return "cannot do that with yourself"
    if other not in world.agents:
        return f"there is nobody called {other!r}"
    if world.agents[other].location != agent.location:
        return f"{other} is not here"
    return None


def validate(action: Action, agent: AgentState, world: World) -> str | None:
    """Return the reason the action is illegal, or None if it is legal now."""
    here = world.locations[agent.location]
    rules = world.rules
    match action:
        case Move(to=to):
            if to not in here.neighbors:
                return f"{to!r} is not adjacent to {agent.location!r}"
            if to in CONDITIONS[world.condition].blocked:
                return f"the way to {to} is blocked ({world.condition})"
            if agent.needs.energy < rules.move_energy_cost:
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
            if item not in rules.nutrition:
                return f"{item} is not edible"
        case Craft(recipe=name):
            recipe = rules.recipes.get(name)
            if recipe is None:
                return f"unknown recipe {name!r}"
            missing = [f"{n} {item}" for item, n in recipe.inputs.items() if agent.count(item) < n]
            if missing:
                return f"missing {', '.join(missing)}"
        case Say(to=to, message=message):
            if to == agent.id:
                return "cannot talk to yourself"
            if reason := _check_partner(agent, to, world):
                return reason
            if not message.strip():
                return "said nothing"
            if len(message) > MAX_MESSAGE_LENGTH:
                return f"message longer than {MAX_MESSAGE_LENGTH} characters"
        case Give(to=to, item=item, qty=qty):
            if reason := _check_partner(agent, to, world):
                return reason
            if qty < 1:
                return "must give at least 1"
            if agent.count(item) < qty:
                return f"has only {agent.count(item)} {item}"
        case OfferTrade(to=to, give_item=gi, give_qty=gq, want_item=wi, want_qty=wq):
            if reason := _check_partner(agent, to, world):
                return reason
            if gi == wi:
                return "cannot trade an item for itself"
            if not (1 <= gq <= rules.max_trade_qty and 1 <= wq <= rules.max_trade_qty):
                return f"quantities must be between 1 and {rules.max_trade_qty}"
            if agent.count(gi) < gq:
                return f"has only {agent.count(gi)} {gi}"
            if sum(o.from_agent == agent.id for o in world.offers) >= rules.max_open_offers:
                return f"already has {rules.max_open_offers} open offers"
        case RespondTrade(offer_id=offer_id, accept=accept):
            offer = world.find_offer(offer_id)
            if offer is None:
                return f"no open offer {offer_id!r}"
            if offer.to_agent != agent.id:
                return f"offer {offer_id} is not addressed to you"
            if offer.tick >= world.tick:
                return f"offer {offer_id} was made this tick"
            if accept:
                offerer = world.agents[offer.from_agent]
                if offerer.location != agent.location:
                    return f"{offerer.id} is no longer here"
                if offerer.count(offer.give_item) < offer.give_qty:
                    return f"{offerer.id} no longer has {offer.give_qty} {offer.give_item}"
                if agent.count(offer.want_item) < offer.want_qty:
                    return f"you do not have {offer.want_qty} {offer.want_item}"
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
        case Craft(recipe=name):
            recipe = rules.recipes[name]
            for item, n in recipe.inputs.items():
                agent.remove_item(item, n)
            agent.add_item(recipe.output)
            return f"made 1 {recipe.output}"
        case Say(to=to, message=message):
            listener = world.agents[to]
            for a, b in ((agent, listener), (listener, agent)):
                a.relationship(b.id).conversations += 1
                a.adjust_feeling(b.id, 1)
            return f'"{message.strip()}"'
        case Give(to=to, item=item, qty=qty):
            receiver = world.agents[to]
            agent.remove_item(item, qty)
            receiver.add_item(item, qty)
            receiver.relationship(agent.id).gifts_received += 1
            receiver.adjust_feeling(agent.id, 8)
            agent.adjust_feeling(to, 2)
            return f"{to} received {qty} {item}"
        case OfferTrade(to=to, give_item=gi, give_qty=gq, want_item=wi, want_qty=wq):
            offer = TradeOffer(
                id=f"o{world.next_offer_number}",
                tick=world.tick,
                from_agent=agent.id,
                to_agent=to,
                give_item=gi,
                give_qty=gq,
                want_item=wi,
                want_qty=wq,
            )
            world.next_offer_number += 1
            world.offers.append(offer)
            return f"offer {offer.id} is open"
        case RespondTrade(offer_id=offer_id, accept=accept):
            offer = world.find_offer(offer_id)
            assert offer is not None  # guaranteed by validate
            world.offers.remove(offer)
            offerer = world.agents[offer.from_agent]
            if not accept:
                offerer.adjust_feeling(agent.id, -2)
                return f"declined {offerer.id}'s offer"
            # Atomic swap: both transfers happen together, after validation.
            offerer.remove_item(offer.give_item, offer.give_qty)
            agent.add_item(offer.give_item, offer.give_qty)
            agent.remove_item(offer.want_item, offer.want_qty)
            offerer.add_item(offer.want_item, offer.want_qty)
            for a, b in ((agent, offerer), (offerer, agent)):
                a.relationship(b.id).trades += 1
                a.adjust_feeling(b.id, 5)
            return (
                f"traded {offer.want_qty} {offer.want_item} for "
                f"{offer.give_qty} {offer.give_item} with {offerer.id}"
            )
