"""Changing circumstances: each day the town gets a weather condition.

Conditions change resource regrowth, energy use and which places are
reachable. Agents are told the day's news and have to adapt; nothing in the
code tells them how.
"""

import random

from pydantic import BaseModel, Field


class Condition(BaseModel):
    name: str
    news: str
    regen_factor: dict[str, float] = Field(default_factory=dict)  # item -> multiplier
    extra_energy_decay: int = 0
    blocked: list[str] = Field(default_factory=list)  # unreachable locations


CONDITIONS: dict[str, Condition] = {
    c.name: c
    for c in [
        Condition(name="normal", news="The weather is mild."),
        Condition(
            name="drought",
            news="Drought: crops are not growing today and the water runs low.",
            regen_factor={"food": 0.0, "water": 0.5},
        ),
        Condition(
            name="bumper_harvest",
            news="Bumper harvest: food is growing twice as fast today.",
            regen_factor={"food": 2.0},
        ),
        Condition(
            name="cold_snap",
            news="Cold snap: everyone tires faster today.",
            extra_energy_decay=1,
        ),
        Condition(
            name="storm",
            news="Storm: the woods are too dangerous to enter today; wood does not regrow.",
            regen_factor={"wood": 0.0},
            blocked=["forest", "grove"],
        ),
    ]
}

# Relative likelihood of each condition on a given day.
WEIGHTS = {"normal": 55, "drought": 12, "bumper_harvest": 11, "cold_snap": 11, "storm": 11}


def roll_condition(rng: random.Random) -> str:
    names = sorted(WEIGHTS)
    return rng.choices(names, weights=[WEIGHTS[n] for n in names])[0]
