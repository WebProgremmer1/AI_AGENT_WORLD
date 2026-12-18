"""The world engine: the only code that changes village state.

Each tick, in this order (spec §13):
  1. advance ongoing activities: walking one tile, work, rest, waiting
  2. at a day boundary: the daily meal for everyone, forest regrowth
  3. every idle citizen decides; actions are validated and scheduled one citizen at a time,
     each against the state left by the previous one (the order rotates daily for fairness)

The policy is consulted only when a citizen is idle. Walking and multi-tick work run
without it, so a future LLM policy is asked for meaningful decisions, not every step.
"""

import math

from civilization.village.actions import Consume, Decision, MoveTo, Rest, Wait, Work
from civilization.village.events import Event
from civilization.village.model import WORKPLACE, Citizen, Village
from civilization.village.observation import Observation, PlaceInfo
from civilization.village.pathfinding import find_path
from civilization.village.policy import Policy

NEARBY_TILES = 3
FEED_MEMORY = 5000  # events kept in memory (persistence arrives in Milestone 3)


class VillageEngine:
    def __init__(self, village: Village, policies: dict[str, Policy]) -> None:
        if set(policies) != set(village.citizens):
            raise ValueError("need exactly one policy per citizen")
        self.village = village
        self.policies = policies
        self.events: list[Event] = []
        self._next_id = 1
        self._walls = village.walls()

    # --- public ---------------------------------------------------------------

    def step(self) -> list[Event]:
        v = self.village
        v.tick += 1
        start = len(self.events)
        order = self.turn_order()
        for cid in order:
            self._advance(v.citizens[cid])
        if v.tick % v.rules.ticks_per_day == 0:
            self._day_boundary(order)
        for cid in order:
            if v.citizens[cid].activity.type == "idle":
                self._decide(v.citizens[cid])
        if len(self.events) > FEED_MEMORY:
            del self.events[: len(self.events) - FEED_MEMORY]
            start = max(0, start - (len(self.events) - FEED_MEMORY))
        return self.events[start:] if start < len(self.events) else []

    def run(self, ticks: int) -> list[Event]:
        new: list[Event] = []
        for _ in range(ticks):
            new += self.step()
        return new

    def turn_order(self) -> list[str]:
        ids = sorted(self.village.citizens)
        k = self.village.day % len(ids) if ids else 0
        return ids[k:] + ids[:k]

    def observe(self, cid: str) -> Observation:
        v = self.village
        me = v.citizens[cid]
        here = v.building_at(me.tile)
        stock = {"wood": v.woodlot_stock} if here is not None and here.kind == "forest" else {}
        nearby = [
            o.id
            for o in v.citizens.values()
            if o.id != cid and abs(o.x - me.x) + abs(o.y - me.y) <= NEARBY_TILES
        ]
        mine = [e for e in self.events if e.actor == cid][-5:]
        return Observation(
            tick=v.tick,
            day=v.day,
            ticks_per_day=v.rules.ticks_per_day,
            me=me.model_copy(deep=True),
            location=here.id if here else None,
            places={
                b.id: PlaceInfo(id=b.id, name=b.name, kind=b.kind, door=b.door)
                for b in v.buildings.values()
            },
            nearby=sorted(nearby),
            visible_stock=stock,
            rules=v.rules.model_copy(),
            recent_results=[e.model_copy() for e in mine],
        )

    def snapshot(self) -> dict:
        """Public view for the map: positions and visible activity, no private state."""
        v = self.village
        return {
            "tick": v.tick,
            "day": v.day,
            "ticks_per_day": v.rules.ticks_per_day,
            "time_of_day": v.tick % v.rules.ticks_per_day,
            "width": v.width,
            "height": v.height,
            "population": len(v.citizens),
            "active_event": None,
            "woodlot_stock": v.woodlot_stock,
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
                    "destination": c.activity.destination,
                }
                for c in sorted(v.citizens.values(), key=lambda c: c.id)
            ],
        }

    def citizen_details(self, cid: str, recent: int = 20) -> dict:
        """Everything about one citizen, for the inspector (an observer tool)."""
        c = self.village.citizens[cid]
        here = self.village.building_at(c.tile)
        return {
            **c.model_dump(),
            "location": here.id if here else None,
            "recent_events": [e.model_dump() for e in self.events if e.actor == cid][-recent:],
        }

    # --- tick phases ------------------------------------------------------------

    def _advance(self, c: Citizen) -> None:
        act = c.activity
        if act.type == "moving":
            c.x, c.y = act.path.pop(0)
            if not act.path:
                place = self.village.buildings[act.destination or ""]
                self._log("arrived", c.id, f"{c.name} arrived at {place.name}.")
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

    def _day_boundary(self, order: list[str]) -> None:
        v, r = self.village, self.village.rules
        for cid in order:
            c = v.citizens[cid]
            if c.count("food") >= r.daily_food:
                c.inventory["food"] -= r.daily_food
                c.needs.hunger = max(0, c.needs.hunger - r.hunger_step)
                self._log("daily_meal", c.id, f"{c.name} ate the daily meal.", food=-r.daily_food)
            else:
                c.needs.hunger = min(100, c.needs.hunger + r.hunger_step)
                self._log(
                    "went_hungry",
                    c.id,
                    f"{c.name} had no food for the daily meal (hunger {c.needs.hunger}).",
                    success=False,
                )
        before = v.woodlot_stock
        v.woodlot_stock = min(r.woodlot_capacity, v.woodlot_stock + r.woodlot_regrowth)
        if v.woodlot_stock != before:
            self._log(
                "regrowth",
                None,
                f"The forest regrew to {v.woodlot_stock} wood.",
                wood=v.woodlot_stock - before,
            )
        self._log("new_day", None, f"Day {v.day} begins.")

    def _decide(self, c: Citizen) -> None:
        decision = self.policies[c.id].decide(self.observe(c.id))
        if not isinstance(decision, Decision):
            raise TypeError(f"policy for {c.id} returned {type(decision).__name__}, not Decision")
        if decision.current_goal and decision.current_goal != c.current_goal:
            c.current_goal = decision.current_goal
            self._log("goal_changed", c.id, f"{c.name}'s goal is now: {c.current_goal}")
        c.last_summary = decision.summary
        action = decision.action
        error = self.validate(c, action)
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
        self._schedule(c, action, decision.summary)

    # --- actions ----------------------------------------------------------------

    def validate(self, c: Citizen, action: MoveTo | Work | Consume | Rest | Wait) -> str | None:
        """Why this action isn't allowed right now, or None if it is. Never changes state."""
        v, r = self.village, self.village.rules
        if isinstance(action, MoveTo):
            place = v.buildings.get(action.destination_id)
            if place is None:
                return f"there is no place called {action.destination_id!r}"
            path = self._path(c, place.door)
            if path is None:
                return f"{place.name} can't be reached"
            if not path:
                return f"already at {place.name}"
            return None
        if isinstance(action, Work):
            site = v.buildings[WORKPLACE[c.occupation]]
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
            home = v.buildings[c.home]
            if c.tile != home.door:
                return f"can only rest at {home.name}"
            if action.duration > r.max_duration:
                return f"can rest at most {r.max_duration} ticks at a time"
            return None
        if action.duration > r.max_duration:
            return f"can wait at most {r.max_duration} ticks at a time"
        return None

    def _schedule(
        self, c: Citizen, action: MoveTo | Work | Consume | Rest | Wait, why: str
    ) -> None:
        v, r = self.village, self.village.rules
        act = c.activity
        if isinstance(action, MoveTo):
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
            site = v.buildings[WORKPLACE[c.occupation]]
            tool_helps = c.occupation in ("farmer", "lumberjack")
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
            act.type, act.destination, act.remaining_ticks = "resting", c.home, action.duration
            self._log("rest_started", c.id, f"{c.name} lay down to rest.", summary=why)
        else:
            act.type, act.destination, act.remaining_ticks = "waiting", None, action.duration
            self._log("wait_started", c.id, f"{c.name} is waiting.", summary=why)

    def _complete_work(self, c: Citizen) -> None:
        """Revalidate inputs, then apply the actual output in one go (spec §7)."""
        v, r = self.village, self.village.rules
        missing = self._missing_inputs(c)
        if missing is not None:
            self._log(
                "work_failed", c.id, f"{c.name}'s work produced nothing: {missing}.", success=False
            )
            return
        using_tool = c.activity.use_tool and c.equipped_tool_uses > 0
        bonus = r.tool_bonus if using_tool else 0
        hungry = c.needs.hunger >= r.hungry_at
        if c.occupation == "farmer":
            amount = self._yield(r.farm_yield + bonus, hungry)
            c.inventory["food"] += amount
            delta = {"food": amount}
        elif c.occupation == "lumberjack":
            amount = min(self._yield(r.wood_yield + bonus, hungry), v.woodlot_stock)
            v.woodlot_stock -= amount
            c.inventory["wood"] += amount
            delta = {"wood": amount}
        else:  # toolmaker: a tool is discrete, so hunger doesn't halve it
            c.inventory["wood"] -= r.tool_wood_cost
            c.inventory["tools"] += 1
            delta = {"wood": -r.tool_wood_cost, "tools": 1}
        c.needs.energy = max(0, c.needs.energy - r.work_energy_cost)
        made = ", ".join(f"{n:+d} {item}" for item, n in delta.items())
        note = " (tool used)" if using_tool else ""
        note += " (hungry: output halved)" if hungry and c.occupation != "toolmaker" else ""
        self._log("work_completed", c.id, f"{c.name} finished work: {made}{note}.", **delta)
        if using_tool:
            c.equipped_tool_uses -= 1
            if c.equipped_tool_uses == 0:
                self._log("tool_broke", c.id, f"{c.name}'s tool wore out.")

    # --- helpers ----------------------------------------------------------------

    def _missing_inputs(self, c: Citizen) -> str | None:
        r = self.village.rules
        if c.occupation == "toolmaker" and c.count("wood") < r.tool_wood_cost:
            return f"needs {r.tool_wood_cost} wood to make a tool (has {c.count('wood')})"
        if c.occupation == "lumberjack" and self.village.woodlot_stock <= 0:
            return "the forest has no wood left"
        return None

    @staticmethod
    def _yield(base: int, hungry: bool) -> int:
        return math.floor(base / 2) if hungry else base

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
        **data: int | str,
    ) -> Event:
        event = Event(
            id=self._next_id,
            tick=self.village.tick,
            type=kind,
            actor=actor,
            success=success,
            message=message,
            summary=summary,
            data=data,
        )
        self._next_id += 1
        self.events.append(event)
        return event


def default_engine() -> VillageEngine:
    from civilization.village.model import load_village
    from civilization.village.policy import RoutinePolicy

    village = load_village()
    return VillageEngine(village, {cid: RoutinePolicy() for cid in village.citizens})
