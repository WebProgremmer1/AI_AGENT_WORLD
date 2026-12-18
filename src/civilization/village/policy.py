"""Decision policies. The engine only needs `decide(observation) -> Decision`.

`RoutinePolicy` is the deterministic mock for development and tests (spec §15 M1):
eat when hungry, rest when tired, otherwise go to work. It is scaffolding, not the
citizens' real autonomous behaviour, which comes from the LLM policy in Milestone 2.
"""

import math
from typing import Protocol

from civilization.village.actions import Consume, Decision, MoveTo, Rest, Wait, Work
from civilization.village.model import WORKPLACE
from civilization.village.observation import Observation


class Policy(Protocol):
    def decide(self, observation: Observation) -> Decision: ...


class RoutinePolicy:
    def __init__(self) -> None:
        self.forest_empty_on_day: int | None = None  # remembered so it doesn't walk back and forth

    def decide(self, obs: Observation) -> Decision:
        me, rules = obs.me, obs.rules
        if obs.visible_stock.get("wood") == 0:
            self.forest_empty_on_day = obs.day
        work_site = WORKPLACE[me.occupation]
        if me.needs.hunger >= rules.hungry_at and me.count("food") > 0:
            return Decision(action=Consume(amount=1), summary="I'm hungry, so I eat.")
        if me.needs.energy < rules.min_work_energy + rules.work_energy_cost:
            if obs.location != me.home:
                return Decision(action=MoveTo(destination_id=me.home), summary="Tired; going home.")
            ticks = math.ceil((100 - me.needs.energy) / rules.rest_energy_per_tick)
            return Decision(action=Rest(duration=ticks), summary="Resting until I'm fresh.")
        if me.occupation == "toolmaker" and me.count("wood") < rules.tool_wood_cost:
            return self._idle(obs, "I have no wood to make tools.")
        if me.occupation == "lumberjack" and self.forest_empty_on_day == obs.day:
            return self._idle(obs, "The forest is empty; waiting for it to regrow.")
        if obs.location != work_site:
            return Decision(action=MoveTo(destination_id=work_site), summary="Heading to work.")
        return Decision(action=Work(), summary="Working.")

    @staticmethod
    def _idle(obs: Observation, reason: str) -> Decision:
        if obs.location != obs.me.home:
            return Decision(action=MoveTo(destination_id=obs.me.home), summary=reason)
        return Decision(action=Wait(duration=obs.ticks_per_day // 4), summary=reason)
