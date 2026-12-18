"""What a citizen can ask for. A policy returns a Decision; the engine decides what happens."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field


class MoveTo(BaseModel):
    """Walk to a building. The engine pathfinds and moves one tile per tick."""

    type: Literal["move_to"] = "move_to"
    destination_id: str


class Work(BaseModel):
    """Do your occupation's work at your workplace (takes several ticks)."""

    type: Literal["work"] = "work"
    use_tool: bool = True


class Consume(BaseModel):
    """Eat food now, on top of the automatic daily meal."""

    type: Literal["consume"] = "consume"
    amount: int = Field(1, ge=1)


class Rest(BaseModel):
    """Rest at your home to restore energy."""

    type: Literal["rest"] = "rest"
    duration: int = Field(1, ge=1)


class Wait(BaseModel):
    type: Literal["wait"] = "wait"
    duration: int = Field(1, ge=1)


Action = Annotated[MoveTo | Work | Consume | Rest | Wait, Field(discriminator="type")]


class Decision(BaseModel):
    """The policy contract (spec §5): one action, an optional new current goal, a short summary.

    The summary is shown in the inspector. It is the citizen's stated reason, not proof:
    the event log records what actually happened.
    """

    action: Action
    current_goal: str | None = None
    summary: str = Field("", max_length=300)
