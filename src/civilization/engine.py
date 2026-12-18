"""The simulation engine: the only code that changes world state.

One tick has three parts:
  1. Decide:  every agent observes the SAME pre-tick world and proposes an action.
  2. Resolve: proposals are validated and applied in fixed phases. Within a
              phase the order is shuffled with a seeded RNG, so clashes (two
              agents taking the last food) are settled fairly and reproducibly.
  3. Update:  needs decay and resources regrow.
"""

import random

from civilization import actions
from civilization.actions import (
    ACTION_TYPES,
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
from civilization.events import Event
from civilization.minds import Mind
from civilization.observation import Observation
from civilization.world import World, clamp_need

# Order matters:
# - Agents act where they started the tick, so movement is last.
# - Answers to offers come before new offers, and only offers from earlier
#   ticks can be answered, so nobody reacts to something they could not see.
PHASES: list[tuple[str, tuple[type, ...]]] = [
    ("self", (Consume, Rest, Wait, Craft)),
    ("gather", (Gather,)),
    ("respond", (RespondTrade,)),
    ("give", (Give,)),
    ("offer", (OfferTrade,)),
    ("talk", (Say,)),
    ("move", (Move,)),
]


class Simulation:
    def __init__(self, world: World, minds: dict[str, Mind], seed: int = 0) -> None:
        missing = sorted(set(world.agents) - set(minds))
        if missing:
            raise ValueError(f"no mind for agents: {missing}")
        self.world = world
        self.minds = minds
        self.rng = random.Random(seed)
        self.events: list[Event] = []
        self._last_tick_events: list[Event] = []

    def observe(self, agent_id: str) -> Observation:
        """Build a read-only view for one agent. Everything is copied."""
        agent = self.world.agents[agent_id]
        here = self.world.locations[agent.location]
        return Observation(
            tick=self.world.tick,
            day=self.world.day,
            ticks_per_day=self.world.ticks_per_day,
            me=agent.model_copy(deep=True),
            location=agent.location,
            neighbors=sorted(here.neighbors),
            resources_here={item: node.amount for item, node in here.resources.items()},
            others_here=sorted(
                other.id
                for other in self.world.agents.values()
                if other.location == agent.location and other.id != agent_id
            ),
            town_map=self.world.town_map(),
            rules=self.world.rules.model_copy(deep=True),
            offers_for_me=[o.model_copy() for o in self.world.offers if o.to_agent == agent_id],
            my_offers=[o.model_copy() for o in self.world.offers if o.from_agent == agent_id],
            recent_events=[
                e for e in self._last_tick_events if e.perceived_by(agent_id, agent.location)
            ],
        )

    def step(self) -> list[Event]:
        tick = self.world.tick
        agent_ids = sorted(self.world.agents)

        # 1. Decide. All observations are built before any state changes,
        #    so no agent can see another agent's action from this tick.
        observations = {aid: self.observe(aid) for aid in agent_ids}
        proposals: dict[str, Action] = {}
        for aid in agent_ids:
            action = self.minds[aid].decide(observations[aid])
            if not isinstance(action, ACTION_TYPES):
                raise TypeError(f"mind for {aid!r} returned {action!r}, not an Action")
            proposals[aid] = action

        # 2. Resolve in phases.
        events: list[Event] = []
        for _phase_name, kinds in PHASES:
            batch = [aid for aid in agent_ids if isinstance(proposals[aid], kinds)]
            self.rng.shuffle(batch)
            for aid in batch:
                events.append(self._resolve(aid, proposals[aid], tick))

        # 3. Update the world.
        events.extend(self._update_world(tick))

        self.world.tick += 1
        self.events.extend(events)
        self._last_tick_events = events
        return events

    def run(self, ticks: int) -> list[Event]:
        events: list[Event] = []
        for _ in range(ticks):
            events.extend(self.step())
        return events

    def _resolve(self, agent_id: str, action: Action, tick: int) -> Event:
        agent = self.world.agents[agent_id]
        label = actions.describe(action)
        target = actions.target_of(action, self.world)
        reason = actions.validate(action, agent, self.world)
        if reason is not None:
            return Event(
                tick=tick,
                agent_id=agent_id,
                kind="action",
                action=label,
                success=False,
                detail=reason,
                thought=action.thought,
                location=agent.location,
                target=target,
            )
        detail = actions.apply(action, agent, self.world)
        return Event(
            tick=tick,
            agent_id=agent_id,
            kind="action",
            action=label,
            detail=detail,
            thought=action.thought,
            location=agent.location,  # after a move this is the destination
            target=target,
        )

    def _expire_offers(self, tick: int) -> list[Event]:
        ttl = self.world.rules.offer_ttl
        expired = [o for o in self.world.offers if tick - o.tick + 1 >= ttl]
        events = []
        for offer in expired:
            self.world.offers.remove(offer)
            self.world.agents[offer.from_agent].adjust_feeling(offer.to_agent, -1)
            events.append(
                Event(
                    tick=tick,
                    agent_id=offer.from_agent,
                    kind="status",
                    detail=f"offer {offer.id} to {offer.to_agent} expired unanswered",
                    target=offer.to_agent,
                    location=self.world.agents[offer.from_agent].location,
                )
            )
        return events

    def _update_world(self, tick: int) -> list[Event]:
        rules = self.world.rules
        events: list[Event] = []
        for aid in sorted(self.world.agents):
            needs = self.world.agents[aid].needs
            was_fed, was_rested = needs.satiety > 0, needs.energy > 0
            needs.satiety = clamp_need(needs.satiety - rules.satiety_decay)
            needs.energy = clamp_need(needs.energy - rules.energy_decay)
            # Report only the moment a need hits zero, not every tick after.
            where = self.world.agents[aid].location
            if was_fed and needs.satiety == 0:
                events.append(
                    Event(
                        tick=tick, agent_id=aid, kind="status", detail="is starving", location=where
                    )
                )
            if was_rested and needs.energy == 0:
                events.append(
                    Event(
                        tick=tick,
                        agent_id=aid,
                        kind="status",
                        detail="is exhausted",
                        location=where,
                    )
                )
        events.extend(self._expire_offers(tick))
        for name in sorted(self.world.locations):
            for node in self.world.locations[name].resources.values():
                node.amount = min(node.max_amount, node.amount + node.regen_per_tick)
        return events
