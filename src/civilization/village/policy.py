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

In a survival village (docs/survival.md) it also does winter chores by need: warming up,
resting while ill, the healer's rounds, then (in autumn and winter) repairs, firewood,
insulation and preserving, in the order its clan's winter plan puts first. Personality
enters through the dilemmas (the plan, rationing, hidden food, shelter, isolation, triage).
"""

import math
from typing import Protocol

from civilization.village.actions import (
    AcceptTrade,
    AnswerContract,
    AnyAction,
    AskForHelp,
    Build,
    CancelTrade,
    Care,
    Consume,
    ContactResponse,
    Contribute,
    CounterTrade,
    Decision,
    Deliver,
    Deposit,
    DrawRation,
    GatherWood,
    GiveGift,
    InsulateHome,
    MoveTo,
    PrepareMedicine,
    Preserve,
    ProposeContract,
    ProposeTrade,
    Quarry,
    RejectTrade,
    Repair,
    RepairHome,
    Rest,
    SendMessage,
    StockFirewood,
    Train,
    Treat,
    Vote,
    Wait,
    Work,
)
from civilization.village.dilemmas import Dilemma, scripted_answer
from civilization.village.memory import BeliefDraft, ReflectionContext
from civilization.village.model import Items, TradeOffer
from civilization.village.observation import Observation, PublicCitizen
from civilization.village.reflection import mock_reflect
from civilization.village.world_events import society_rules


class Policy(Protocol):
    """A policy may also define `answer(dilemma) -> (option id, reason)`. The engine
    answers with `scripted_answer` for policies that don't."""

    def decide(self, observation: Observation) -> Decision: ...


class RoutinePolicy:
    def __init__(self) -> None:
        self.forest_empty_on_day: int | None = None  # remembered so it doesn't walk back and forth
        self.proposed_on_day: dict[str, int] = {}  # partner -> day of my last offer to them
        self.expired_streak: dict[str, int] = {}  # partner -> my offers to them expired in a row
        self.skip_until_day: dict[str, int] = {}  # partner -> don't propose before this day
        self.shared_day = -1
        self.seen_event_id = 0
        self.cared_day: dict[str, int] = {}  # patient -> day I last looked after them

    STATE = (
        "forest_empty_on_day",
        "proposed_on_day",
        "expired_streak",
        "skip_until_day",
        "shared_day",
        "seen_event_id",
        "cared_day",
    )

    def state(self) -> dict:
        return {name: getattr(self, name) for name in self.STATE}

    def load_state(self, data: dict) -> None:
        for name in self.STATE:
            if name in data:
                setattr(self, name, data[name])

    def reflect(self, ctx: ReflectionContext) -> list[BeliefDraft]:
        return mock_reflect(ctx)

    def answer(self, dilemma: Dilemma) -> tuple[str, str]:
        return scripted_answer(dilemma), "scripted"

    def decide(self, obs: Observation) -> Decision:
        me, rules = obs.me, obs.rules
        if obs.visible_stock.get("wood") == 0:
            self.forest_empty_on_day = obs.day
        if len(obs.citizens) > 2:
            for offer in obs.my_offers:
                if any(me.count(i) < n for i, n in offer.gives.nonzero().items()):
                    return Decision(
                        action=CancelTrade(offer_id=offer.id),
                        summary="Withdrawing an offer I can no longer supply.",
                    )
        if agreement := self._agreements(obs):
            return agreement
        if obs.community.get("ballot") and not obs.voted:
            stock = obs.community["forest_stock"]
            workers = sum(obs.jobs[p.occupation].draws_from_forest for p in [me, *obs.citizens])
            demand = sum(obs.jobs[p.occupation].inputs.get("wood", 0) for p in [me, *obs.citizens])
            if stock <= rules.woodlot_capacity // 4 or any(
                e.type == "wood_shortage" for e in obs.active_events
            ):
                limit, reason = 1, "Conserve the depleted forest"
            elif obs.community.get("storm") or (
                demand and stock >= rules.woodlot_capacity * 2 // 3
            ):
                limit, reason = 3, "Supply repairs and workshop demand"
            else:
                limit = max(1, min(3, math.ceil(rules.woodlot_regrowth / max(1, workers))))
                reason = "Match daily regrowth"
            return Decision(
                action=Vote(limit=limit, day=obs.day),
                summary=f"{reason} ({stock} wood, {workers} cutters, demand {demand}/round).",
            )
        if pause := self._track_answers(obs):
            return pause
        if answer := self._answer_offers(obs):
            return answer
        if me.needs.hunger >= rules.hungry_at and me.count("food") > 0:
            return Decision(action=Consume(amount=1), summary="I'm hungry, so I eat.")
        if group_move := self._group_store(obs):
            return group_move
        if plea := self._ask_for_help(obs):
            return plea
        if chore := self._survival(obs):
            return chore
        if me.needs.energy < rules.min_work_energy + rules.work_energy_cost:
            if obs.location != me.home:
                return Decision(action=MoveTo(destination_id=me.home), summary="Tired; going home.")
            ticks = math.ceil((100 - me.needs.energy) / rules.rest_energy_per_tick)
            return Decision(action=Rest(duration=ticks), summary="Resting until I'm fresh.")
        job = obs.jobs[me.occupation]
        if obs.construction:
            possible = [site for site, cost in obs.construction.items() if me.count("wood") >= cost]
            priorities = (
                [job.workplace, me.home]
                if job.product == "food"
                else [
                    me.home,
                    job.workplace,
                ]
            )
            if not job.draws_from_forest or me.count("wood") >= 5:
                priorities.extend(possible)
            target = next((site for site in priorities if site in possible), None)
            if target:
                action = (
                    Build(site=target) if obs.location == target else MoveTo(destination_id=target)
                )
                return Decision(action=action, summary="Working on a settlement building.")
            forest = obs.building_forest
            needs_wood = (
                any(
                    site in obs.construction and me.count("wood") < obs.construction[site]
                    for site in priorities
                )
                or me.count("wood") < 2
            )
            if forest and needs_wood and not job.draws_from_forest:
                if obs.location != forest:
                    return Decision(
                        action=MoveTo(destination_id=forest),
                        summary="Going to gather building wood.",
                    )
                if obs.available.get("gather_wood") == "ready":
                    return Decision(action=GatherWood(), summary="Gathering wood before building.")

        if (
            rules.training_ticks
            and not me.count("food")
            and me.needs.hunger >= rules.hungry_at
            and job.product != "food"
            and not obs.contracts
        ):
            # Retrain only after sustained hunger, at an actual food workplace.
            options = [
                (name, j) for name, j in obs.jobs.items() if j.product == "food" and not j.inputs
            ]
            if options:
                name, target = min(options, key=lambda pair: pair[1].workplace != job.workplace)
                if obs.location != target.workplace:
                    return Decision(
                        action=MoveTo(destination_id=target.workplace),
                        summary="(scripted) Going to learn to produce food.",
                    )
                return Decision(
                    action=Train(occupation=name),
                    current_goal="Secure a food supply through work.",
                    summary="(scripted) Hunger prompted me to retrain.",
                )
        if me.return_job and obs.community.get("recovery") == me.id and not obs.contracts:
            target = obs.jobs[me.return_job].workplace
            return Decision(
                action=Train(occupation=me.return_job)
                if obs.location == target
                else MoveTo(destination_id=target),
                summary=f"Meals have stabilized. Returning to work as a {me.return_job}.",
            )
        if contact := self._contact(obs):
            return contact
        if project := self._community(obs):
            return project
        if trade := self._seek_trade(obs):
            return trade
        if to_store := self._seek_store(obs):
            return to_store
        if job.service == "merchant" or (
            job.service == "builder"
            and (obs.community.get("sheltered") or me.count("wood") < 2 or not me.count("tools"))
        ):
            market = obs.local_places.get("market", "market")
            if obs.location != market:
                return Decision(action=MoveTo(destination_id=market), summary="Going to market.")
            return Decision(action=Wait(duration=4), summary="Waiting for offers at market.")
        if obs.community.get("storm") and obs.places[job.workplace].kind == "workshop":
            return Decision(action=Wait(duration=3), summary="Waiting for workshop repairs.")
        if (
            job.draws_from_forest
            and rules.forest_limit
            and me.harvested_today >= rules.forest_limit
        ):
            return self._idle(obs, "I've gathered my share for today.")
        if any(me.count(item) < n for item, n in job.inputs.items()):
            return self._idle(obs, f"I lack inputs to make {job.product}.")
        if job.draws_from_forest and self.forest_empty_on_day == obs.day:
            return self._idle(obs, "The forest is empty; waiting for it to regrow.")
        work_site = job.workplace
        unavailable = obs.available.get("work", "ready")
        if unavailable in {
            "the crop is still growing",
            "the weather prevents growing crops",
            "the workplace has not been built",
            "recovering from a weather injury",
        }:
            return self._idle(obs, unavailable.capitalize() + ".")
        if obs.location != work_site:
            return Decision(action=MoveTo(destination_id=work_site), summary="Heading to work.")
        return Decision(action=Work(), summary="Working.")

    @staticmethod
    def _ask_for_help(obs: Observation) -> Decision | None:
        """Version 4: hungry with nothing to eat, ask my group's leader first, then the
        villager I like best. One open request at a time, one request a day, and never
        someone who refused me lately."""
        me = obs.me
        if (
            not society_rules(obs.rules_version)
            or me.needs.hunger < obs.rules.hungry_at
            or me.count("food")
            or any(
                not r.answered or r.tick // obs.ticks_per_day == obs.day
                for r in obs.my_help_requests
            )
        ):
            return None
        asked = {r.helper for r in obs.my_help_requests} | set(obs.refused_me)
        others = sorted(p.id for p in obs.citizens if p.id != me.id)
        order: list[str] = []
        group = obs.my_group
        if group is not None and group.leader != me.id and group.leader in others:
            order.append(group.leader)
        order += sorted(
            others,
            key=lambda cid: -(obs.relationships[cid].affinity if cid in obs.relationships else 0),
        )
        target = next((cid for cid in order if cid not in asked), None)
        if target is None:
            return None
        return Decision(
            action=AskForHelp(to=target, food=1),
            summary="(scripted) Hungry with nothing to eat, so I ask for help.",
        )

    @staticmethod
    def _seek_store(obs: Observation) -> Decision | None:
        """Version 4: hungry, out of food, no trade and no pantry meal: walk to the nearest
        other group store (until I have faced the choice there today)."""
        me = obs.me
        if (
            not society_rules(obs.rules_version)
            or me.needs.hunger < obs.rules.hungry_at
            or me.count("food")
            or obs.community.get("pantry", 0)
            or me.theft_day == obs.day
        ):
            return None
        own = obs.my_group.store_door if obs.my_group else None
        doors = {
            building: obs.places[building].door
            for building in obs.stores.values()
            if building != own and building in obs.places
        }
        if not doors or obs.location in doors:
            return None
        nearest = min(
            sorted(doors), key=lambda b: abs(doors[b][0] - me.x) + abs(doors[b][1] - me.y)
        )
        return Decision(
            action=MoveTo(destination_id=nearest),
            summary="(scripted) Hungry with nothing left to try, so I go to a food store.",
        )

    @staticmethod
    def _group_store(obs: Observation) -> Decision | None:
        """Version 4: deposit spare food at my group's store; when hungry and empty-handed,
        draw from it."""
        group, me = obs.my_group, obs.me
        if not society_rules(obs.rules_version) or group is None:
            return None
        at_store = obs.location == group.store_door
        spare = me.count("food") - (3 + round(5 * me.traits.generosity))
        if at_store and spare > 0:
            return Decision(
                action=Deposit(food=spare), summary="(scripted) Adding spare food to our store."
            )
        if (
            me.needs.hunger >= obs.rules.hungry_at
            and not me.count("food")
            and group.store_food > 0
            and me.drawn_today < group.ration_per_day
            and group.barred.get(me.id, 0) <= obs.tick
            and not (obs.survival and obs.survival["ration_block"])
        ):
            if not at_store:
                return Decision(
                    action=MoveTo(destination_id=group.store_door),
                    summary="(scripted) Going to our store for a ration.",
                )
            return Decision(action=DrawRation(), summary="(scripted) Drawing my ration.")

    def _survival(self, obs: Observation) -> Decision | None:
        """Winter chores, by need (see the module docstring)."""
        sv = obs.survival
        if not sv:
            return None
        me, rules = obs.me, obs.rules
        shelter = sv["shelter"]
        bed = shelter["id"] if shelter else me.home

        def at(place: str, action: AnyAction, summary: str) -> Decision:
            if obs.location != place:
                return Decision(action=MoveTo(destination_id=place), summary=summary)
            return Decision(action=action, summary=summary)

        rest = Rest(duration=min(rules.max_duration, 10))
        if sv["cold_band"] in ("very cold", "freezing") and (
            obs.location != bed or (shelter and shelter["warmth"] != "cold")
        ):
            return at(bed, rest, f"(scripted) I'm {sv['cold_band']}; warming up indoors.")
        if sv["work_block"] and sv["work_block"] != "too weak to work":
            return at(bed, rest, f"(scripted) Resting at home: {sv['work_block']}.")
        if sv["health"] < 40:
            return at(bed, rest, "(scripted) Too weak to work; resting.")
        if sv["healer"] and (rounds := self._healer(obs, sv)):
            return rounds
        if care := self._care(obs, sv):
            return care
        if sv["fresh_spoiling_soon"] and me.count("wood") >= sv["costs"]["preserve_wood"]:
            food = min(sv["costs"]["preserve_batch"], me.count("food"))
            if food:
                return at(bed, Preserve(food=food), "(scripted) Preserving food before it spoils.")
        prepare = sv["days_until_winter"] <= rules.survival.season_days if rules.survival else False
        if not prepare or not shelter or me.needs.energy < rules.min_work_energy + 10:
            return None
        order = [sv["plan"] or sv["own_priority"], "repairs", "firewood", "preserve"]
        for chore in dict.fromkeys(order):
            if step := self._chore(obs, sv, chore):
                return step
        return None

    def _chore(self, obs: Observation, sv: dict, chore: str) -> Decision | None:
        me = obs.me
        shelter, costs = sv["shelter"], sv["costs"]
        bed = shelter["id"]
        home_damaged = shelter["damaged"] and not shelter["guest"]

        def at(place: str, action: AnyAction, summary: str) -> Decision:
            if obs.location != place:
                return Decision(action=MoveTo(destination_id=place), summary=summary)
            return Decision(action=action, summary=summary)

        if chore == "repairs" and home_damaged:
            if me.count("wood") >= costs["repair_wood"]:
                return at(bed, RepairHome(house_id=bed), "(scripted) Mending my house for winter.")
            return self._fetch_wood(obs, "(scripted) Getting wood to mend my house.")
        if chore == "firewood":
            short = shelter["target_woodpile"] - shelter["woodpile"]
            if short <= 0 or home_damaged:
                if not home_damaged and shelter["insulation"] < shelter["max_insulation"]:
                    if me.count("wood") >= costs["insulate_wood"]:
                        return at(
                            bed, InsulateHome(house_id=bed), "(scripted) Insulating my house."
                        )
                return None
            if me.count("wood"):
                keep = 0 if obs.jobs[me.occupation].product != "tools" else 1
                wood = min(20, max(1, me.count("wood") - keep), short)
                return at(bed, StockFirewood(wood=wood), "(scripted) Stacking firewood for winter.")
            return self._fetch_wood(obs, "(scripted) Fetching firewood for winter.")
        if chore == "preserve":
            spare = me.count("food") - 2
            if spare > 0 and me.count("wood") >= costs["preserve_wood"]:
                food = min(costs["preserve_batch"], spare)
                return at(bed, Preserve(food=food), "(scripted) Smoking food to keep for winter.")
        return None

    def _fetch_wood(self, obs: Observation, summary: str) -> Decision | None:
        forest = obs.building_forest
        if not forest:
            return None
        if obs.rules.forest_limit and obs.me.harvested_today >= obs.rules.forest_limit:
            return None
        if obs.location != forest:
            if self.forest_empty_on_day == obs.day:
                return None
            return Decision(action=MoveTo(destination_id=forest), summary=summary)
        if obs.available.get("gather_wood") != "ready":
            return None
        return Decision(action=GatherWood(), summary=summary)

    def _healer(self, obs: Observation, sv: dict) -> Decision | None:
        patient = sv["assigned_patient"] or (sv["untreated"][0] if sv["untreated"] else None)
        if patient and sv["medicine"]:
            return self._visit(
                obs, patient, Treat(patient_id=patient), "(scripted) Treating a patient."
            )
        if sv["herbs"] and sv["medicine"] < (3 if sv["season"] == "autumn" else 1):
            forest = obs.building_forest
            if forest:
                if obs.location != forest:
                    return Decision(
                        action=MoveTo(destination_id=forest),
                        summary="(scripted) Gathering herbs for medicine.",
                    )
                return Decision(action=PrepareMedicine(), summary="(scripted) Preparing medicine.")
        return None

    def _care(self, obs: Observation, sv: dict) -> Decision | None:
        """Look after a sick housemate once a day (the healer does rounds for everyone)."""
        shelter = sv["shelter"]
        if not shelter:
            return None
        housemates = {
            p.id for p in obs.citizens if p.location == shelter["id"] and p.activity == "resting"
        }
        targets = (
            sv["visibly_sick"]
            if sv["healer"]
            else [p for p in sv["visibly_sick"] if p in housemates]
        )
        for patient in targets:
            if self.cared_day.get(patient) == obs.day:
                continue
            visit = self._visit(
                obs,
                patient,
                Care(patient_id=patient),
                "(scripted) Looking after someone who is sick.",
            )
            if visit and isinstance(visit.action, Care):
                self.cared_day[patient] = obs.day
            if visit:
                return visit
        return None

    @staticmethod
    def _visit(obs: Observation, patient: str, action: AnyAction, summary: str) -> Decision | None:
        them = next((p for p in obs.citizens if p.id == patient), None)
        if them is None:
            return None
        if them.distance <= obs.rules.trade_distance:
            return Decision(action=action, summary=summary)
        if them.location:
            return Decision(action=MoveTo(destination_id=them.location), summary=summary)
        return None

    def _contact(self, obs: Observation) -> Decision | None:
        context = obs.first_contact
        if not context or not context["pass_open"]:
            return None
        me = obs.me
        for other in context["nearby_visitors"]:
            relation = obs.relationships.get(other)
            trust = relation.trust if relation else 0
            if trust < -12 and me.traits.risk_tolerance >= 0.55:
                choice = "threaten"
            elif other in context["warnings"] and trust <= 0 and me.traits.risk_tolerance < 0.4:
                choice = "leave"
            elif trust >= 0 and me.traits.sociability >= 0.5:
                choice = "greet"
            elif me.traits.curiosity >= 0.5:
                choice = "observe"
            else:
                choice = "leave"
            return Decision(action=ContactResponse(choice=choice, visitor=other))
        if context["unshared_warnings"] and me.traits.risk_tolerance < 0.45:
            if any(
                p.id in obs.nearby and p.id not in context["known_visitors"] for p in obs.citizens
            ):
                return Decision(
                    action=ContactResponse(
                        choice="warn",
                        visitor=context["unshared_warnings"][0],
                    )
                )
        destination = context["explore_destination"]
        interval = max(1, obs.ticks_per_day // 2)
        if (
            destination
            and obs.location != destination
            and me.traits.curiosity >= 0.55
            and me.needs.energy >= 45
            and me.count("food") >= 2
            and (obs.tick + sum(map(ord, me.id))) % interval < 3
        ):
            return Decision(
                action=MoveTo(destination_id=destination), summary="Exploring the mountain route."
            )
        return None

    def _community(self, obs: Observation) -> Decision | None:
        me = obs.me
        job = obs.jobs[me.occupation]
        workshop = obs.local_places.get("workshop", "workshop")
        quarry = obs.local_places.get("quarry", "quarry")
        market = obs.local_places.get("market", "market")
        if obs.community.get("storm") and quarry not in obs.places and workshop in obs.places:
            builders = [p for p in obs.citizens if obs.jobs[p.occupation].service == "builder"]
            if job.draws_from_forest and me.count("wood") >= 2 and builders:
                builder = builders[0]
                if builder.distance <= obs.rules.trade_distance:
                    return Decision(
                        action=GiveGift(recipient_id=builder.id, items=Items(wood=2)),
                        summary="Bringing wood for workshop repairs.",
                    )
                if obs.location != workshop:
                    return Decision(
                        action=MoveTo(destination_id=workshop),
                        summary="Taking repair wood to the workshop.",
                    )
            if job.service == "builder" and not me.count("stone") and me.count("wood") < 2:
                if obs.location != workshop:
                    return Decision(
                        action=MoveTo(destination_id=workshop),
                        summary="Meeting wood suppliers for repairs.",
                    )
                return Decision(action=Wait(duration=2), summary="Waiting for two repair wood.")
        # Anyone can repair. A village without a builder can use a volunteer
        # with materials, even while the former tradespeople are growing food.
        volunteer = not any(obs.jobs[p.occupation].service == "builder" for p in obs.citizens)
        if (
            obs.community.get("storm")
            and workshop in obs.places
            and (
                job.service == "builder"
                or job.workplace == workshop
                or (volunteer and (me.count("wood") >= 2 or me.count("stone") or me.return_job))
            )
        ):
            if me.count("stone") or me.count("wood") >= 2:
                if obs.location == workshop:
                    return Decision(action=Repair(), summary="Repairing the damaged workshop.")
                return Decision(
                    action=MoveTo(destination_id=workshop), summary="Heading to repair."
                )
            if quarry in obs.places:
                if obs.location == quarry:
                    return Decision(action=Quarry(), summary="Gathering repair materials.")
                return Decision(action=MoveTo(destination_id=quarry), summary="Looking for stone.")
        if (
            obs.rules.council
            and obs.day != self.shared_day
            and me.count("food") >= 12
            and obs.community.get("pantry", 0) < len(obs.citizens)
            and not obs.my_offers
            and not obs.contracts
            and market in obs.places
        ):
            if obs.location != market:
                return Decision(
                    action=MoveTo(destination_id=market),
                    summary="Taking spare food to the pantry.",
                )
            self.shared_day = obs.day
            return Decision(action=Contribute(food=2), summary="(scripted) Sharing surplus food.")
        return None

    def _agreements(self, obs: Observation) -> Decision | None:
        """Scripted credit for a nearby worker short of food. Never peek at another stock."""
        me, r = obs.me, obs.rules
        for k in sorted(obs.contracts, key=lambda deal: deal.due_tick):
            if k.status == "pending" and me.id == k.recipient:
                history = obs.relationships.get(k.proposer)
                if k.advance.total() and history and history.trust < 0:
                    return Decision(
                        action=AnswerContract(contract_id=k.id, accept=False),
                        summary="After a broken promise I prefer immediate barter.",
                    )
                can_pay = all(
                    me.count(i) >= n + (2 if i == "food" else 0)
                    for i, n in k.advance.nonzero().items()
                )
                partner = self._person(obs, k.proposer)
                if can_pay and k.advance.total() and partner.distance > r.trade_distance:
                    continue
                return Decision(
                    action=AnswerContract(
                        contract_id=k.id, accept=can_pay and obs.tick < k.due_tick
                    ),
                    summary="(scripted) Checking my reserves before agreeing.",
                )
            if k.proposer != me.id:
                continue
            partner = self._person(obs, k.recipient)
            if k.status == "active":
                if any(me.count(i) < n for i, n in k.delivery.nonzero().items()):
                    continue
                door = obs.stores.get(k.store) if k.store is not None else None
                if door is not None:  # a repayment: into the group's store, if it exists
                    if obs.location == door:
                        return Decision(
                            action=Deliver(contract_id=k.id),
                            summary="(scripted) Repaying the store as I was told to.",
                        )
                    return Decision(
                        action=MoveTo(destination_id=door),
                        summary="(scripted) Going to repay the store.",
                    )
                if partner.distance <= r.trade_distance:
                    return Decision(
                        action=Deliver(contract_id=k.id),
                        summary="(scripted) Delivering the goods I promised.",
                    )
                if partner.location:
                    return Decision(
                        action=MoveTo(destination_id=partner.location),
                        summary="(scripted) Going to deliver my promise.",
                    )
            elif partner.distance <= r.trade_distance:
                return Decision(action=Wait(), summary="Waiting for an answer.")
        job = obs.jobs[me.occupation]
        if (
            (r.scripted_contracts or job.service == "merchant")
            and (job.product not in (None, "food") or job.service == "merchant")
            and me.count("food") <= 1
            and not obs.contracts
            and not obs.my_offers
        ):
            for person in obs.citizens:
                if (
                    person.distance <= r.trade_distance
                    and obs.jobs[person.occupation].product == "food"
                    and self.proposed_on_day.get(person.id) != obs.day
                ):
                    self.proposed_on_day[person.id] = obs.day
                    return Decision(
                        action=ProposeContract(
                            recipient_id=person.id,
                            delivery=Items(**{job.product: min(job.amount, 2)})
                            if job.product
                            else Items(tools=1),
                            advance=Items(food=2),
                            due_tick=obs.tick + 2 * obs.ticks_per_day,
                        ),
                        summary="(scripted) Asking for food against future production.",
                    )
        return None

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
                if e.type == "trade_rejected" and not mine and obs.rules.council:
                    # A tool is optional for food producers. Give a supplier
                    # extra time to restock before asking again.
                    optional = obs.jobs[obs.me.occupation].product == "food"
                    self.skip_until_day[e.actor] = obs.day + (3 if optional else 2)
                # the partner answered (or I answered them): the streak is broken
                self.expired_streak[e.actor if not mine else e.target] = 0
        self.seen_event_id = max([self.seen_event_id] + [e.id for e in obs.recent_results])
        return pause

    @staticmethod
    def _note(obs: Observation, text: str) -> str:
        if (
            len(obs.citizens) > 2
            and obs.me.messages_sent_today < obs.rules.max_messages_per_day
            and len(text) <= obs.rules.max_message_length
        ):
            return text
        return ""

    @staticmethod
    def _meeting(obs: Observation, offer: TradeOffer, sender: str) -> str | None:
        for msg in reversed(obs.conversation):
            if msg.sender == sender and msg.text.startswith(f"{offer.id} agreed at "):
                for place in obs.places.values():
                    if (
                        msg.text
                        == f"{offer.id} agreed at {place.name} before tick {offer.expires_at}."
                    ):
                        return place.id
        return None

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
                    action=RejectTrade(
                        offer_id=offer.id,
                        message=self._note(
                            obs, f"I can't spare {offer.requests.describe()} for {offer.id}."
                        ),
                    ),
                    summary="I can't spare that.",
                )
            if offer.parent_id is None and (short := self._scarce(obs, offer.requests)):
                if len(obs.my_offers) >= obs.rules.max_open_offers:
                    return Decision(
                        action=RejectTrade(offer_id=offer.id),
                        summary="I cannot open another counter-offer.",
                    )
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
            # With no public pantry, confirm at home only so waiting for a
            # visitor does not interrupt a shift in the fields.
            if (
                obs.location
                and proposer
                and len(obs.citizens) > 2
                and (obs.rules.council or obs.location == me.home)
            ):
                if self._meeting(obs, offer, me.id) == obs.location:
                    return Decision(
                        action=Wait(duration=2), summary=f"Waiting here for {proposer.name}."
                    )
                text = self._note(
                    obs,
                    f"{offer.id} agreed at {obs.places[obs.location].name} "
                    f"before tick {offer.expires_at}.",
                )
                if text:
                    return Decision(
                        action=SendMessage(recipient_id=proposer.id, text=text),
                        summary="Confirming a meeting place.",
                    )
        return None

    def _choose_partner(self, obs: Observation, item: str) -> PublicCitizen | None:
        makers = sorted(
            (p for p in obs.citizens if obs.jobs[p.occupation].product == item), key=lambda p: p.id
        )
        if obs.first_contact:
            makers.sort(key=lambda p: p.distance)
        for person in makers:
            if any(o.recipient == person.id for o in obs.my_offers):
                return person
        eligible = [p for p in makers if self.skip_until_day.get(p.id, 0) <= obs.day]
        local = [p for p in eligible if obs.location and p.location == obs.location]
        group = local or eligible
        return group[obs.day % len(group)] if group else None

    def _seek_trade(self, obs: Observation) -> Decision | None:
        """If I need something my job can't make, offer my own goods to someone who makes it."""
        want = self._want(obs)
        if want is None:
            return None
        item, gives, requests = want
        partner = self._choose_partner(obs, item)
        if partner is None:
            return None
        pending = [o for o in obs.my_offers if o.recipient == partner.id]
        if not pending and self.skip_until_day.get(partner.id, 0) > obs.day:
            return None
        if not pending:
            if len(obs.my_offers) >= obs.rules.max_open_offers:
                return None
            if self.proposed_on_day.get(partner.id) == obs.day:
                return None  # one offer per partner per day
            self.proposed_on_day[partner.id] = obs.day
            location = partner.location or obs.jobs[partner.occupation].workplace
            site = obs.places.get(location)
            meeting = site.name if site else "a place we both know"

            return Decision(
                action=ProposeTrade(
                    recipient_id=partner.id,
                    gives=gives,
                    requests=requests,
                    message=self._note(
                        obs,
                        f"{gives.describe()} for {requests.describe()} at "
                        f"{meeting} "
                        f"before tick {obs.tick + obs.ticks_per_day}?",
                    ),
                ),
                summary=f"I need {requests.describe()}; offering {gives.describe()}.",
            )
        if partner.distance <= obs.rules.trade_distance:
            return Decision(
                action=Wait(duration=2), summary=f"Waiting for {partner.name}'s answer."
            )
        meeting = self._meeting(obs, pending[0], partner.id)
        if meeting and meeting != obs.location:
            return Decision(
                action=MoveTo(destination_id=meeting), summary=f"Meeting {partner.name} as agreed."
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
        if job.service == "merchant":
            if me.count("food") >= 5:
                return "tools", Items(food=2), Items(tools=1)
            if me.count("wood"):
                return "food", Items(wood=1), Items(food=2)
        if job.product != "food" and me.count("food") <= 1:
            if job.product == "wood" and me.count("wood") >= 3:
                return "food", Items(wood=3), Items(food=3)
            if me.count("tools") >= 1:
                return "food", Items(tools=1), Items(food=3)
        if job.inputs.get("wood", 0) > me.count("wood"):
            if me.count("tools") >= 1:
                return "wood", Items(tools=1), Items(wood=4)
            if len(obs.citizens) > 2 and me.count("food") >= 2:
                return "wood", Items(food=1), Items(wood=1)
        if (
            job.product == "food"
            and job.tool_helps
            and me.count("tools") == 0
            and me.equipped_tool_uses == 0
        ):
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
            if n >= 2 and me.count(item) - n < reserve.get(item, 0):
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
