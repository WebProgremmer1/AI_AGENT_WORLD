"""Dilemmas: moments that matter, posed by the engine's rules (rules version 4).

A dilemma offers one villager a few valid options, built only from what that villager
knows. The engine asks the villager's policy for an answer before its next decision,
records every answer in `engine.answers`, and replays those answers exactly.

Scripted villagers answer by weighted sampling: the weights come from their traits (set by
whoever poses the dilemma), and the draw comes from a hash of (citizen, tick, kind), so a
run repeats without saving any random state. Traits weight choices, never decide them:
every option with a nonzero weight can be chosen.
"""

import hashlib
from typing import Literal

from pydantic import BaseModel, Field

DilemmaKind = Literal[
    "help",
    "theft",
    "report",
    "response",
    "ruling",
    "recruit",
    "join",
    # survival villages (docs/survival.md)
    "shelter",
    "ration",
    "stash",
    "isolate",
    "treat",
    "winter_plan",
]


class Option(BaseModel):
    id: str
    text: str
    weight: float = Field(ge=0)  # scripted base weight; 0 = never chosen by the script


class Dilemma(BaseModel):
    id: int
    kind: DilemmaKind
    citizen: str
    tick: int  # when it was posed
    options: list[Option]
    context: list[str]  # what the villager knows, one short line each
    subject: str | None = None  # the other villager, if any
    group: str | None = None
    amount: int = 0
    about_event: int | None = None

    def option_ids(self) -> list[str]:
        return [o.id for o in self.options]


def draw(d: Dilemma) -> float:
    """A repeatable number in [0, 1) for this citizen, tick and kind."""
    digest = hashlib.sha256(f"{d.citizen}:{d.tick}:{d.kind}".encode()).hexdigest()
    return int(digest[:8], 16) / 2**32


def scripted_answer(d: Dilemma) -> str:
    """Pick an option id with probability proportional to its weight."""
    total = sum(o.weight for o in d.options)
    if total <= 0:
        raise ValueError(f"dilemma {d.id} has no option with a positive weight")
    target = draw(d) * total
    running = 0.0
    for o in d.options:
        running += o.weight
        if o.weight > 0 and target < running:
            return o.id
    return next(o.id for o in reversed(d.options) if o.weight > 0)  # float rounding
