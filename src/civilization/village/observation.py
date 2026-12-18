"""What one citizen knows when it decides. Others' inventories and goals are not included."""

from pydantic import BaseModel

from civilization.village.events import Event
from civilization.village.model import Citizen, Rules, Tile


class PlaceInfo(BaseModel):
    id: str
    name: str
    kind: str
    door: Tile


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
    recent_results: list[Event]
