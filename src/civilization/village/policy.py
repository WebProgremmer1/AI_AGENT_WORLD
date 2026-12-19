"""Decision policies. The engine only needs `decide(observation) -> Decision`.

`RoutinePolicy` is the deterministic mock for development and tests (spec §15): it eats when
hungry, rests when tired, works, and barters for what its job can't produce (food for the
lumberjack and toolmaker, wood for the toolmaker, tools for the farmer). The rules depend on
needs and occupation only, never on personality: it is scaffolding that exercises the
mechanics, not the citizens' real behaviour, which comes from the LLM policy.

Two light reactions make shocks visible without a model (spec M3, labelled "(scripted)"):
it counters an offer for less when giving what's asked would leave it short, and it stops
proposing for the rest of the day to someone who let its last two offers expire. Both depend
only on its own stock and history, never on personality or on which event is happening.
"""

import math
from typing import Protocol

from civilization.village.actions import (
    AcceptTrade,
    Consume,
    CounterTrade,
    Decision,
    MoveTo,
    ProposeTrade,
    RejectTrade,
    Rest,
    Wait,
    Work,
)
from civilization.village.memory import BeliefDraft, ReflectionContext
from civilization.village.model import Items
from civilization.village.observation import Observation, PublicCitizen
from civilization.village.reflection import mock_reflect


class Policy(Protocol):
    def decide(self, observation: Observation) -> Decision: ...


class RoutinePolicy:
    def __init__(self) -> None:
        self.forest_empty_on_day: int | None = None  # remembered so it doesn't walk back and forth
        self.proposed_on_day: dict[str, int] = {}  # partner -> day of my last offer to them
        self.expired_streak: dict[str, int] = {}  # partner -> my offers to them expired in a row
        self.skip_until_day: dict[str, int] = {}  # partner -> don't propose before this day
        self.seen_event_id = 0

    STATE = (
        "forest_empty_on_day",
        "proposed_on_day",
        "expired_streak",
        "skip_until_day",
        "seen_event_id",
    )

    def state(self) -> dict:
        return {name: getattr(self, name) for name in self.STATE}

    def load_state(self, data: dict) -> None:
        for name in self.STATE:
            if name in data:
                setattr(self, name, data[name])

    def reflect(self, ctx: ReflectionContext) -> list[BeliefDraft]:
        return mock_reflect(ctx)

    def decide(self, obs: Observation) -> Decision:
        me, rules = obs.me, obs.rules
        if obs.visible_stock.get("wood") == 0:
            self.forest_empty_on_day = obs.day
        if pause := self._track_answers(obs):
            return pause
        if answer := self._answer_offers(obs):
            return answer
        if me.needs.hunger >= rules.hungry_at and me.count("food") > 0:
            return Decision(action=Consume(amount=1), summary="I'm hungry, so I eat.")
        if me.needs.energy < rules.min_work_energy + rules.work_energy_cost:
            if obs.location != me.home:
                return Decision(action=MoveTo(destination_id=me.home), summary="Tired; going home.")
            ticks = math.ceil((100 - me.needs.energy) / rules.rest_energy_per_tick)
            return Decision(action=Rest(duration=ticks), summary="Resting until I'm fresh.")
        if trade := self._seek_trade(obs):
            return trade
        job = obs.jobs[me.occupation]
        if job.inputs.get("wood", 0) > me.count("wood"):
            return self._idle(obs, f"I have no wood to make {job.product}.")
        if job.draws_from_forest and self.forest_empty_on_day == obs.day:
            return self._idle(obs, "The forest is empty; waiting for it to regrow.")
        work_site = job.workplace
        if obs.location != work_site:
            return Decision(action=MoveTo(destination_id=work_site), summary="Heading to work.")
        return Decision(action=Work(), summary="Working.")

    # --- barter -------------------------------------------------------------------

    def _track_answers(self, obs: Observation) -> Decision | None:
        """Count my offers that expired in a row per partner; pause after two."""
        pause = None
        for e in obs.recent_results:
            if e.id <= self.seen_event_id or e.target is None:
                continue
            mine = e.actor == obs.me.id
            if e.type == "trade_expired" and mine:
                streak = self.expired_streak.get(e.target, 0) + 1
                self.expired_streak[e.target] = streak
                if streak >= 2:
                    self.expired_streak[e.target] = 0
                    self.skip_until_day[e.target] = obs.day + 1
                    name = self._name(obs, e.target)
                    pause = Decision(
                        action=Wait(duration=2),
                        summary=f"(scripted) {name} let my last two offers expire; "
                        "I'll try again tomorrow.",
                    )
            elif e.type in ("trade_accepted", "trade_rejected", "trade_countered"):
                # the partner answered (or I answered them): the streak is broken
                self.expired_streak[e.actor if not mine else e.target] = 0
        self.seen_event_id = max([self.seen_event_id] + [e.id for e in obs.recent_results])
        return pause

    def _answer_offers(self, obs: Observation) -> Decision | None:
        """Accept an affordable offer once the proposer is close; reject unaffordable ones;
        counter for less when giving what's asked would leave me short."""
        me = obs.me
        for offer in obs.offers_for_me:
            reserve = 2 if obs.jobs[me.occupation].product == "food" else 0
            affordable = all(
                me.count(item) - (reserve if item == "food" else 0) >= n
                for item, n in offer.requests.nonzero().items()
            )
            if not affordable:
                return Decision(
                    action=RejectTrade(offer_id=offer.id), summary="I can't spare that."
                )
            if offer.parent_id is None and (short := self._scarce(obs, offer.requests)):
                item, ask = short
                gives = offer.requests.model_copy(update={item: ask})
                return Decision(
                    action=CounterTrade(offer_id=offer.id, gives=gives, requests=offer.gives),
                    summary=f"(scripted) {item.capitalize()} is scarce for me, so I can only "
                    f"give {gives.describe()} for {offer.gives.describe()}.",
                )
            proposer = self._person(obs, offer.proposer)
            if proposer is not None and proposer.distance <= obs.rules.trade_distance:
                return Decision(action=AcceptTrade(offer_id=offer.id), summary="A fair exchange.")
        return None

    def _seek_trade(self, obs: Observation) -> Decision | None:
        """If I need something my job can't make, offer my own goods to someone who makes it."""
        want = self._want(obs)
        if want is None:
            return None
        item, gives, requests = want
        partner = next((p for p in obs.citizens if obs.jobs[p.occupation].product == item), None)
        if partner is None:
            return None
        pending = [o for o in obs.my_offers if o.recipient == partner.id]
        if not pending and self.skip_until_day.get(partner.id, 0) > obs.day:
            return None
        if not pending:
            if self.proposed_on_day.get(partner.id) == obs.day:
                return None  # one offer per partner per day
            self.proposed_on_day[partner.id] = obs.day
            return Decision(
                action=ProposeTrade(recipient_id=partner.id, gives=gives, requests=requests),
                summary=f"I need {requests.describe()}; offering {gives.describe()}.",
            )
        if partner.distance <= obs.rules.trade_distance:
            return Decision(
                action=Wait(duration=2), summary=f"Waiting for {partner.name}'s answer."
            )
        if partner.location and partner.location != obs.location:
            return Decision(
                action=MoveTo(destination_id=partner.location),
                summary=f"Going to meet {partner.name}.",
            )
        return Decision(action=Wait(duration=2), summary=f"Waiting for {partner.name} to stop.")

    @staticmethod
    def _want(obs: Observation) -> tuple[str, Items, Items] | None:
        """The item I'm short of, what I'd give, and what I'd ask for."""
        me = obs.me
        job = obs.jobs[me.occupation]
        if job.product != "food" and me.count("food") <= 1:
            if job.product == "wood" and me.count("wood") >= 3:
                return "food", Items(wood=3), Items(food=3)
            if me.count("tools") >= 1:
                return "food", Items(tools=1), Items(food=3)
        if job.inputs.get("wood", 0) > me.count("wood"):
            if me.count("tools") >= 1:
                return "wood", Items(tools=1), Items(wood=4)
        if job.product == "food" and me.count("tools") == 0 and me.equipped_tool_uses == 0:
            if me.count("food") >= 8:
                return "tools", Items(food=3), Items(tools=1)
        return None

    @staticmethod
    def _scarce(obs: Observation, requests: Items) -> tuple[str, int] | None:
        """The first requested item that would leave me below my reserve, and a halved ask."""
        me = obs.me
        job = obs.jobs[me.occupation]
        reserve = {
            "food": 6 if job.product == "food" else 1,
            "wood": job.inputs.get("wood", 0),
            "tools": 0,
        }
        for item, n in requests.nonzero().items():
            if n >= 2 and me.count(item) - n < reserve[item]:
                return item, max(1, n // 2)
        return None

    @staticmethod
    def _name(obs: Observation, cid: str) -> str:
        person = next((p for p in obs.citizens if p.id == cid), None)
        return person.name if person else cid

    @staticmethod
    def _person(obs: Observation, cid: str) -> PublicCitizen | None:
        return next((p for p in obs.citizens if p.id == cid), None)

    @staticmethod
    def _idle(obs: Observation, reason: str) -> Decision:
        if obs.location != obs.me.home:
            return Decision(action=MoveTo(destination_id=obs.me.home), summary=reason)
        return Decision(action=Wait(duration=obs.ticks_per_day // 4), summary=reason)
