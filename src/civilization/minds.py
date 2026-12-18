"""Minds decide what an agent wants to do. They never touch world state.

Any object with a `decide(observation) -> Action` method is a Mind. M1 uses
rule-based ScriptedMinds; M2 adds an LLM-backed mind with the same interface.
"""

from typing import Protocol

from civilization.actions import Action, Consume, Gather, Move, Rest, Wait
from civilization.observation import Observation
from civilization.world import shortest_path


class Mind(Protocol):
    def decide(self, observation: Observation) -> Action: ...


class ScriptedMind:
    """Simple priorities: rest if tired, eat if hungry, otherwise work."""

    def __init__(
        self,
        work_location: str,
        food_location: str = "farm",
        hungry_below: int = 50,
        tired_below: int = 25,
    ) -> None:
        self.work_location = work_location
        self.food_location = food_location
        self.hungry_below = hungry_below
        self.tired_below = tired_below

    def decide(self, observation: Observation) -> Action:
        me = observation.me
        if me.needs.energy < self.tired_below:
            return Rest()
        if me.needs.satiety < self.hungry_below:
            if me.count("food") > 0:
                return Consume(item="food")
            if observation.resources_here.get("food", 0) > 0:
                return Gather(item="food")
            return self._walk_to(observation, self.food_location)
        if observation.location != self.work_location:
            return self._walk_to(observation, self.work_location)
        available = sorted(item for item, n in observation.resources_here.items() if n > 0)
        if available:
            return Gather(item=available[0])
        return Wait()

    @staticmethod
    def _walk_to(observation: Observation, target: str) -> Action:
        path = shortest_path(observation.town_map, observation.location, target)
        return Move(to=path[0]) if path else Wait()
