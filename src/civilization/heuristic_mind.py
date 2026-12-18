"""A rule-based but social mind: a free, offline baseline for emergence.

Each agent follows a few local rules shaped by its personality traits:
  - remember who was seen holding what, and who seemed hungry
  - when hungry: eat, gather, or barter with a known food holder (preferring
    people it likes), or ask around and head to the market square
  - with surplus food: sometimes take it to market and sell it
  - generous agents feed hungry neighbours; sociable agents chat and share
    what they have, which spreads information to everyone nearby

None of these rules says who should trade with whom, what goods are worth,
or who becomes friends. Those patterns come from many agents applying the
rules under scarcity and changing weather. That is what "emergent" means
here, and it gives the LLM agents something to be compared against.
"""

import random
import re

from pydantic import BaseModel

from civilization.actions import (
    Action,
    Consume,
    Craft,
    Gather,
    Give,
    Move,
    OfferTrade,
    RespondTrade,
    Rest,
    Say,
    Wait,
)
from civilization.observation import Observation
from civilization.world import TradeOffer, shortest_path

GENEROUS = {"generous", "kind", "humble", "trusting", "honest"}
GREEDY = {"greedy", "competitive", "cunning", "proud"}
SOCIAL = {"talkative", "cheerful", "curious", "trusting", "kind"}
RESERVED = {"shy", "suspicious", "cautious", "grumpy"}

MEMORY_TICKS = 30  # how long a sighting stays useful
GIFT_COOLDOWN = 12  # ticks before helping the same person again
SMALL_TALK = [
    "Lovely day, isn't it?",
    "How is work going?",
    "Have you heard any news?",
    "Good to see you here.",
]
_HAVE = re.compile(r"I have (\d+) (\w+) to trade")


class Traits(BaseModel):
    generosity: float
    greed: float
    sociability: float


def traits_from(personality: str) -> Traits:
    words = {w.strip() for w in personality.lower().split(",")}

    def level(boost: set[str], damp: set[str] = frozenset()) -> float:
        value = 0.3 + 0.35 * len(words & boost) - 0.25 * len(words & damp)
        return max(0.0, min(1.0, value))

    return Traits(
        generosity=level(GENEROUS, GREEDY),
        greed=level(GREEDY, GENEROUS),
        sociability=level(SOCIAL, RESERVED),
    )


class HeuristicMind:
    def __init__(
        self,
        work_location: str,
        seed: int = 0,
        market: str = "square",
        food_spots: tuple[str, ...] = ("farm", "fields", "orchard"),
        hungry_below: int = 55,
        tired_below: int = 25,
    ) -> None:
        self.work_location = work_location
        self.market = market
        self.food_spots = food_spots
        self.hungry_below = hungry_below
        self.tired_below = tired_below
        self.rng = random.Random(seed)
        self.traits: Traits | None = None
        self.holders: dict[str, dict[str, int]] = {}  # item -> agent -> tick last seen
        self.hungry_seen: dict[str, int] = {}  # agent -> tick last seen hungry
        self.last_gift: dict[str, int] = {}  # agent -> tick I last gave them something

    # --- perception ---------------------------------------------------------

    def _perceive(self, obs: Observation) -> None:
        for e in obs.recent_events:
            if e.kind == "status" and e.detail == "is starving":
                self.hungry_seen[e.agent_id] = e.tick
            if e.kind != "action" or e.agent_id == obs.me.id:
                continue
            if e.action.startswith("gather ") and e.success:
                self._saw_holding(e.agent_id, e.action.split(" ", 1)[1], e.tick)
            elif e.action == "gather food" and not e.success:
                self.hungry_seen[e.agent_id] = e.tick
            elif e.action.startswith("say") and e.success:
                if "need food" in e.detail:
                    self.hungry_seen[e.agent_id] = e.tick
                for _qty, item in _HAVE.findall(e.detail):
                    self._saw_holding(e.agent_id, item, e.tick)

    def _saw_holding(self, agent: str, item: str, tick: int) -> None:
        self.holders.setdefault(item, {})[agent] = tick

    def _known_holders_here(self, item: str, obs: Observation) -> list[str]:
        seen = self.holders.get(item, {})
        here = [a for a in obs.others_here if obs.tick - seen.get(a, -999) <= MEMORY_TICKS]
        return self._by_affection(here, obs)

    def _by_affection(self, agents: list[str], obs: Observation) -> list[str]:
        rels = obs.me.relationships
        return sorted(agents, key=lambda a: (-(rels[a].score if a in rels else 0), a))

    # --- decision -------------------------------------------------------------

    def decide(self, obs: Observation) -> Action:
        if self.traits is None:
            self.traits = traits_from(obs.me.personality)
        self._perceive(obs)
        me = obs.me
        if obs.offers_for_me:
            offer = obs.offers_for_me[0]
            return RespondTrade(offer_id=offer.id, accept=self._accept(offer, obs))
        if me.needs.energy < self.tired_below:
            return Rest()
        if gift := self._maybe_gift(obs):
            return gift
        if me.needs.satiety < self.hungry_below:
            return self._feed(obs)
        if sale := self._maybe_sell(obs):
            return sale
        if chat := self._maybe_chat(obs):
            return chat
        return self._work(obs)

    def _accept(self, offer: TradeOffer, obs: Observation) -> bool:
        me, rules = obs.me, obs.rules
        if me.count(offer.want_item) < offer.want_qty:
            return False
        friend = me.relationships.get(offer.from_agent)
        if friend is not None and friend.score >= 10:
            return True
        hungry_for_it = offer.give_item in rules.nutrition and me.needs.satiety < 80
        needed_ingredient = any(
            offer.give_item in r.inputs and me.count(offer.give_item) == 0
            for r in rules.recipes.values()
        )
        spare = me.count(offer.want_item) - offer.want_qty >= 3
        assert self.traits is not None
        fair_enough = offer.give_qty >= offer.want_qty * (1 + self.traits.greed)
        return (hungry_for_it or needed_ingredient or spare) and (fair_enough or hungry_for_it)

    def _maybe_gift(self, obs: Observation) -> Action | None:
        assert self.traits is not None
        me = obs.me
        if me.count("food") < 3 or me.needs.satiety < 60:
            return None
        hungry_here = [
            a
            for a in obs.others_here
            if obs.tick - self.hungry_seen.get(a, -999) <= 3
            and obs.tick - self.last_gift.get(a, -999) >= GIFT_COOLDOWN
        ]
        for other in self._by_affection(hungry_here, obs):
            fondness = me.relationships[other].score if other in me.relationships else 0
            if self.traits.generosity > 0.5 or fondness >= 15:
                self.hungry_seen.pop(other, None)
                self.last_gift[other] = obs.tick
                return Give(to=other, item="food", qty=1, thought="they looked hungry")
        return None

    def _feed(self, obs: Observation) -> Action:
        me, rules = obs.me, obs.rules
        craftable = [
            n
            for n, r in rules.recipes.items()
            if all(me.count(i) >= q for i, q in r.inputs.items())
        ]
        if craftable:
            return Craft(recipe=max(craftable, key=lambda n: rules.nutrition.get(n, 0)))
        edible = [i for i in me.inventory if i in rules.nutrition]
        if edible:
            return Consume(item=max(edible, key=lambda i: rules.nutrition[i]))
        if obs.resources_here.get("food", 0) > 0:
            return Gather(item="food")
        goods = [i for i, n in me.inventory.items() if n >= 2 and i not in rules.nutrition]
        if obs.my_offers:
            return Wait(thought="waiting for an answer")
        if goods:
            item = max(goods, key=lambda i: (me.count(i), i))
            sellers = self._known_holders_here("food", obs)
            if sellers:
                assert self.traits is not None
                price = 2 if self.traits.greed < 0.5 else 1
                return OfferTrade(
                    to=sellers[0],
                    give_item=item,
                    give_qty=min(me.count(item), price + (me.needs.satiety < 25)),
                    want_item="food",
                    want_qty=1,
                    thought="I need food",
                )
            if obs.others_here and self.rng.random() < 0.5:
                return Say(
                    to=self.rng.choice(obs.others_here),
                    message=f"I need food. I have {me.count(item)} {item} to trade.",
                )
            if obs.location != self.market:
                return self._walk_to(obs, self.market)
        return self._walk_to_nearest(obs, self.food_spots)

    def _maybe_sell(self, obs: Observation) -> Action | None:
        assert self.traits is not None
        me = obs.me
        surplus = me.count("food") - (4 + int(4 * self.traits.greed))
        if surplus <= 0:
            return None
        if obs.location != self.market:
            return self._walk_to(obs, self.market) if self.rng.random() < 0.08 else None
        if obs.my_offers or not obs.others_here:
            return None
        wanted = [i for r in obs.rules.recipes.values() for i in r.inputs if i != "food"]
        for item in sorted(set(wanted), key=me.count):
            buyers = self._known_holders_here(item, obs)
            if buyers:
                return OfferTrade(
                    to=buyers[0],
                    give_item="food",
                    give_qty=1,
                    want_item=item,
                    want_qty=1 + round(2 * self.traits.greed),
                    thought=f"I have spare food and want {item}",
                )
        return Say(
            to=self.rng.choice(obs.others_here),
            message=f"I have {me.count('food')} food to trade.",
        )

    def _maybe_chat(self, obs: Observation) -> Action | None:
        assert self.traits is not None
        if not obs.others_here or self.rng.random() >= 0.2 * self.traits.sociability:
            return None
        partner = self.rng.choice(obs.others_here)
        goods = [(n, i) for i, n in obs.me.inventory.items() if n >= 3]
        if goods:
            n, item = max(goods)
            return Say(to=partner, message=f"I have {n} {item} to trade.")
        return Say(to=partner, message=self.rng.choice(SMALL_TALK))

    def _work(self, obs: Observation) -> Action:
        if obs.location != self.work_location:
            return self._walk_to(obs, self.work_location)
        available = sorted(i for i, n in obs.resources_here.items() if n > 0)
        return Gather(item=available[0]) if available else Wait()

    @staticmethod
    def _walk_to(obs: Observation, target: str) -> Action:
        path = shortest_path(obs.town_map, obs.location, target)
        return Move(to=path[0]) if path else Wait()

    def _walk_to_nearest(self, obs: Observation, targets: tuple[str, ...]) -> Action:
        paths = [shortest_path(obs.town_map, obs.location, t) for t in targets]
        paths = [p for p in paths if p]
        if obs.location in targets or not paths:
            return Wait(thought="waiting for food to regrow")
        return Move(to=min(paths, key=len)[0])
