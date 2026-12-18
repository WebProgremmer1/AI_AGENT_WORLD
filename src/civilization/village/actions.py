"""What a citizen can ask for. A policy returns a Decision; the engine decides what happens."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from civilization.village.model import Items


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


class SendMessage(BaseModel):
    """Send a message to anyone in the village. It arrives on the next tick."""

    type: Literal["send_message"] = "send_message"
    recipient_id: str
    text: str = Field(min_length=1)


class ProposeTrade(BaseModel):
    """Offer `gives` (from you) in exchange for `requests` (from them)."""

    type: Literal["propose_trade"] = "propose_trade"
    recipient_id: str
    gives: Items
    requests: Items


class AcceptTrade(BaseModel):
    type: Literal["accept_trade"] = "accept_trade"
    offer_id: str


class RejectTrade(BaseModel):
    type: Literal["reject_trade"] = "reject_trade"
    offer_id: str


class CounterTrade(BaseModel):
    """Reply to an offer with new terms: `gives` from you, `requests` from them."""

    type: Literal["counter_trade"] = "counter_trade"
    offer_id: str
    gives: Items
    requests: Items


class CancelTrade(BaseModel):
    type: Literal["cancel_trade"] = "cancel_trade"
    offer_id: str


class GiveGift(BaseModel):
    """Give goods to someone next to you, asking nothing back."""

    type: Literal["give_gift"] = "give_gift"
    recipient_id: str
    items: Items


AnyAction = (
    MoveTo
    | Work
    | Consume
    | Rest
    | Wait
    | SendMessage
    | ProposeTrade
    | AcceptTrade
    | RejectTrade
    | CounterTrade
    | CancelTrade
    | GiveGift
)
Action = Annotated[AnyAction, Field(discriminator="type")]


class Decision(BaseModel):
    """The policy contract (spec §5): one action, an optional new current goal, a short summary.

    The summary is shown in the inspector. It is the citizen's stated reason, not proof:
    the event log records what actually happened.
    """

    action: Action
    current_goal: str | None = None
    summary: str = Field("", max_length=300)
