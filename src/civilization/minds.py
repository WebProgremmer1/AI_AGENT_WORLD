"""Minds decide what an agent wants to do. They never touch world state.

Any object with a `decide(observation) -> Action` method is a Mind. M1 uses
rule-based ScriptedMinds; M2 adds an LLM-backed mind with the same interface.
"""

from typing import Protocol

from civilization.actions import (
    Action,
    Consume,
    Craft,
    Gather,
    Move,
    OfferTrade,
    RespondTrade,
    Rest,
    Wait,
)
from civilization.observation import Observation
from civilization.world import TradeOffer, shortest_path


class Mind(Protocol):
    def decide(self, observation: Observation) -> Action: ...


class ScriptedMind:
    """Fixed priorities, no LLM: a baseline to compare LLM agents against.

    answer offers -> rest if tired -> if hungry: craft, eat, gather, barter
    or walk to food -> otherwise go to work and gather there.
    """

    def __init__(
        self,
        work_location: str,
        food_location: str = "farm",
        hungry_below: int = 50,
        tired_below: int = 25,
        surplus: int = 4,
    ) -> None:
        self.work_location = work_location
        self.food_location = food_location
        self.hungry_below = hungry_below
        self.tired_below = tired_below
        self.surplus = surplus

    def decide(self, observation: Observation) -> Action:
        me = observation.me
        if observation.offers_for_me:
            offer = observation.offers_for_me[0]
            return RespondTrade(offer_id=offer.id, accept=self._good_deal(offer, observation))
        if me.needs.energy < self.tired_below:
            return Rest()
        if me.needs.satiety < self.hungry_below:
            return self._feed(observation)
        if observation.location != self.work_location:
            return self._walk_to(observation, self.work_location)
        available = sorted(item for item, n in observation.resources_here.items() if n > 0)
        if available:
            return Gather(item=available[0])
        return Wait()

    def _feed(self, observation: Observation) -> Action:
        me = observation.me
        rules = observation.rules
        craftable = [
            name
            for name, recipe in rules.recipes.items()
            if all(me.count(item) >= n for item, n in recipe.inputs.items())
        ]
        if craftable:
            return Craft(recipe=max(craftable, key=lambda n: rules.nutrition.get(n, 0)))
        edible = [item for item in me.inventory if item in rules.nutrition]
        if edible:
            return Consume(item=max(edible, key=lambda i: rules.nutrition[i]))
        if observation.resources_here.get("food", 0) > 0:
            return Gather(item="food")
        tradeable = [i for i, n in me.inventory.items() if n >= 2 and i not in rules.nutrition]
        # Barter where food grows but has run out: the people there likely carry food.
        at_food_spot = "food" in observation.resources_here
        if at_food_spot and observation.others_here and tradeable and not observation.my_offers:
            item = max(tradeable, key=lambda i: (me.count(i), i))
            return OfferTrade(
                to=observation.others_here[0],
                give_item=item,
                give_qty=2,
                want_item="food",
                want_qty=1,
            )
        return self._walk_to(observation, self.food_location)

    def _good_deal(self, offer: TradeOffer, observation: Observation) -> bool:
        me = observation.me
        if me.count(offer.want_item) < offer.want_qty:
            return False
        wants_it = offer.give_item in observation.rules.nutrition and me.needs.satiety < 80
        has_spare = me.count(offer.want_item) - offer.want_qty >= self.surplus
        return wants_it or has_spare

    @staticmethod
    def _walk_to(observation: Observation, target: str) -> Action:
        path = shortest_path(observation.town_map, observation.location, target)
        return Move(to=path[0]) if path else Wait()
