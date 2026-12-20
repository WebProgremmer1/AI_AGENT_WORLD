"""What one agent perceives on its turn.

An Observation is built from deep copies of the world state, so a mind can
read it freely but can never change the world through it.
"""

from pydantic import BaseModel

from civilization.events import Event
from civilization.world import AgentState, Rules, TradeOffer


class Observation(BaseModel):
    tick: int
    day: int
    ticks_per_day: int
    me: AgentState
    location: str
    neighbors: list[str]
    resources_here: dict[str, int]
    others_here: list[str]
    town_map: dict[str, list[str]]
    rules: Rules
    news: str  # today's weather / town news
    offers_for_me: list[TradeOffer]
    my_offers: list[TradeOffer]
    # Last tick's events this agent noticed: its own, those aimed at it, and
    # anything that happened where it now stands.
    recent_events: list[Event]
