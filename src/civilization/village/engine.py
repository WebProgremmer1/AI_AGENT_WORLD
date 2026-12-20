"""The world engine: the only code that changes village state.

Each tick, in this order (spec §13):
  0. start or end environmental events
  1. advance ongoing activities: walking one tile, work, rest, waiting
  2. deliver messages sent last tick; expire old trade offers
  3. at a day boundary: the daily meal for everyone, forest regrowth
  4. every idle citizen decides; actions are validated and applied one citizen at a time,
     each against the state left by the previous one (the order rotates daily for fairness)

The policy is consulted only when a citizen is idle. Walking and multi-tick work run
without it. With an executor, decisions run in background threads: the citizen shows as
"thinking", ticks keep running, and the answer is revalidated against the state at the
moment it arrives (or discarded if it took too long).
"""

import math
from collections.abc import Callable
from concurrent.futures import Executor, Future
from fractions import Fraction
from typing import TYPE_CHECKING

from civilization.village import (
    community,
    conflict,
    contracts,
    first_contact,
    frontier,
    groups,
    hazards,
    illness,
    justice,
    provisions,
    sides,
    winter,
)
from civilization.village.actions import (
    SURVIVAL_ACTIONS,
    AcceptTrade,
    AnyAction,
    Build,
    CancelTrade,
    ClanDiplomacy,
    ClanStatement,
    Consume,
    ContactResponse,
    CounterTrade,
    Decision,
    GatherWood,
    GiveGift,
    MoveTo,
    ProposeTrade,
    RejectTrade,
    Rest,
    SendMessage,
    TradeAction,
    Train,
    Wait,
    Work,
)
from civilization.village.dilemmas import Dilemma, Option, scripted_answer
from civilization.village.events import Event
from civilization.village.memory import BeliefDraft, MemoryBook, MemoryRecord, ReflectionContext
from civilization.village.model import Citizen, Items, Message, TradeOffer, Village
from civilization.village.observation import GroupView, Observation, PlaceInfo, PublicCitizen
from civilization.village.pathfinding import find_path
from civilization.village.policy import Policy, RoutinePolicy
from civilization.village.relationships import RelationshipBook, label
from civilization.village.world_events import (
    PERMANENT,
    RULES_VERSION,
    EnvironmentEvent,
    EventRequest,
    active,
    exact_multiplier,
    food_multiplier,
    hard_weather,
    make_event,
    society_rules,
    wood_capacity,
)

if TYPE_CHECKING:
    from civilization.llm.budget import CallBudget

NEARBY_TILES = 3
CONVERSATION_LENGTH = 10
KNOWLEDGE_FIRST = {"theft", "ruling"}  # memory tags (justice events carry "theft") shown first
KNOWLEDGE_LIMIT = 15
_GROUP_VIEW = set(GroupView.model_fields)


POSE_FIELDS = {"subject", "group", "amount", "about_event"}


class VillageEngine:
    def __init__(
        self,
        village: Village,
        policies: dict[str, Policy],
        executor: Executor | None = None,
        policy_mode: str = "mock",
        budget: "CallBudget | None" = None,
    ) -> None:
        if set(policies) != set(village.citizens):
            raise ValueError("need exactly one policy per citizen")
        self.village = village
        self.new_policy: Callable[[], Policy] = RoutinePolicy
        self.policies = policies
        self.executor = executor
        self.model: str | None = None
        self.policy_mode = policy_mode  # recorded in saves, so policy state restores safely
        self.budget = budget
        self.branch: dict | None = None
        # Which simulation rules to run (world_events.RULES_VERSION). Replay of an older
        # recording sets the version it was made under.
        self.rules_version = RULES_VERSION
        self.decisions: list[dict] = []
        self.last_observation: dict[str, dict] = {}
        self.events: list[Event] = []
        self._next_id = 1
        self._walls = village.walls()
        self._pending: dict[str, tuple[Future[Decision], int]] = {}
        self.relationships = RelationshipBook()
        self.memory = MemoryBook()
        self._reflections: dict[str, Future[list[BeliefDraft]]] = {}
        # Dilemmas (rules version 4): every answer, in order, and each kind's handlers.
        self.answers: list[dict] = []
        self._resolve: dict[str, Callable[[Dilemma, str], None]] = {}
        self._still_valid: dict[str, Callable[[Dilemma], str | None]] = {}
        # citizen -> (answer in flight, tick asked, dilemma id)
        self._pending_answers: dict[str, tuple[Future[tuple[str, str]], int, int]] = {}
        self.register(
            "help",
            lambda d: groups.help_valid(self, d),
            lambda d, option: groups.help_apply(self, d, option),
        )
        self.register(
            "theft",
            lambda d: groups.theft_valid(self, d),
            lambda d, option: groups.theft_apply(self, d, option),
        )
        for kind, valid, resolve in (
            ("recruit", sides.recruit_valid, sides.recruit_apply),
            ("join", sides.join_valid, sides.join_apply),
            ("report", justice.report_valid, justice.report_apply),
            ("response", justice.response_valid, justice.response_apply),
            ("ruling", justice.ruling_valid, justice.ruling_apply),
            ("shelter", winter.shelter_valid, winter.shelter_apply),
            ("winter_plan", winter.plan_valid, winter.plan_apply),
            ("ration", provisions.ration_valid, provisions.ration_apply),
            ("stash", provisions.stash_valid, provisions.stash_apply),
            ("isolate", illness.isolate_valid, illness.isolate_apply),
            ("treat", illness.treat_valid, illness.treat_apply),
        ):
            self.register(
                kind,
                lambda d, valid=valid: valid(self, d),
                lambda d, option, resolve=resolve: resolve(self, d, option),
            )

    # --- public ---------------------------------------------------------------

    def step(self) -> list[Event]:
        v = self.village
        v.tick += 1
        first_new = len(self.events)
        if v.tick % v.rules.ticks_per_day == 0:
            community.close_ballot(self)
            for worker in v.citizens.values():
                worker.harvested_today = 0
                worker.drawn_today = 0
        self._update_environment()
        frontier.clear_failed_crops(self)
        order = self.turn_order()
        for cid in order:
            self._advance(v.citizens[cid])
        first_contact.advance(self)
        hazards.advance(self)
        survival = v.rules.survival is not None
        if survival:
            winter.tick(self)
            illness.tick(self)
        if v.politics.dispute is not None:
            conflict.expire_control(self)
            conflict.share(self)
        self._deliver_messages()
        self._expire_offers()
        if v.tick % v.rules.ticks_per_day == 0:
            self._day_boundary(order)
            if survival:
                winter.morning(self)
            if society_rules(self.rules_version):
                groups.expire_requests(self)
            conflict.daily(self)
            self._start_reflections(order)
        self._collect_reflections()
        frontier.develop(self)
        for cid in order:
            if v.citizens[cid].activity.type in ("idle", "thinking"):
                self._decide(v.citizens[cid])
        contracts.settle_due(self)
        if survival:
            provisions.reconcile(v)  # food that appeared this tick is today's
        return self.events[first_new:]

    def run(self, ticks: int) -> list[Event]:
        new: list[Event] = []
        for _ in range(ticks):
            new += self.step()
        return new

    def schedule_event(self, request: EventRequest) -> EnvironmentEvent:
        """Validate and schedule an environmental event (experiment panel). Raises ValueError."""
        v = self.village
        event = make_event(
            request, v.tick, v.rules.ticks_per_day, v.next_env_id, self.rules_version
        )
        community.check_event(v, event)
        v.next_env_id += 1
        v.environment.append(event)
        self._log(
            "environment_scheduled",
            None,
            f"Scheduled from tick {event.start_tick}: {event.public_description}",
            env_id=event.id,
        )
        return event

    def register(
        self,
        kind: str,
        valid: Callable[[Dilemma], str | None],
        apply: Callable[[Dilemma, str], None],
    ) -> None:
        """Handle one dilemma kind. `valid` says why a dilemma can no longer be acted on
        (or None); `apply` carries out the chosen option. The engine checks `valid` just
        before `apply`, so an answer that arrives too late never does the impossible."""
        self._still_valid[kind] = valid
        self._resolve[kind] = apply

    def pose(
        self,
        d_kind: str,
        citizen: str,
        options: list[Option],
        context: list[str],
        **fields: str | int | None,
    ) -> Dilemma:
        """Offer a villager a choice, answered before their next decision."""
        v = self.village
        unknown = set(fields) - POSE_FIELDS
        if unknown:
            raise ValueError(
                f"pose() does not accept {sorted(unknown)}; allowed: {sorted(POSE_FIELDS)}"
            )
        if not society_rules(self.rules_version):
            raise ValueError(f"dilemmas need rules version 4 (running {self.rules_version})")
        if d_kind not in self._resolve:
            raise ValueError(f"no handler is registered for {d_kind!r} dilemmas")
        if citizen not in v.citizens:
            raise ValueError(f"there is no citizen {citizen!r}")
        ids = [o.id for o in options]
        if not 2 <= len(ids) <= 4 or len(set(ids)) != len(ids):
            raise ValueError("a dilemma needs 2 to 4 options with distinct ids")
        if not any(o.weight > 0 for o in options):
            raise ValueError("a dilemma needs at least one option with a positive weight")
        d = Dilemma(
            id=v.next_dilemma_id,
            kind=d_kind,
            citizen=citizen,
            tick=v.tick,
            options=[o.model_copy() for o in options],
            context=list(context),
            **fields,
        )
        v.next_dilemma_id += 1
        v.dilemmas.append(d)
        self._log(
            "dilemma_posed",
            citizen,
            f"{self._name(citizen)} faces a choice ({d_kind}).",
            dilemma_id=d.id,
            dilemma=d_kind,
        )
        return d

    def turn_order(self) -> list[str]:
        ids = sorted(self.village.citizens)
        k = self.village.day % len(ids) if ids else 0
        return ids[k:] + ids[:k]

    def observe(self, cid: str) -> Observation:
        v = self.village
        me = v.citizens[cid]
        here = v.building_at(me.tile)
        world = v.first_contact
        local = world.local(cid) if world else None
        local_places = {
            b.kind: b.id
            for b in v.buildings.values()
            if b.kind in {"market", "workshop", "quarry"}
            and (not world or world.territory(b.door[0]) == world.residents[cid])
        }
        stock = {"wood": v.forest_stock(here.id)} if here and here.kind == "forest" else {}
        civic = v.community()
        if local:
            civic = civic | {"pantry": local.pantry, "forest_stock": local.wood}
        if hard_weather(self.rules_version):
            civic["storm"] = any(
                b.kind == "workshop" and not b.planned and v.workshop_damaged(b.id)
                for b in v.buildings.values()
                if not world or world.territory(b.door[0]) == world.residents[cid]
            )

        others = []
        for o in sorted(v.citizens.values(), key=lambda c: c.id):
            if o.id == cid or (world and not world.knows_person(cid, o.id)):
                continue
            spot = v.building_at(o.tile)
            distance = v.distance(cid, o.id)
            visible = (
                not world
                or world.residents.get(cid) == world.residents.get(o.id)
                or (
                    distance <= first_contact.VISIBILITY
                    and (path := self._path(me, o.tile)) is not None
                    and len(path) <= first_contact.VISIBILITY
                )
            )
            others.append(
                PublicCitizen(
                    id=o.id,
                    name=o.name,
                    occupation=o.occupation,
                    location=spot.id if spot and visible else None,
                    tile=o.tile if visible else None,
                    activity=o.activity.type if visible else "out of sight",
                    distance=distance if visible else v.width + v.height,
                )
            )
        # Message ids increase in delivery order. Read only the tail needed
        # for this conversation, including every unseen incoming message.
        talk, received = [], []
        for m in reversed(v.messages):
            if len(talk) >= CONVERSATION_LENGTH and m.id <= me.seen_message_id:
                break
            if m.deliver_tick <= v.tick and cid in (m.sender, m.recipient):
                if len(talk) < CONVERSATION_LENGTH:
                    talk.append(m)
                if m.recipient == cid and m.id > me.seen_message_id:
                    received.append(m)
        talk.reverse()
        received.reverse()
        offers = v.open_offers()
        mine = []
        for event in reversed(self.events):
            if (
                event.tick == v.tick
                and cid == event.target
                and event.type
                in {"message_sent", "trade_proposed", "trade_countered", "contract_pending"}
            ):
                continue
            if cid in (event.actor, event.target):
                mine.append(event)
                if len(mine) == 8:
                    break
        mine.reverse()
        group = v.group_of(cid) if society_rules(self.rules_version) else None
        return Observation(
            rules_version=self.rules_version,
            my_group=GroupView.model_validate(group.model_dump(include=_GROUP_VIEW))
            if group
            else None,
            stores={g.id: g.store_door for g in v.groups.values()}
            if society_rules(self.rules_version)
            else {},
            refused_me=sorted(groups.recent_refusers(self, cid))
            if society_rules(self.rules_version)
            else [],
            my_help_requests=[
                r.model_copy()
                for r in v.help_requests
                if society_rules(self.rules_version)
                and r.asker == cid
                and (not r.answered or r.tick // v.rules.ticks_per_day == v.day)
            ],
            community=civic,
            local_places=local_places if world else {},
            first_contact=first_contact.knowledge(self, cid),
            construction=frontier.projects(v, cid),
            building_forest=frontier.forest_for(v, cid),
            clan_knowledge=conflict.citizen_view(self, cid) if v.politics.dispute else None,
            clan_statements=conflict.statement_options(self, cid),
            clan_diplomacy=conflict.diplomacy_options(self, cid),
            voted=cid in v.votes,
            available={
                "work": self.validate(me, Work()) or "ready",
                "rest": self.validate(me, Rest()) or "ready",
                "consume": self.validate(me, Consume()) or "ready",
            }
            | (
                {
                    "gather_wood": self.validate(me, GatherWood()) or "ready",
                }
                if v.frontier or v.rules.survival is not None
                else {}
            ),
            tick=v.tick,
            day=v.day,
            ticks_per_day=v.rules.ticks_per_day,
            me=me.model_copy(deep=True),
            location=here.id if here else None,
            places={
                b.id: PlaceInfo(id=b.id, name=b.name, kind=b.kind, door=b.door)
                for b in v.buildings.values()
                if not world or world.knows_place(cid, b)
            },
            nearby=[o.id for o in others if o.distance <= NEARBY_TILES],
            visible_stock=stock,
            rules=v.rules.model_copy(),
            jobs={
                n: j.model_copy(
                    update={
                        "workplace": j.workplace
                        if not world
                        or world.knows_place(
                            cid,
                            v.buildings[j.workplace],
                        )
                        else "unknown"
                    },
                    deep=True,
                )
                for n, j in v.jobs.items()
                if not world
                or world.knows_place(cid, v.buildings[j.workplace])
                or any(o.occupation == n for o in others)
            },
            relationships={
                other: rel.model_copy(
                    update={"history": [h.model_copy() for h in rel.history[-3:]]}
                )
                for other, rel in self.relationships.toward(cid).items()
            },
            active_events=[e.model_copy(deep=True) for e in active(v.environment)],
            recent_results=[e.model_copy(deep=True) for e in mine],
            citizens=others,
            new_messages=[m.model_copy() for m in received],
            conversation=[m.model_copy() for m in talk],
            offers_for_me=[
                o.model_copy(deep=True)
                for o in offers
                if o.recipient == cid and o.visible_from <= v.tick
            ],
            contracts=[
                k.model_copy(deep=True)
                for k in v.open_contracts()
                if cid == k.proposer or (cid == k.recipient and v.tick > k.created_tick)
            ],
            my_offers=[o.model_copy(deep=True) for o in offers if o.proposer == cid],
            survival=winter.observe(self, cid) if v.rules.survival is not None else None,
        )

    def model_calls(self) -> int:
        """Decisions sent to a real policy (e.g. the LLM) rather than routine continuations."""
        if self.budget is not None:
            return self.budget.calls
        return sum(getattr(p, "calls", 0) for p in self.policies.values())

    def discard_pending(self) -> None:
        """Forget decisions and reflections still in flight (e.g. before loading a save)."""
        for future, _ in self._pending.values():
            future.cancel()
        for future in self._reflections.values():
            future.cancel()
        for future, _, _ in self._pending_answers.values():
            future.cancel()
        self._pending.clear()
        self._pending_answers.clear()
        self._reflections.clear()

    def close(self) -> None:
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)

    def snapshot(self) -> dict:
        """Public view for the map: positions and visible activity, no private state."""
        v = self.village
        return {
            "model_calls": self.model_calls(),
            "model_call_limit": self.budget.max_calls if self.budget else None,
            "tick": v.tick,
            # The newest event this view includes, so the page can match feed events to it.
            "last_event_id": self.events[-1].id if self.events else 0,
            "day": v.day,
            "ticks_per_day": v.rules.ticks_per_day,
            "time_of_day": v.tick % v.rules.ticks_per_day,
            "width": v.width,
            "height": v.height,
            "forest_limit": v.rules.forest_limit,
            "training_ticks": v.rules.training_ticks,
            "community": v.community()
            | {
                "meal_cost": v.rules.daily_food + int(v.winter and not v.sheltered),
            },
            "population": len(v.citizens),
            "clan_politics": conflict.observer_view(self),
            "first_contact": first_contact.overview(self),
            "frontier": v.frontier.model_dump() if v.frontier else None,
            "hazards": v.hazards.model_dump() if v.hazards else None,
            "crop_weather_blocked": food_multiplier(v.environment) == 0,
            "active_events": [e.model_dump() for e in active(v.environment)],
            "woodlot_stock": v.woodlot_stock,
            "damaged_workshops": [
                b.id
                for b in v.buildings.values()
                if b.kind == "workshop" and v.workshop_damaged(b.id)
            ],
            "survival": winter.snapshot_view(self) if v.rules.survival else None,
            "open_offers": len(v.open_offers()),
            "buildings": [b.model_dump() for b in v.buildings.values()],
            "obstacles": [o.model_dump() for o in v.obstacles],
            "citizens": [
                {
                    "id": c.id,
                    "name": c.name,
                    "occupation": c.occupation,
                    "color": c.color,
                    "x": c.x,
                    "y": c.y,
                    "activity": c.activity.type,
                    "wealthy_merchant": c.wealthy_merchant,
                    "weather_injured": c.weather_injury_until > v.tick,
                    "destination": c.activity.destination,
                }
                for c in sorted(v.citizens.values(), key=lambda c: c.id)
            ],
        }

    def citizen_details(self, cid: str, recent: int = 20) -> dict:
        """Everything about one citizen, for the inspector (an observer tool)."""
        v = self.village
        c = v.citizens[cid]
        here = v.building_at(c.tile)
        involved = [e for e in self.events if e.actor == cid or e.target == cid]
        talk = [m for m in v.messages if m.sender == cid or m.recipient == cid]
        trades = [o for o in v.offers.values() if cid in (o.proposer, o.recipient)]
        book = self.relationships
        relationships = {
            other: {
                direction: {**rel.model_dump(), "label": label(rel)}
                for direction, rel in (
                    ("toward", book.get(cid, other)),
                    ("from", book.get(other, cid)),
                )
            }
            for other in sorted(v.citizens)
            if other != cid
        }
        group = v.groups.get(c.group or "")
        role = None if group is None else ("leader" if group.leader == cid else "member")
        return {
            **c.model_dump(),
            "traits": c.traits.model_dump(),
            "group": c.group,
            "role": role,
            "knowledge": self._knowledge(cid),
            "location": here.id if here else None,
            "clan_knowledge": conflict.citizen_view(self, cid),
            "first_contact": first_contact.knowledge(self, cid),
            "survival": winter.citizen_view(self, cid) if v.rules.survival else None,
            "relationships": relationships,
            "memories": {
                "working": [
                    self.memory.records[i].model_dump() for i in self.memory.working.get(cid, [])
                ],
                "episodic": [
                    self.memory.records[i].model_dump()
                    for i in self.memory.episodic.get(cid, [])[-20:]
                ],
                "beliefs": [
                    self.memory.records[i].model_dump() for i in self.memory.semantic.get(cid, [])
                ],
            },
            "decisions": [d for d in self.decisions if d["citizen"] == cid][-10:],
            "goal_history": [e.model_dump() for e in involved if e.type == "goal_changed"][-10:],
            "recent_events": [e.model_dump() for e in involved][-recent:],
            "messages": [m.model_dump() for m in talk][-15:],
            "offers": [o.model_dump() for o in trades][-10:],
        }

    def _knowledge(self, cid: str) -> list[dict]:
        """What this villager themselves remember about theft, help, rulings and changing sides.
        Only their own memories: a villager who saw nothing has no theft entry. Theft,
        justice, rulings and changing sides come first (newest first), then help."""
        mine = [
            m
            for m in self.memory.of(cid)  # newest first; the sort below keeps that order
            if ({"help"} | KNOWLEDGE_FIRST) & set(m.tags)
            or m.details.get("event_type") == "changed_sides"
        ]
        mine.sort(key=lambda m: not self._knowledge_first(m))
        return [
            {
                "content": m.content,
                "provenance": m.provenance,
                "evidence": m.details.get("evidence"),
                "tick": m.created_tick,
            }
            for m in mine[:KNOWLEDGE_LIMIT]
        ]

    @staticmethod
    def _knowledge_first(m: MemoryRecord) -> bool:
        return bool(KNOWLEDGE_FIRST & set(m.tags)) or m.details.get("event_type") == "changed_sides"

    # --- tick phases ------------------------------------------------------------

    def _update_environment(self) -> None:
        v = self.village
        for event in v.environment:
            if event.status == "active" and v.tick >= event.end_tick:
                event.status = "ended"
                self._log(
                    "environment_ended",
                    None,
                    f"The {event.type.replace('_', ' ')} is over.",
                    env_id=event.id,
                )
            elif event.status == "scheduled" and v.tick >= event.start_tick:
                if event.type == "wealthy_trader" and hard_weather(self.rules_version):
                    if not any(b.kind == "market" and not b.planned for b in v.buildings.values()):
                        continue
                    event.end_tick = max(event.end_tick, v.tick)
                event.status = "active"
                if event.type in PERMANENT:
                    community.introduce(self, event)
                    event.status = "ended"
                    event.end_tick = v.tick
                if event.type == "storm":
                    conflict.storm_damage(self)
                if event.type in {"wood_shortage", "hurricane"}:
                    fraction = event.parameters["woodlot_fraction"]
                    if v.first_contact:
                        for stock in v.first_contact.settlements.values():
                            stock.wood = int(stock.wood * fraction)
                    else:
                        v.woodlot_stock = int(v.woodlot_stock * fraction)
                self._log("environment_started", None, event.public_description, env_id=event.id)

    def _advance(self, c: Citizen) -> None:
        act = c.activity
        if act.type == "moving":
            c.x, c.y = act.path.pop(0)
            if not act.path:
                place = self.village.buildings[act.destination or ""]
                self._log("arrived", c.id, f"{c.name} arrived at {place.name}.")
                self._become_idle(c)
        elif act.type == "training":
            act.remaining_ticks -= 1
            if act.remaining_ticks <= 0:
                job = self.village.jobs.get(act.training_for or "")
                if (
                    job
                    and c.tile == self.village.buildings[job.workplace].door
                    and not (
                        self.village.storm
                        and self.village.buildings[job.workplace].kind == "workshop"
                    )
                ):
                    old = c.occupation
                    c.return_job = (
                        old
                        if job.product == "food" and self.village.jobs[old].product != "food"
                        else None
                    )
                    c.occupation = act.training_for
                    self._log(
                        "trained",
                        c.id,
                        f"{c.name} changed from {old} to {c.occupation}.",
                        previous=old,
                        occupation=c.occupation,
                    )
                else:
                    self._log("training_failed", c.id, f"{c.name} left training.", success=False)
                self._become_idle(c)
        elif act.type == "working":
            act.remaining_ticks -= 1
            if act.remaining_ticks <= 0:
                self._complete_work(c)
                self._become_idle(c)
        elif act.type == "resting":
            c.needs.energy = min(100, c.needs.energy + self.village.rules.rest_energy_per_tick)
            act.remaining_ticks -= 1
            if act.remaining_ticks <= 0:
                self._log("rested", c.id, f"{c.name} finished resting (energy {c.needs.energy}).")
                self._become_idle(c)
        elif act.type == "waiting":
            act.remaining_ticks -= 1
            if act.remaining_ticks <= 0:
                self._become_idle(c)
        elif act.type == "tending":
            winter.advance_task(self, c)
        if society_rules(self.rules_version):
            groups.discover_losses(self, c)
            if c.activity.type == "idle":
                groups.maybe_pose_theft(self, c)

    def _deliver_messages(self) -> None:
        v = self.village
        delivered = [m for m in v.messages if m.deliver_tick == v.tick]
        for m in delivered:
            self._log(
                "message_delivered",
                m.recipient,
                f"{self._name(m.recipient)} received a message from {self._name(m.sender)}.",
                target=m.sender,
                message_id=m.id,
            )
        if society_rules(self.rules_version):
            justice.after_delivery(self, delivered)

    def _expire_offers(self) -> None:
        v = self.village
        for o in v.open_offers():
            if v.tick >= o.expires_at:
                o.status, o.resolved_tick = "expired", v.tick
                self._log(
                    "trade_expired",
                    o.proposer,
                    f"Offer {o.id} from {self._name(o.proposer)} to {self._name(o.recipient)} "
                    "expired unanswered.",
                    success=False,
                    target=o.recipient,
                    offer_id=o.id,
                )

    def _day_boundary(self, order: list[str]) -> None:
        v, r = self.village, self.village.rules
        v.fed_days += 1
        for cid in order:
            c = v.citizens[cid]
            c.messages_sent_today = 0
            meal = r.daily_food + int(v.winter and not v.sheltered)
            if r.survival is not None:
                self._survival_meal(c, meal)
                continue
            shortage = max(0, meal - c.count("food"))
            local = v.first_contact.local(cid) if v.first_contact else None
            if shortage and (local.pantry if local else v.pantry) >= shortage:
                if local:
                    local.pantry -= shortage
                else:
                    v.pantry -= shortage
                c.inventory["food"] += shortage
                self._log(
                    "pantry_meal", cid, f"{c.name} received {shortage} public food.", food=shortage
                )
            if c.count("food") >= meal:
                c.inventory["food"] -= meal
                c.needs.hunger = max(0, c.needs.hunger - r.hunger_step)
                self._log("daily_meal", c.id, f"{c.name} ate the daily meal.", food=-meal)
            else:
                v.fed_days = 0
                c.needs.hunger = min(100, c.needs.hunger + r.hunger_step)
                self._log(
                    "went_hungry",
                    c.id,
                    f"{c.name} had no food for the daily meal (hunger {c.needs.hunger}).",
                    success=False,
                )
        if v.first_contact:
            for name, stock in v.first_contact.settlements.items():
                capacity = wood_capacity(v.environment, stock.capacity)
                growth = min(r.woodlot_regrowth, max(0, capacity - stock.wood))
                stock.wood += growth
                if growth:
                    self._log(
                        "regrowth",
                        None,
                        f"{name}'s forest regrew to {stock.wood} wood.",
                        wood=stock.wood,
                    )
            self._log("new_day", None, f"Day {v.day} begins.")
            return
        before = v.woodlot_stock
        capacity = wood_capacity(v.environment, r.woodlot_capacity)
        v.woodlot_stock = max(v.woodlot_stock, min(capacity, v.woodlot_stock + r.woodlot_regrowth))
        if v.woodlot_stock != before:
            self._log(
                "regrowth",
                None,
                f"The forest regrew to {v.woodlot_stock} wood.",
                wood=v.woodlot_stock - before,
            )
        self._log("new_day", None, f"Day {v.day} begins.")

    def _survival_meal(self, c: Citizen, meal: int) -> None:
        """The daily meal in a survival village: fresh food first, then preserved, then food
        the villager hid at home; the public pantry covers a shortfall unless the villager's
        clan is rationing and they have already had their share."""
        v, r = self.village, self.village.rules
        house = winter.state(v).houses.get(c.home)
        hidden = house.stash.get(c.id, 0) if house else 0
        shortage = max(0, meal - provisions.edible(c) - hidden)
        local = v.first_contact.local(c.id) if v.first_contact else None
        group = v.group_of(c.id)
        blocked = provisions.ration_block(v, c, group) if group else None
        if shortage and (local.pantry if local else v.pantry) >= shortage:
            if blocked:
                self._log(
                    "ration_withheld",
                    c.id,
                    f"{c.name} got no public food today: {blocked}.",
                    success=False,
                )
            else:
                if local:
                    local.pantry -= shortage
                else:
                    v.pantry -= shortage
                c.inventory["food"] += shortage
                if group:
                    provisions.note_draw(v, c)
                self._log(
                    "pantry_meal", c.id, f"{c.name} received {shortage} public food.", food=shortage
                )
        fresh, kept, secret = provisions.eat(v, c, meal)
        if fresh + kept + secret == meal:
            c.needs.hunger = max(0, c.needs.hunger - r.hunger_step)
            parts = [f"{n} {what}" for n, what in ((kept, "preserved"), (secret, "hidden")) if n]
            note = f" ({', '.join(parts)})" if parts else ""
            self._log(
                "daily_meal",
                c.id,
                f"{c.name} ate the daily meal{note}.",
                food=-fresh,
                **({"preserved": -kept} if kept else {}),
                **({"hidden": -secret, "private": 1} if secret else {}),
            )
        else:
            v.fed_days = 0
            c.needs.hunger = min(100, c.needs.hunger + r.hunger_step)
            self._log(
                "went_hungry",
                c.id,
                f"{c.name} had no food for the daily meal (hunger {c.needs.hunger}).",
                success=False,
            )

    # --- decisions --------------------------------------------------------------

    def _decide(self, c: Citizen) -> None:
        if c.id not in self._pending and self._answer_dilemma(c):
            return
        if c.activity.type == "idle" and (destination := conflict.duty_site(self, c.id)):
            if c.tile == self.village.buildings[destination].door:
                self._apply(c, Wait(duration=1), "On clan duty")
                return
            travel = MoveTo(destination_id=destination)
            if self.validate(c, travel) is None:
                self._apply(c, travel, "Travelling on clan duty")
                return
        if self.executor is None:
            decision = self.policies[c.id].decide(self._observe_for_decision(c))
            if not isinstance(decision, Decision):
                raise TypeError(
                    f"policy for {c.id} returned {type(decision).__name__}, not Decision"
                )
            self._apply_decision(c, decision)
            return
        pending = self._pending.get(c.id)
        if pending is None:
            obs = self._observe_for_decision(c)
            future = self.executor.submit(self.policies[c.id].decide, obs)
            self._pending[c.id] = (future, obs.tick)
            c.activity.type = "thinking"
            return
        future, asked_at = pending
        if not future.done():
            return
        del self._pending[c.id]
        c.activity.type = "idle"
        try:
            decision = future.result()
        except Exception as err:  # a failed decision must never corrupt the world
            self._log("decision_failed", c.id, f"{c.name} couldn't decide: {err}", success=False)
            self._resume_routine(c)
            return
        if not isinstance(decision, Decision):
            self._log("decision_failed", c.id, f"{c.name}'s policy gave no decision.", False)
            self._resume_routine(c)
            return
        age = self.village.tick - asked_at
        if age > self.village.rules.max_decision_age:
            self._log(
                "decision_discarded",
                c.id,
                f"{c.name}'s decision took {age} ticks and was out of date, so it was dropped.",
                success=False,
            )
            self._resume_routine(c)
            return
        self._apply_decision(c, decision)

    def _resume_routine(self, citizen: Citizen) -> None:
        fallback = getattr(self.policies[citizen.id], "use_routine", None)
        if fallback is not None and (decision := fallback(self._observe_for_decision(citizen))):
            self._apply_decision(citizen, decision)

    # --- dilemmas -----------------------------------------------------------------

    def _answer_dilemma(self, c: Citizen) -> bool:
        """Answer (or keep waiting on) the citizen's oldest open dilemma instead of
        deciding. False if there is none."""
        if not society_rules(self.rules_version):
            return False
        pending = self._pending_answers.get(c.id)
        if pending is not None:
            future, asked_at, dilemma_id = pending
            if not future.done():
                return True
            del self._pending_answers[c.id]
            c.activity.type = "idle"
            d = next((x for x in self.village.dilemmas if x.id == dilemma_id), None)
            if d is None:  # closed meanwhile (e.g. a save was loaded)
                return False
            try:
                option, reason = future.result()
            except Exception as err:  # a failed answer must never corrupt the world
                self._log(
                    "dilemma_failed",
                    c.id,
                    f"{c.name} couldn't answer a choice: {err}",
                    success=False,
                    dilemma_id=d.id,
                    dilemma=d.kind,
                )
                option, reason = scripted_answer(d), f"fallback: {err}"
            age = self.village.tick - asked_at
            stale = None
            if age > self.village.rules.max_decision_age:
                stale = f"the answer took {age} ticks and was out of date"
            self._settle(c, d, option, reason, stale)
            return True
        d = next((x for x in self.village.dilemmas if x.citizen == c.id), None)
        if d is None:
            return False
        answer = getattr(self.policies[c.id], "answer", None)
        if answer is None:
            self._settle(c, d, scripted_answer(d), "scripted")
        elif self.executor is None:
            option, reason = answer(d.model_copy(deep=True))
            self._settle(c, d, option, reason)
        else:
            future = self.executor.submit(answer, d.model_copy(deep=True))
            self._pending_answers[c.id] = (future, self.village.tick, d.id)
            c.activity.type = "thinking"
        return True

    def _settle(
        self, c: Citizen, d: Dilemma, option: str, reason: str, stale: str | None = None
    ) -> None:
        """Record the answer, then carry it out only if the dilemma still holds."""
        self.village.dilemmas.remove(d)
        if option not in d.option_ids():
            option, reason = scripted_answer(d), f"fallback: {option!r} is not an option"
        self.answers.append(
            {
                "tick": self.village.tick,
                "citizen": c.id,
                "dilemma_id": d.id,
                "kind": d.kind,
                "answer": option,
                "reason": reason,
            }
        )
        self._log(
            "dilemma_answered",
            c.id,
            f"{c.name} chose: {next(o.text for o in d.options if o.id == option)}",
            summary=reason,
            dilemma_id=d.id,
            dilemma=d.kind,
            answer=option,
        )
        valid = self._still_valid.get(d.kind)
        error = stale or (valid(d) if valid else "nothing handles this kind of choice")
        if error is not None:
            self.expire(d, f"{c.name}'s choice no longer applies: {error}.")
            return
        self._resolve[d.kind](d, option)

    def expire(self, d: Dilemma, message: str) -> Event:
        """Log that a chosen option could not be carried out (nothing else happens)."""
        return self._log(
            "dilemma_expired",
            d.citizen,
            message,
            success=False,
            dilemma_id=d.id,
            dilemma=d.kind,
        )

    def _observe_for_decision(self, c: Citizen) -> Observation:
        """Observe, attach recalled memories, and mark delivered messages as shown."""
        obs = self.observe(c.id)
        if obs.new_messages:
            c.seen_message_id = max(m.id for m in obs.new_messages)
        people = {m.sender for m in obs.new_messages}
        people |= {o.proposer for o in obs.offers_for_me} | {o.recipient for o in obs.my_offers}
        tags = {e.type for e in obs.active_events}
        tags |= {item for item, n in c.inventory.items() if n < 2}
        obs.recall = self.memory.retrieve(
            c.id, people, tags, self.village.tick, self.village.rules.ticks_per_day
        )
        # A newly proposed agreement or offer reaches the recipient next tick.
        for group in (obs.recall.working, obs.recall.episodic):
            group[:] = [
                m
                for m in group
                if not (
                    m.created_tick == self.village.tick
                    and m.participants
                    and m.participants[0] != c.id
                    and m.details.get("event_type")
                    in ("trade_proposed", "trade_countered", "contract_pending")
                )
            ]
        self.last_observation[c.id] = {
            "tick": obs.tick,
            "location": obs.location,
            "energy": c.needs.energy,
            "hunger": c.needs.hunger,
            "inventory": dict(c.inventory),
            "events": [event.id for event in obs.active_events],
            "messages": [m.id for m in obs.new_messages],
            "offers": [o.id for o in obs.offers_for_me],
            "memories": [
                m.memory_id
                for m in (*obs.recall.working, *obs.recall.episodic, *obs.recall.beliefs)
            ],
        }
        return obs

    # --- reflection ---------------------------------------------------------------

    def _start_reflections(self, order: list[str]) -> None:
        """At the day boundary, ask each policy that can reflect to review the past day."""
        v = self.village
        since = v.tick - v.rules.ticks_per_day
        for cid in order:
            reflect = getattr(self.policies[cid], "reflect", None)
            if reflect is None or cid in self._reflections:
                continue
            c = v.citizens[cid]
            memories = [
                m for m in self.memory.of(cid) if m.kind != "semantic" and m.created_tick > since
            ]
            ctx = ReflectionContext(
                citizen_id=cid,
                name=c.name,
                day=v.day - 1,
                memories=sorted(memories, key=lambda m: m.created_tick),
                personality=c.personality,
            )
            if self.executor is None:
                self._store_beliefs(c, reflect(ctx))
            else:
                self._reflections[cid] = self.executor.submit(reflect, ctx)

    def _collect_reflections(self) -> None:
        for cid, future in list(self._reflections.items()):
            if not future.done():
                continue
            del self._reflections[cid]
            c = self.village.citizens[cid]
            try:
                drafts = future.result()
            except Exception as err:  # a failed reflection must never corrupt the world
                self._log("reflection_failed", cid, f"{c.name} couldn't reflect: {err}", False)
                continue
            self._store_beliefs(c, drafts)

    def _store_beliefs(self, c: Citizen, drafts: list[BeliefDraft]) -> None:
        stored = self.memory.add_beliefs(c.id, drafts, self.village.tick)
        if stored:
            n = len(stored)
            self._log(
                "reflected",
                c.id,
                f"{c.name} reflected on the day and formed {n} belief{'s' if n != 1 else ''}.",
                beliefs=n,
            )

    def _apply_decision(self, c: Citizen, decision: Decision) -> None:
        if decision.current_goal and decision.current_goal != c.current_goal:
            previous = c.current_goal
            c.current_goal = decision.current_goal
            self._log(
                "goal_changed",
                c.id,
                f"{c.name}'s goal is now: {c.current_goal}",
                previous=previous,
                reported_status=decision.previous_goal_status,
                summary=decision.summary,
                next_event=self._next_id + 1,
            )
        c.last_summary = decision.summary
        action = decision.action
        error = self.validate(c, action)
        self.decisions.append(
            {
                "tick": self.village.tick,
                "citizen": c.id,
                "decision": decision.model_dump(),
                "event_id": self._next_id,
                "error": error,
                "observation": self.last_observation.get(c.id, {}),
            }
        )
        if error is not None:
            self._log(
                "rejected",
                c.id,
                f"{c.name} could not {action.type.replace('_', ' ')}: {error}",
                success=False,
                summary=decision.summary,
                action=action.type,
            )
            return
        self._apply(c, action, decision.summary)

    # --- validation (never changes state) ---------------------------------------

    def validate(self, c: Citizen, action: AnyAction) -> str | None:
        """Why this action isn't allowed right now, or None if it is."""
        v, r = self.village, self.village.rules
        if isinstance(action, SURVIVAL_ACTIONS):
            return winter.validate_action(self, c, action)
        if isinstance(action, GatherWood):
            return frontier.check_gather(v, c)
        if isinstance(action, Build):
            return frontier.check_build(v, c, action.site)
        if isinstance(action, ContactResponse):
            return first_contact.validate_response(self, c.id, action)
        if isinstance(action, ClanDiplomacy):
            if action.choice not in conflict.diplomacy_options(self, c.id):
                return "that diplomatic choice is not available to you"
            return None
        if isinstance(action, ClanStatement):
            if action.statement not in conflict.statement_options(self, c.id).get(
                action.incident, []
            ):
                return "that statement is not available to you"
            return None
        if isinstance(action, community.CivicAction):
            return community.validate(v, c, action)
        if isinstance(action, groups.GroupAction):
            if not society_rules(self.rules_version):
                return "not available under these rules"
            return groups.validate(self, c, action)
        if isinstance(action, TradeAction) and action.message:
            if error := self._check_message(c, action):
                return error
        if isinstance(action, contracts.ContractAction):
            return contracts.validate(self, c, action)
        if isinstance(action, Train):
            job = v.jobs.get(action.occupation)
            if not r.training_ticks or not job or action.occupation == c.occupation:
                return "choose a different available occupation in a village with training"
            if v.buildings[job.workplace].kind == "workshop" and v.workshop_damaged(job.workplace):
                return "workshop closed for repairs"
            if c.tile != v.buildings[job.workplace].door:
                return f"train at the {job.workplace}"
            return None
        if isinstance(action, MoveTo):
            place = v.buildings.get(action.destination_id)
            if place is None:
                return f"there is no place called {action.destination_id!r}"
            if v.first_contact and not v.first_contact.knows_place(c.id, place):
                return "you have not discovered this place"
            path = self._path(c, place.door)
            if path is None:
                return f"{place.name} can't be reached"
            if not path:
                return f"already at {place.name}"
            return None
        if isinstance(action, Work):
            site = v.buildings[v.job_of(c.id).workplace]
            if c.tile != site.door:
                return f"must be at the {site.name} to work as a {c.occupation}"
            if c.needs.energy < r.min_work_energy:
                return f"too tired (energy {c.needs.energy}, need {r.min_work_energy})"
            return self._missing_inputs(c)
        if isinstance(action, Consume):
            if c.count("food") < action.amount:
                return f"has only {c.count('food')} food"
            return None
        if isinstance(action, Rest):
            home = v.buildings[winter.shelter_of(v, c.id) if r.survival else c.home]
            if c.tile != home.door:
                return f"can only rest at {home.name}"
            if action.duration > r.max_duration:
                return f"can rest at most {r.max_duration} ticks at a time"
            return None
        if isinstance(action, Wait):
            if action.duration > r.max_duration:
                return f"can wait at most {r.max_duration} ticks at a time"
            return None
        if isinstance(action, SendMessage):
            return self._check_partner(c, action.recipient_id) or self._check_message(c, action)
        if isinstance(action, ProposeTrade):
            return self._check_partner(c, action.recipient_id) or self._check_terms(
                c, action.gives, action.requests
            )
        if isinstance(action, GiveGift):
            return (
                self._check_partner(c, action.recipient_id)
                or self._check_bundle(c, action.items, "a gift")
                or self._check_near(c, action.recipient_id)
            )
        # actions on an existing offer
        offer = v.offers.get(action.offer_id)
        if offer is None:
            return f"there is no offer {action.offer_id!r}"
        if offer.status == "pending" and offer.expires_at <= v.tick:
            return f"offer {offer.id} has expired"
        if offer.status != "pending":
            return f"offer {offer.id} is already {offer.status}"
        if isinstance(action, CancelTrade):
            return None if offer.proposer == c.id else "only the proposer can cancel an offer"
        if offer.recipient != c.id:
            return f"offer {offer.id} isn't addressed to {c.name}"
        if offer.visible_from > v.tick:
            return f"offer {offer.id} hasn't arrived yet"
        if isinstance(action, RejectTrade):
            return None
        if isinstance(action, CounterTrade):
            return self._check_terms(c, action.gives, action.requests)
        proposer = v.citizens[offer.proposer]  # AcceptTrade
        if conflict.trade_suspended(self, c.id, proposer.id):
            return "trade between the warring clans is suspended without a ceasefire"
        return (
            self._check_near(c, offer.proposer)
            or self._lacks(proposer, offer.gives, f"{proposer.name} no longer has")
            or self._lacks(c, offer.requests, f"{c.name} doesn't have")
        )

    def _check_partner(self, c: Citizen, other: str) -> str | None:
        if other == c.id:
            return "can't do that with yourself"
        if other not in self.village.citizens:
            return f"there is no citizen {other!r}"
        world = self.village.first_contact
        if world and not world.knows_person(c.id, other):
            return "you have not met this citizen"
        return None

    def _check_message(self, c: Citizen, action: SendMessage | TradeAction) -> str | None:
        r = self.village.rules
        text = action.text if isinstance(action, SendMessage) else action.message
        if not text.strip():
            return "message cannot be blank"
        if len(text) > r.max_message_length:
            return f"messages can be at most {r.max_message_length} characters"
        if c.messages_sent_today >= r.max_messages_per_day:
            return f"already sent {r.max_messages_per_day} messages today"
        return None

    def _check_terms(self, c: Citizen, gives: Items, requests: Items) -> str | None:
        r = self.village.rules
        if gives.total() == 0 or requests.total() == 0:
            return "a barter must give at least one item and request at least one item"
        for bundle in (gives, requests):
            if any(n > r.max_trade_qty for n in bundle.nonzero().values()):
                return f"at most {r.max_trade_qty} of any item per trade"
        open_offers = sum(o.proposer == c.id for o in self.village.open_offers())
        if open_offers >= r.max_open_offers:
            return f"already has {r.max_open_offers} open offers"
        return self._lacks(c, gives, f"{c.name} doesn't have")

    def _check_bundle(self, c: Citizen, items: Items, what: str) -> str | None:
        r = self.village.rules
        if items.total() == 0:
            return f"{what} must contain at least one item"
        if any(n > r.max_trade_qty for n in items.nonzero().values()):
            return f"at most {r.max_trade_qty} of any item at once"
        return self._lacks(c, items, f"{c.name} doesn't have")

    def _check_near(self, c: Citizen, other: str) -> str | None:
        d = self.village.distance(c.id, other)
        if d > self.village.rules.trade_distance:
            return (
                f"{self._name(other)} is {d} tiles away; "
                "exchanging goods needs you on the same or a neighbouring tile"
            )
        return None

    @staticmethod
    def _lacks(c: Citizen, items: Items, prefix: str) -> str | None:
        short = {k: n for k, n in items.nonzero().items() if c.count(k) < n}
        return f"{prefix} {Items(**short).describe()}" if short else None

    # --- applying actions -------------------------------------------------------

    def _apply(self, c: Citizen, action: AnyAction, why: str) -> None:
        v, r = self.village, self.village.rules
        act = c.activity
        if isinstance(action, SURVIVAL_ACTIONS):
            winter.apply_action(self, c, action, why)
        elif isinstance(action, GatherWood):
            frontier.gather(self, c)
        elif isinstance(action, Build):
            frontier.build(self, c, action.site)
        elif isinstance(action, ContactResponse):
            first_contact.respond(self, c.id, action)
        elif isinstance(action, ClanDiplomacy):
            conflict.apply_diplomacy(self, c.id, action.choice)
        elif isinstance(action, ClanStatement):
            conflict.apply_statement(self, c.id, action.incident, action.statement)
        elif isinstance(action, community.CivicAction):
            community.apply(self, c, action, why)
        elif isinstance(action, groups.GroupAction):
            groups.apply(self, c, action, why)
        elif isinstance(action, contracts.ContractAction):
            contracts.apply(self, c, action, why)
        elif isinstance(action, Train):
            act.type = "training"
            act.training_for = action.occupation
            act.destination = v.jobs[action.occupation].workplace
            act.remaining_ticks = r.training_ticks
            self._log(
                "training_started",
                c.id,
                f"{c.name} began training as a {action.occupation}.",
                summary=why,
                occupation=action.occupation,
            )
        elif isinstance(action, MoveTo):
            place = v.buildings[action.destination_id]
            path = self._path(c, place.door) or []
            act.type, act.destination, act.path = "moving", place.id, path
            self._log(
                "move_started",
                c.id,
                f"{c.name} set off for {place.name} ({len(path)} tiles).",
                summary=why,
            )
        elif isinstance(action, Work):
            site = v.buildings[v.job_of(c.id).workplace]
            tool_helps = v.job_of(c.id).tool_helps
            if action.use_tool and tool_helps and c.equipped_tool_uses == 0 and c.count("tools"):
                c.inventory["tools"] -= 1
                c.equipped_tool_uses = r.tool_uses
                self._log("tool_equipped", c.id, f"{c.name} picked up a fresh tool.", tools=-1)
            act.type, act.destination = "working", site.id
            act.remaining_ticks = r.work_ticks
            act.use_tool = action.use_tool and tool_helps and c.equipped_tool_uses > 0
            self._log(
                "work_started", c.id, f"{c.name} started work at the {site.name}.", summary=why
            )
        elif isinstance(action, Consume):
            c.inventory["food"] -= action.amount
            c.needs.hunger = max(0, c.needs.hunger - r.hunger_step * action.amount)
            self._log(
                "consumed",
                c.id,
                f"{c.name} ate {action.amount} food (hunger {c.needs.hunger}).",
                summary=why,
                food=-action.amount,
            )
        elif isinstance(action, Rest):
            place = winter.shelter_of(v, c.id) if r.survival else c.home
            act.type, act.destination, act.remaining_ticks = "resting", place, action.duration
            self._log("rest_started", c.id, f"{c.name} lay down to rest.", summary=why)
        elif isinstance(action, Wait):
            act.type, act.destination, act.remaining_ticks = "waiting", None, action.duration
            self._log("wait_started", c.id, f"{c.name} is waiting.", summary=why)
        elif isinstance(action, SendMessage):
            msg = Message(
                id=v.next_message_id,
                sender=c.id,
                recipient=action.recipient_id,
                text=action.text,
                sent_tick=v.tick,
                deliver_tick=v.tick + 1,
            )
            v.next_message_id += 1
            v.messages.append(msg)
            c.messages_sent_today += 1
            self._log(
                "message_sent",
                c.id,
                f'{c.name} to {self._name(msg.recipient)}: "{msg.text}"',
                target=msg.recipient,
                summary=why,
                message_id=msg.id,
            )
        elif isinstance(action, ProposeTrade):
            offer = self._new_offer(c.id, action.recipient_id, action.gives, action.requests)
            self._log(
                "trade_proposed",
                c.id,
                f"{c.name} offered {self._name(offer.recipient)} {offer.gives.describe()} "
                f"for {offer.requests.describe()} ({offer.id}).",
                target=offer.recipient,
                summary=why,
                offer_id=offer.id,
            )
        elif isinstance(action, CounterTrade):
            old = v.offers[action.offer_id]
            old.status, old.resolved_tick = "countered", v.tick
            new = self._new_offer(c.id, old.proposer, action.gives, action.requests, old.id)
            self._log(
                "trade_countered",
                c.id,
                f"{c.name} countered {old.id}: {new.gives.describe()} for "
                f"{new.requests.describe()} ({new.id}).",
                target=old.proposer,
                summary=why,
                offer_id=new.id,
            )
        elif isinstance(action, AcceptTrade):
            offer = v.offers[action.offer_id]
            proposer = v.citizens[offer.proposer]
            self._transfer(proposer, c, offer.gives)  # validated above, so both sides succeed
            self._transfer(c, proposer, offer.requests)
            offer.occupations = {p.id: p.occupation for p in (c, proposer)}
            offer.status, offer.resolved_tick = "accepted", v.tick
            self._log(
                "trade_accepted",
                c.id,
                f"Trade done: {proposer.name} gave {offer.gives.describe()} to {c.name} "
                f"for {offer.requests.describe()} ({offer.id}).",
                target=proposer.id,
                summary=why,
                offer_id=offer.id,
            )
        elif isinstance(action, RejectTrade):
            offer = v.offers[action.offer_id]
            offer.status, offer.resolved_tick = "rejected", v.tick
            self._log(
                "trade_rejected",
                c.id,
                f"{c.name} turned down {self._name(offer.proposer)}'s offer {offer.id}.",
                target=offer.proposer,
                summary=why,
                offer_id=offer.id,
            )
        elif isinstance(action, CancelTrade):
            offer = v.offers[action.offer_id]
            offer.status, offer.resolved_tick = "cancelled", v.tick
            self._log(
                "trade_cancelled",
                c.id,
                f"{c.name} withdrew offer {offer.id}.",
                target=offer.recipient,
                summary=why,
                offer_id=offer.id,
            )
        elif isinstance(action, GiveGift):
            other = v.citizens[action.recipient_id]
            self._transfer(c, other, action.items)
            self._log(
                "gift_given",
                c.id,
                f"{c.name} gave {other.name} {action.items.describe()} as a gift.",
                target=other.id,
                summary=why,
                **action.items.nonzero(),
            )

        if isinstance(action, TradeAction) and action.message:
            offer = v.offers[self.events[-1].data["offer_id"]]
            other = offer.recipient if c.id == offer.proposer else offer.proposer
            self._apply(c, SendMessage(recipient_id=other, text=action.message), why)
            v.messages[-1].offer_id = offer.id

    def _new_offer(
        self,
        proposer: str,
        recipient: str,
        gives: Items,
        requests: Items,
        parent: str | None = None,
    ) -> TradeOffer:
        v = self.village
        offer = TradeOffer(
            id=f"offer-{v.next_offer_id}",
            proposer=proposer,
            recipient=recipient,
            gives=gives.model_copy(),
            requests=requests.model_copy(),
            created_tick=v.tick,
            visible_from=v.tick + 1,
            expires_at=v.tick + v.rules.ticks_per_day,
            parent_id=parent,
        )
        v.next_offer_id += 1
        v.offers[offer.id] = offer
        return offer

    @staticmethod
    def _transfer(giver: Citizen, receiver: Citizen, items: Items) -> None:
        for item, n in items.nonzero().items():
            giver.inventory[item] -= n
            receiver.inventory[item] = receiver.count(item) + n

    def _complete_work(self, c: Citizen) -> None:
        """Revalidate inputs, then apply the actual output in one go (spec §7)."""
        v, r = self.village, self.village.rules
        missing = self._missing_inputs(c)
        if missing is not None:
            self._log(
                "work_failed", c.id, f"{c.name}'s work produced nothing: {missing}.", success=False
            )
            return
        job = v.job_of(c.id)
        if job.service == "builder":
            c.inventory["wood"] -= 2
            c.inventory["tools"] -= 1
            v.sheltered = True
            c.needs.energy = max(0, c.needs.energy - r.work_energy_cost - 5 * int(v.winter))
            self._log(
                "shelter_built",
                c.id,
                f"{c.name} insulated the village for winter.",
                wood=-2,
                tools=-1,
            )
            return
        if frontier.plant_or_harvest(self, c, job.workplace):
            return
        using_tool = c.activity.use_tool and c.equipped_tool_uses > 0 and job.tool_helps
        bonus = r.tool_bonus if using_tool else 0
        hungry = c.needs.hunger >= r.hungry_at
        conditions = food_multiplier(v.environment) if job.product == "food" else 1.0
        season = Fraction(1)
        if r.survival is not None and job.product == "food":
            season = winter.food_season_multiplier(v)
        amount = self._food_output(
            c, job.amount + bonus, hungry and job.hunger_halves, conditions, season
        )
        if job.draws_from_forest:
            amount = min(amount, v.forest_stock(job.workplace))
            if r.forest_limit:
                amount = min(amount, r.forest_limit - c.harvested_today)
                c.harvested_today += amount
            v.harvest_wood(job.workplace, amount)
        delta: dict[str, int] = {}
        for item, n in job.inputs.items():
            c.inventory[item] -= n
            delta[item] = -n
        c.inventory[job.product] = c.count(job.product) + amount
        delta[job.product] = delta.get(job.product, 0) + amount
        cost = r.work_energy_cost + 5 * int(v.winter)
        if r.survival is not None:
            cost += winter.work_energy_extra(v, c)
        if job.product == "food" and self.rules_version >= 3:  # field work (a storm floods it)
            cost = math.ceil(cost * exact_multiplier(v.environment, "field_energy_multiplier"))
        c.needs.energy = max(0, c.needs.energy - cost)
        made = ", ".join(f"{n:+d} {item}" for item, n in delta.items())
        note = " (tool used)" if using_tool else ""
        note += " (hungry: output halved)" if hungry and job.hunger_halves else ""
        if job.product == "food" and conditions != 1.0:
            note += f" (conditions: output x{conditions:g})"
        if season != 1:
            note += " (winter: little grows)"
        self._log("work_completed", c.id, f"{c.name} finished work: {made}{note}.", **delta)
        if using_tool:
            c.equipped_tool_uses -= 1
            if c.equipped_tool_uses == 0:
                self._log("tool_broke", c.id, f"{c.name}'s tool wore out.")

    # --- helpers ----------------------------------------------------------------

    def _missing_inputs(self, c: Citizen) -> str | None:
        job = self.village.job_of(c.id)
        v = self.village
        if c.weather_injury_until > v.tick:
            return "recovering from a weather injury"
        if v.rules.survival is not None and (blocked := winter.work_block(v, c)):
            return blocked
        if v.buildings[job.workplace].planned:
            return "the workplace has not been built"
        if pending := frontier.field_ready(v, job.workplace):
            return pending
        dispute = v.politics.dispute
        if dispute:
            if dispute.injury_until.get(c.id, 0) > v.tick:
                return "recovering from an injury"
            if (
                job.workplace == dispute.location
                and dispute.controller
                and v.politics.membership.get(c.id) != dispute.controller
            ):
                return "another clan controls the workplace"
        if v.buildings[job.workplace].kind == "workshop" and v.workshop_damaged(job.workplace):
            return "the workshop is storm-damaged"
        if job.service == "merchant":
            return "merchants trade goods instead of producing them"
        if job.service == "builder":
            if v.sheltered:
                return "the winter shelter is already built"
            return self._lacks(c, Items(wood=2, tools=1), "building requires")
        if any(c.count(item) < n for item, n in job.inputs.items()):
            have = Items(**{item: c.count(item) for item in job.inputs})
            return (
                f"needs {Items(**job.inputs).describe()} to work as a {c.occupation} "
                f"(has {have.describe()})"
            )
        limit = self.village.rules.forest_limit
        if job.draws_from_forest and limit and c.harvested_today >= limit:
            return "daily forest allowance reached"
        if job.draws_from_forest and v.forest_stock(job.workplace) <= 0:
            return "the forest has no wood left"
        return None

    def _name(self, cid: str) -> str:
        return self.village.citizens[cid].name

    @staticmethod
    def _yield(base: int, hungry: bool, multiplier: float = 1.0) -> int:
        """Spec §10: base (plus tool bonus) x event multiplier x hunger multiplier, rounded down."""
        return math.floor(base * multiplier * (0.5 if hungry else 1.0) + 1e-9)

    def _food_output(
        self,
        c: Citizen,
        base: int,
        hungry: bool,
        conditions: float,
        season: Fraction = Fraction(1),
    ) -> int:
        """Output of one work, by rules version. 1: always rounded down. 2: under changed
        conditions the rounded-off fraction is carried in thousandths. 3: carried exactly."""
        if self.rules_version == 1:
            return self._yield(base, hungry, conditions)
        if self.rules_version == 2:
            if conditions == 1.0:
                return self._yield(base, hungry)
            amount, c.food_carry = self._carried_yield(base, hungry, conditions, c.food_carry)
            return amount
        exact = exact_multiplier(self.village.environment, "food_yield_multiplier") * season
        if exact == 1:
            return self._yield(base, hungry)
        # A remainder saved under version 2 is folded into the exact one.
        total = base * exact * Fraction(1, 2 if hungry else 1)
        total += c.food_remainder + Fraction(c.food_carry, 1000)
        amount = math.floor(total)
        c.food_remainder, c.food_carry = total - amount, 0
        return amount

    @staticmethod
    def _carried_yield(base: int, hungry: bool, multiplier: float, carry: int) -> tuple[int, int]:
        """Like `_yield`, but the fraction rounded off is kept and added to the next work.
        Counted in whole thousandths so the result is exact and replays identically."""
        exact = round(base * multiplier * (0.5 if hungry else 1.0) * 1000) + carry
        return exact // 1000, exact % 1000

    def _path(self, c: Citizen, goal: tuple[int, int]) -> list[tuple[int, int]] | None:
        v = self.village
        return find_path(
            c.tile,
            goal,
            lambda t: 0 <= t[0] < v.width and 0 <= t[1] < v.height and t not in self._walls,
        )

    @staticmethod
    def _become_idle(c: Citizen) -> None:
        c.activity = type(c.activity)()

    def _log(
        self,
        kind: str,
        actor: str | None,
        message: str,
        success: bool = True,
        summary: str = "",
        target: str | None = None,
        **data: int | str,
    ) -> Event:
        event = Event(
            id=self._next_id,
            tick=self.village.tick,
            type=kind,
            actor=actor,
            target=target,
            success=success,
            message=message,
            summary=summary,
            data=data,
        )
        self._next_id += 1
        self.events.append(event)
        self._on_event(event)
        return event

    def _on_event(self, event: Event) -> None:
        """Every logged event passes through here once: relationships (and memory) update."""
        conflict.observe_exchange(self, event)
        first_contact.remember_event(self, event)
        self.relationships.apply_event(event, self.village, self.memory)
        self.memory.record_event(event, self.village)
        if event.type == "ruling_announced" and society_rules(self.rules_version):
            sides.after_ruling(self, event)
        if event.type == "help_requested" and society_rules(self.rules_version):
            sides.after_help_request(self, event)


def default_engine(village: Village | None = None) -> VillageEngine:
    from civilization.village.model import load_village
    from civilization.village.policy import RoutinePolicy

    village = village if village is not None else load_village()
    return VillageEngine(village, {cid: RoutinePolicy() for cid in village.citizens})
