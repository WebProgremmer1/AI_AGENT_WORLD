"""What one citizen knows when it decides. Others' inventories and goals are not included."""

from pydantic import BaseModel

from civilization.village.events import Event
from civilization.village.memory import Recall
from civilization.village.model import (
    Citizen,
    Contract,
    HelpRequest,
    Job,
    Message,
    Rules,
    Tile,
    TradeOffer,
)
from civilization.village.relationships import Relationship
from civilization.village.world_events import RULES_VERSION, EnvironmentEvent


class PlaceInfo(BaseModel):
    id: str
    name: str
    kind: str
    door: Tile


class PublicCitizen(BaseModel):
    """What anyone in the village can see about another citizen."""

    id: str
    name: str
    occupation: str
    location: str | None  # building id, or None when on the road
    tile: Tile | None
    activity: str
    distance: int


class GroupView(BaseModel):
    """What a member knows of their own group: its store, ration and who is barred. The
    leader's private case notes (unseen losses, cases, accusations) are not included."""

    id: str
    name: str
    purpose: str
    leader: str
    members: list[str]
    store_food: int
    store_door: str  # building id where the store is kept
    ration_per_day: int
    barred: dict[str, int] = {}  # citizen -> tick when barring ends


class Observation(BaseModel):
    tick: int
    day: int
    ticks_per_day: int
    me: Citizen
    location: str | None  # building whose door I'm standing on
    places: dict[str, PlaceInfo]
    nearby: list[str]  # citizens within a few tiles
    visible_stock: dict[str, int]  # resource stock I can see from where I stand
    rules: Rules
    jobs: dict[str, Job] = {}  # every job in the village, by name
    recent_results: list[Event]
    citizens: list[PublicCitizen] = []
    new_messages: list[Message] = []  # arrived since my last decision
    conversation: list[Message] = []  # recent messages I sent or received
    offers_for_me: list[TradeOffer] = []  # pending offers I can answer
    contracts: list[Contract] = []
    community: dict = {}
    local_places: dict[str, str] = {}
    first_contact: dict | None = None
    construction: dict[str, int] = {}
    building_forest: str | None = None
    voted: bool = False
    available: dict[str, str] = {}
    clan_knowledge: dict | None = None
    clan_statements: dict[int, list[str]] = {}
    clan_diplomacy: list[str] = []
    my_offers: list[TradeOffer] = []  # my pending offers
    relationships: dict[str, Relationship] = {}  # my own view of others (last changes only)
    active_events: list[EnvironmentEvent] = []  # public conditions everyone knows about
    recall: Recall | None = None  # my retrieved memories and beliefs (set before deciding)
    rules_version: int = RULES_VERSION  # which rule set this village runs under
    my_group: GroupView | None = None  # my group, its store and ration (rules version 4)
    stores: dict[str, str] = {}  # group id -> building id of its food store (rules version 4)
    my_help_requests: list[HelpRequest] = []  # open, or made today (rules version 4)
    refused_me: list[str] = []  # who refused my requests for help lately (rules version 4)
    survival: dict | None = None  # winter, food and health facts I can know (docs/survival.md)
    triggers: list[str] = []  # why I'm being asked to decide now (set by the orchestrator)
