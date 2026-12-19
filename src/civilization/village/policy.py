"""Decision policies. The engine only needs `decide(observation) -> Decision`.

`RoutinePolicy` is the deterministic mock for development and tests (spec §15): it eats when
hungry, rests when tired, works, and barters for what its job can't produce (food for the
lumberjack and toolmaker, wood for the toolmaker, tools for the farmer). The rules depend on
needs and occupation only, never on personality: it is scaffolding that exercises the
mechanics, not the citizens' real behaviour, which comes from the LLM policy.
"""

import math
from typing import Protocol

from civilization.village.actions import (
    AcceptTrade,
    Consume,
    Decision,
    MoveTo,
    ProposeTrade,
    RejectTrade,
    Rest,
    Wait,
    Work,
)
from civilization.village.memory import BeliefDraft, ReflectionContext
from civilization.village.model import WORKPLACE, Items
from civilization.village.observation import Observation, PublicCitizen
from civilization.village.reflection import mock_reflect


class Policy(Protocol):
    def decide(self, observation: Observation) -> Decision: ...


class RoutinePolicy:
    def __init__(self) -> None:
        self.forest_empty_on_day: int | None = None  # remembered so it doesn't walk back and forth
        self.proposed_on_day: dict[str, int] = {}  # partner -> day of my last offer to them

    def reflect(self, ctx: ReflectionContext) -> list[BeliefDraft]:
        return mock_reflect(ctx)

    def decide(self, obs: Observation) -> Decision:
        me, rules = obs.me, obs.rules
        if obs.visible_stock.get("wood") == 0:
            self.forest_empty_on_day = obs.day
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
        if me.occupation == "toolmaker" and me.count("wood") < rules.tool_wood_cost:
            return self._idle(obs, "I have no wood to make tools.")
        if me.occupation == "lumberjack" and self.forest_empty_on_day == obs.day:
            return self._idle(obs, "The forest is empty; waiting for it to regrow.")
        work_site = WORKPLACE[me.occupation]
        if obs.location != work_site:
            return Decision(action=MoveTo(destination_id=work_site), summary="Heading to work.")
        return Decision(action=Work(), summary="Working.")

    # --- barter -------------------------------------------------------------------

    def _answer_offers(self, obs: Observation) -> Decision | None:
        """Accept an affordable offer once the proposer is close; reject unaffordable ones."""
        me = obs.me
        for offer in obs.offers_for_me:
            reserve = 2 if me.occupation == "farmer" else 0
            affordable = all(
                me.count(item) - (reserve if item == "food" else 0) >= n
                for item, n in offer.requests.nonzero().items()
            )
            if not affordable:
                return Decision(
                    action=RejectTrade(offer_id=offer.id), summary="I can't spare that."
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
        partner_job, gives, requests = want
        partner = next((p for p in obs.citizens if p.occupation == partner_job), None)
        if partner is None:
            return None
        pending = [o for o in obs.my_offers if o.recipient == partner.id]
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
        me, rules = obs.me, obs.rules
        if me.occupation != "farmer" and me.count("food") <= 1:
            if me.occupation == "lumberjack" and me.count("wood") >= 3:
                return "farmer", Items(wood=3), Items(food=3)
            if me.count("tools") >= 1:
                return "farmer", Items(tools=1), Items(food=3)
        if me.occupation == "toolmaker" and me.count("wood") < rules.tool_wood_cost:
            if me.count("tools") >= 1:
                return "lumberjack", Items(tools=1), Items(wood=4)
        if me.occupation == "farmer" and me.count("tools") == 0 and me.equipped_tool_uses == 0:
            if me.count("food") >= 8:
                return "toolmaker", Items(food=3), Items(tools=1)
        return None

    @staticmethod
    def _person(obs: Observation, cid: str) -> PublicCitizen | None:
        return next((p for p in obs.citizens if p.id == cid), None)

    @staticmethod
    def _idle(obs: Observation, reason: str) -> Decision:
        if obs.location != obs.me.home:
            return Decision(action=MoveTo(destination_id=obs.me.home), summary=reason)
        return Decision(action=Wait(duration=obs.ticks_per_day // 4), summary=reason)
