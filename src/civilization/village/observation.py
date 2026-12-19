"""What one citizen knows when it decides. Others' inventories and goals are not included."""

from pydantic import BaseModel

from civilization.village.events import Event
from civilization.village.memory import Recall
from civilization.village.model import Citizen, Contract, Job, Message, Rules, Tile, TradeOffer
from civilization.village.relationships import Relationship
from civilization.village.world_events import EnvironmentEvent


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
    triggers: list[str] = []  # why I'm being asked to decide now (set by the orchestrator)
