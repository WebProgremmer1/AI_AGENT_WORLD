"""World state as plain data models.

These classes hold data and check that it is consistent. They contain no
simulation rules, and only the engine changes them.
"""

from collections import deque
from typing import Self

from pydantic import BaseModel, Field, model_validator

NEED_MAX = 100


def clamp_need(value: int) -> int:
    """Keep a need value inside 0..NEED_MAX."""
    return max(0, min(NEED_MAX, value))


class Needs(BaseModel):
    """0 = desperate, 100 = fully satisfied."""

    satiety: int = NEED_MAX
    energy: int = NEED_MAX


class ResourceNode(BaseModel):
    """A gatherable resource at a location that regrows each tick up to a cap."""

    amount: int
    max_amount: int
    regen_per_tick: int = 0


class Location(BaseModel):
    name: str
    neighbors: list[str] = Field(default_factory=list)
    resources: dict[str, ResourceNode] = Field(default_factory=dict)


class Relationship(BaseModel):
    """How one agent feels about another, built up from interactions."""

    score: int = 0  # -100 (enemy) .. 100 (close friend)
    conversations: int = 0
    trades: int = 0
    gifts_received: int = 0


class TradeOffer(BaseModel):
    id: str
    tick: int
    from_agent: str
    to_agent: str
    give_item: str
    give_qty: int
    want_item: str
    want_qty: int


class Recipe(BaseModel):
    inputs: dict[str, int]
    output: str


class AgentState(BaseModel):
    """Everything the simulation knows about an agent's body and belongings."""

    id: str
    name: str
    location: str
    personality: str = ""
    goal: str = ""
    needs: Needs = Field(default_factory=Needs)
    inventory: dict[str, int] = Field(default_factory=dict)
    relationships: dict[str, Relationship] = Field(default_factory=dict)

    def relationship(self, other: str) -> Relationship:
        return self.relationships.setdefault(other, Relationship())

    def adjust_feeling(self, other: str, delta: int) -> None:
        rel = self.relationship(other)
        rel.score = max(-100, min(100, rel.score + delta))

    def count(self, item: str) -> int:
        return self.inventory.get(item, 0)

    def add_item(self, item: str, quantity: int = 1) -> None:
        self.inventory[item] = self.count(item) + quantity

    def remove_item(self, item: str, quantity: int = 1) -> None:
        remaining = self.count(item) - quantity
        if remaining < 0:
            raise ValueError(f"{self.id} does not have {quantity} {item}")
        if remaining == 0:
            self.inventory.pop(item, None)
        else:
            self.inventory[item] = remaining


class Rules(BaseModel):
    """Tunable numbers for the simulation rules."""

    satiety_decay: int = 2
    energy_decay: int = 1
    move_energy_cost: int = 3
    rest_energy_gain: int = 20
    nutrition: dict[str, int] = Field(default_factory=lambda: {"food": 30, "bread": 45, "meal": 55})
    recipes: dict[str, Recipe] = Field(
        default_factory=lambda: {
            "bread": Recipe(inputs={"food": 1, "water": 1}, output="bread"),
            "meal": Recipe(inputs={"food": 1, "wood": 1}, output="meal"),
        }
    )
    offer_ttl: int = 3  # ticks an unanswered trade offer stays open
    max_open_offers: int = 3
    max_trade_qty: int = 20


class World(BaseModel):
    tick: int = 0
    ticks_per_day: int = 24
    rules: Rules = Field(default_factory=Rules)
    locations: dict[str, Location]
    agents: dict[str, AgentState]
    offers: list[TradeOffer] = Field(default_factory=list)
    next_offer_number: int = 1
    climate_enabled: bool = False
    condition: str = "normal"  # today's weather, see climate.py

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        for key, location in self.locations.items():
            if key != location.name:
                raise ValueError(f"location key {key!r} does not match name {location.name!r}")
            for neighbor in location.neighbors:
                if neighbor not in self.locations:
                    raise ValueError(f"{key!r} links to unknown location {neighbor!r}")
                if key not in self.locations[neighbor].neighbors:
                    raise ValueError(f"path {key!r} -> {neighbor!r} is one-way")
        for key, agent in self.agents.items():
            if key != agent.id:
                raise ValueError(f"agent key {key!r} does not match id {agent.id!r}")
            if agent.location not in self.locations:
                raise ValueError(f"agent {key!r} is at unknown location {agent.location!r}")
        return self

    @property
    def day(self) -> int:
        return self.tick // self.ticks_per_day

    def find_offer(self, offer_id: str) -> TradeOffer | None:
        return next((o for o in self.offers if o.id == offer_id), None)

    def town_map(self) -> dict[str, list[str]]:
        """The public road map: location -> sorted neighbors."""
        return {name: sorted(loc.neighbors) for name, loc in self.locations.items()}


def shortest_path(town_map: dict[str, list[str]], start: str, goal: str) -> list[str]:
    """Breadth-first search over the road map.

    Returns the locations to visit after `start`, ending with `goal`.
    Returns [] if already at the goal or if it cannot be reached.
    """
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if current == goal:
            break
        for neighbor in sorted(town_map.get(current, [])):
            if neighbor not in previous:
                previous[neighbor] = current
                queue.append(neighbor)
    if goal not in previous or goal == start:
        return []
    path: list[str] = []
    node: str | None = goal
    while node is not None and node != start:
        path.append(node)
        node = previous[node]
    return list(reversed(path))
