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


class TradeAction(BaseModel):
    message: str = ""


class ProposeTrade(TradeAction):
    """Offer `gives` (from you) in exchange for `requests` (from them)."""

    type: Literal["propose_trade"] = "propose_trade"
    recipient_id: str
    gives: Items
    requests: Items


class AcceptTrade(TradeAction):
    type: Literal["accept_trade"] = "accept_trade"
    offer_id: str


class RejectTrade(TradeAction):
    type: Literal["reject_trade"] = "reject_trade"
    offer_id: str


class CounterTrade(TradeAction):
    """Reply to an offer with new terms: `gives` from you, `requests` from them."""

    type: Literal["counter_trade"] = "counter_trade"
    offer_id: str
    gives: Items
    requests: Items


class CancelTrade(TradeAction):
    type: Literal["cancel_trade"] = "cancel_trade"
    offer_id: str


class GiveGift(BaseModel):
    """Give goods to someone next to you, asking nothing back."""

    type: Literal["give_gift"] = "give_gift"
    recipient_id: str
    items: Items


class ProposeContract(BaseModel):
    type: Literal["propose_contract"] = "propose_contract"
    recipient_id: str
    delivery: Items
    advance: Items = Items()
    due_tick: int = Field(ge=1)


class AnswerContract(BaseModel):
    type: Literal["answer_contract"] = "answer_contract"
    contract_id: str
    accept: bool


class Deliver(BaseModel):
    type: Literal["deliver"] = "deliver"
    contract_id: str


class Train(BaseModel):
    type: Literal["train"] = "train"
    occupation: str


class Contribute(BaseModel):
    type: Literal["contribute"] = "contribute"
    food: int = Field(ge=1, le=20)


class Vote(BaseModel):
    type: Literal["vote"] = "vote"
    limit: int = Field(ge=1, le=5)
    day: int = Field(ge=0)


class Repair(BaseModel):
    type: Literal["repair"] = "repair"


class Quarry(BaseModel):
    type: Literal["quarry"] = "quarry"


class DrawRation(BaseModel):
    """Take your daily ration from your group's food store, standing at its door."""

    type: Literal["draw_ration"] = "draw_ration"


class Deposit(BaseModel):
    """Put food into your group's store, standing at its door."""

    type: Literal["deposit"] = "deposit"
    food: int = Field(ge=1)


class AskForHelp(BaseModel):
    """Ask one villager for food. They answer when they next decide; no answer by the end
    of the next day counts as a refusal."""

    type: Literal["ask_for_help"] = "ask_for_help"
    to: str
    food: int = Field(1, ge=1, le=3)


class ClanStatement(BaseModel):
    type: Literal["clan_statement"] = "clan_statement"
    incident: int = Field(ge=0)
    statement: Literal["accuse", "suspect", "testify", "mislead", "withhold"]


class ClanDiplomacy(BaseModel):
    type: Literal["clan_diplomacy"] = "clan_diplomacy"
    choice: Literal["demand", "reject", "declare", "peace", "accept", "ceasefire", "contest"]


class ContactResponse(BaseModel):
    type: Literal["contact_response"] = "contact_response"
    choice: Literal["greet", "observe", "threaten", "warn", "leave"]
    visitor: str


class Build(BaseModel):
    type: Literal["build"] = "build"
    site: str


class GatherWood(BaseModel):
    type: Literal["gather_wood"] = "gather_wood"


class StockFirewood(BaseModel):
    """Stack wood you carry on the woodpile of the house you sleep in (survival villages)."""

    type: Literal["stock_firewood"] = "stock_firewood"
    wood: int = Field(1, ge=1, le=20)


class RepairHome(BaseModel):
    """Mend a house in poor repair, standing at its door. Costs wood; takes time."""

    type: Literal["repair_home"] = "repair_home"
    house_id: str


class InsulateHome(BaseModel):
    """Insulate a sound house so it keeps warm on less firewood. Costs wood; takes time."""

    type: Literal["insulate_home"] = "insulate_home"
    house_id: str


class Preserve(BaseModel):
    """Smoke fresh food over the fire at home so it keeps through winter. Uses wood."""

    type: Literal["preserve"] = "preserve"
    food: int = Field(1, ge=1, le=10)


class PrepareMedicine(BaseModel):
    """Healers only: gather herbs at a forest and prepare one medicine. Not in winter."""

    type: Literal["prepare_medicine"] = "prepare_medicine"


class Treat(BaseModel):
    """Healers only: use one medicine to treat a sick villager next to you."""

    type: Literal["treat"] = "treat"
    patient_id: str


class Care(BaseModel):
    """Sit with a sick villager next to you; brings a meal if they have none and you do."""

    type: Literal["care"] = "care"
    patient_id: str


SURVIVAL_ACTIONS = (
    StockFirewood,
    RepairHome,
    InsulateHome,
    Preserve,
    PrepareMedicine,
    Treat,
    Care,
)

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
    | Contribute
    | Vote
    | Repair
    | Quarry
    | Train
    | ProposeContract
    | AnswerContract
    | Deliver
    | GiveGift
    | DrawRation
    | Deposit
    | AskForHelp
    | ClanStatement
    | ClanDiplomacy
    | ContactResponse
    | Build
    | GatherWood
    | StockFirewood
    | RepairHome
    | InsulateHome
    | Preserve
    | PrepareMedicine
    | Treat
    | Care
)
Action = Annotated[AnyAction, Field(discriminator="type")]


class Decision(BaseModel):
    """The policy contract (spec §5): one action, an optional new current goal, a short summary.

    The summary is shown in the inspector. It is the citizen's stated reason, not proof:
    the event log records what actually happened.
    """

    action: Action
    previous_goal_status: Literal["achieved", "abandoned", "revised"] = "revised"
    current_goal: str | None = None
    summary: str = Field("", max_length=300)
