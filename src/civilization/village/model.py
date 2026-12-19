"""State of the 2D village. Plain data: only the engine changes it (spec §2 rule 1)."""

import tomllib
from importlib import resources
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from civilization.village.world_events import EnvironmentEvent

Tile = tuple[int, int]
ITEMS: tuple[str, ...] = ("food", "wood", "tools")


class Rules(BaseModel):
    """Tunable numbers. Defaults are the spec's §4 starting values."""

    ticks_per_day: int = 40
    work_ticks: int = 3
    farm_yield: int = 3
    wood_yield: int = 3
    tool_bonus: int = 2
    tool_uses: int = 3
    tool_wood_cost: int = 2
    work_energy_cost: int = 10
    min_work_energy: int = 10
    rest_energy_per_tick: int = 8
    daily_food: int = 1
    hunger_step: int = 25
    hungry_at: int = 50
    woodlot_capacity: int = 30
    woodlot_regrowth: int = 3
    max_duration: int = 40
    # communication and barter (M2)
    max_message_length: int = 280
    max_messages_per_day: int = 10
    max_open_offers: int = 3
    max_trade_qty: int = 20
    trade_distance: int = 1  # same or neighbouring tile
    max_decision_age: int = 10  # ticks before a slow decision is discarded as stale
    # relationships (M3): applied once per resolved event, clamped to -100..100
    gift_affinity: int = 10  # the recipient's affinity toward the giver
    trade_trust: int = 3  # both sides of a completed trade
    own_product_respect: int = 2  # toward a partner who traded goods of their own making


class Job(BaseModel):
    """What one kind of work does. Jobs live in the village file (spec M4)."""

    workplace: str  # building id
    product: str  # one of ITEMS
    amount: int = Field(ge=1)  # base output per work action
    inputs: dict[str, int] = {}  # consumed per work action
    tool_helps: bool = False
    hunger_halves: bool = True
    draws_from_forest: bool = False  # output capped by and taken from woodlot_stock


def default_jobs(rules: Rules) -> dict[str, Job]:
    """The original three jobs, used when a village file defines none."""
    return {
        "farmer": Job(workplace="farm", product="food", amount=rules.farm_yield, tool_helps=True),
        "lumberjack": Job(
            workplace="forest",
            product="wood",
            amount=rules.wood_yield,
            tool_helps=True,
            draws_from_forest=True,
        ),
        "toolmaker": Job(
            workplace="workshop",
            product="tools",
            amount=1,
            inputs={"wood": rules.tool_wood_cost},
            hunger_halves=False,
        ),
    }


class Items(BaseModel):
    """A bundle of goods. Quantities are non-negative integers."""

    food: int = Field(0, ge=0)
    wood: int = Field(0, ge=0)
    tools: int = Field(0, ge=0)

    def total(self) -> int:
        return self.food + self.wood + self.tools

    def nonzero(self) -> dict[str, int]:
        return {k: v for k, v in self.model_dump().items() if v}

    def describe(self) -> str:
        parts = [
            f"{n} {'tool' if item == 'tools' and n == 1 else item}"
            for item, n in self.nonzero().items()
        ]
        return ", ".join(parts) if parts else "nothing"


class Message(BaseModel):
    id: int
    sender: str
    recipient: str
    text: str
    sent_tick: int
    deliver_tick: int


OfferStatus = Literal["pending", "accepted", "rejected", "countered", "cancelled", "expired"]


class TradeOffer(BaseModel):
    """A structured barter offer: the proposer gives `gives` and asks for `requests`."""

    id: str
    proposer: str
    recipient: str
    gives: Items
    requests: Items
    status: OfferStatus = "pending"
    created_tick: int
    visible_from: int  # the recipient sees it from the next tick, like a message
    expires_at: int
    parent_id: str | None = None  # the offer this one counters
    resolved_tick: int | None = None


class Rect(BaseModel):
    x: int
    y: int
    w: int = 1
    h: int = 1

    def tiles(self) -> set[Tile]:
        return {
            (x, y) for x in range(self.x, self.x + self.w) for y in range(self.y, self.y + self.h)
        }


class Building(Rect):
    id: str
    name: str
    kind: Literal["farm", "forest", "workshop", "market", "home"]
    door: Tile
    solid: bool = True  # the footprint blocks walking, except the door tile


class Obstacle(Rect):
    kind: Literal["water", "rock"]


class Traits(BaseModel):
    """Starting tendencies on a 0-1 scale. They inform decisions; they never force them."""

    generosity: float = Field(ge=0, le=1)
    sociability: float = Field(ge=0, le=1)
    ambition: float = Field(ge=0, le=1)
    risk_tolerance: float = Field(ge=0, le=1)
    curiosity: float = Field(ge=0, le=1)


class Needs(BaseModel):
    hunger: int = Field(0, ge=0, le=100)  # 0 = full, 100 = starving
    energy: int = Field(100, ge=0, le=100)


class Activity(BaseModel):
    type: Literal["idle", "thinking", "moving", "working", "resting", "waiting"] = "idle"
    destination: str | None = None
    path: list[Tile] = []
    remaining_ticks: int = 0
    use_tool: bool = False


class Citizen(BaseModel):
    id: str
    name: str
    occupation: str
    home: str
    color: str
    personality: str
    traits: Traits
    long_term_goal: str
    current_goal: str
    x: int = 0
    y: int = 0
    inventory: dict[str, int] = {}
    needs: Needs = Needs()
    equipped_tool_uses: int = 0
    activity: Activity = Activity()
    last_summary: str = ""
    messages_sent_today: int = 0
    seen_message_id: int = 0  # messages up to this id were shown to the policy

    @model_validator(mode="after")
    def _fill_inventory(self) -> "Citizen":
        unknown = set(self.inventory) - set(ITEMS)
        if unknown:
            raise ValueError(f"unknown items {sorted(unknown)}")
        if any(n < 0 for n in self.inventory.values()):
            raise ValueError("inventory cannot be negative")
        self.inventory = {item: self.inventory.get(item, 0) for item in ITEMS}
        return self

    @property
    def tile(self) -> Tile:
        return (self.x, self.y)

    def count(self, item: str) -> int:
        return self.inventory.get(item, 0)


class Village(BaseModel):
    width: int
    height: int
    tick: int = 0
    rules: Rules = Rules()
    buildings: dict[str, Building]
    obstacles: list[Obstacle] = []
    citizens: dict[str, Citizen]
    woodlot_stock: int = 30
    messages: list[Message] = []
    offers: dict[str, TradeOffer] = {}
    next_message_id: int = 1
    next_offer_id: int = 1
    environment: list[EnvironmentEvent] = []  # scheduled, active and ended events
    next_env_id: int = 1
    jobs: dict[str, Job] = {}  # empty means the default jobs (also for saves from before jobs)

    @model_validator(mode="after")
    def _check(self) -> "Village":
        if not self.jobs:
            self.jobs = default_jobs(self.rules)
        for name, job in self.jobs.items():
            if job.workplace not in self.buildings:
                raise ValueError(f"job {name}: unknown workplace {job.workplace!r}")
            if job.product not in ITEMS:
                raise ValueError(f"job {name}: unknown product {job.product!r}")
            for item, n in job.inputs.items():
                if item not in ITEMS:
                    raise ValueError(f"job {name}: unknown input item {item!r}")
                if n < 1:
                    raise ValueError(f"job {name}: input {item} must be positive, got {n}")
        for b in self.buildings.values():
            if b.door not in b.tiles():
                raise ValueError(f"{b.id}: door {b.door} is outside the building")
            if not self.walkable(b.door):
                raise ValueError(f"{b.id}: door {b.door} is blocked")
        for c in self.citizens.values():
            if c.home not in self.buildings:
                raise ValueError(f"{c.id}: unknown home {c.home}")
            if c.occupation not in self.jobs:
                raise ValueError(
                    f"{c.id}: unknown job {c.occupation!r} (jobs: {sorted(self.jobs)})"
                )
            if not self.walkable(c.tile):
                raise ValueError(f"{c.id}: standing on a blocked tile {c.tile}")
        return self

    @property
    def day(self) -> int:
        return self.tick // self.rules.ticks_per_day

    def walls(self) -> set[Tile]:
        blocked: set[Tile] = set()
        for o in self.obstacles:
            blocked |= o.tiles()
        for b in self.buildings.values():
            if b.solid:
                blocked |= b.tiles() - {b.door}
        return blocked

    def walkable(self, tile: Tile) -> bool:
        x, y = tile
        return 0 <= x < self.width and 0 <= y < self.height and tile not in self.walls()

    def distance(self, a: str, b: str) -> int:
        ca, cb = self.citizens[a], self.citizens[b]
        return abs(ca.x - cb.x) + abs(ca.y - cb.y)

    def job_of(self, cid: str) -> Job:
        return self.jobs[self.citizens[cid].occupation]

    def building_at(self, tile: Tile) -> Building | None:
        """The building whose door is on this tile (where work, rest and meetings happen)."""
        return next((b for b in self.buildings.values() if b.door == tile), None)


BUNDLED_VILLAGES: tuple[str, ...] = tuple(
    sorted(
        Path(str(f.name)).stem
        for f in resources.files("civilization.village").iterdir()
        if f.name.endswith(".toml")
    )
)


def load_village(source: str | Path | None = None) -> Village:
    """Build a village from a TOML file.

    None or "default" loads the bundled default village; a bare name matching a bundled
    village loads that one; anything else is read as a file path.
    """
    if source is None or source == "default":
        source = "default_village"
    if isinstance(source, str) and source in BUNDLED_VILLAGES:
        text = resources.files("civilization.village").joinpath(f"{source}.toml").read_text()
    else:
        path = Path(source)
        if not path.is_file():
            raise FileNotFoundError(
                f"no village named or at {str(source)!r} (bundled: {', '.join(BUNDLED_VILLAGES)})"
            )
        text = path.read_text()
    data = tomllib.loads(text)
    buildings = {b["id"]: Building(**b) for b in data.get("buildings", [])}
    citizens = {}
    for c in data.get("citizens", []):
        door = buildings[c["home"]].door
        citizens[c["id"]] = Citizen(**c, x=door[0], y=door[1])
    rules = Rules(**data.get("rules", {}))
    return Village(
        width=data["width"],
        height=data["height"],
        rules=rules,
        buildings=buildings,
        obstacles=[Obstacle(**o) for o in data.get("obstacles", [])],
        citizens=citizens,
        jobs={name: Job(**j) for name, j in data.get("jobs", {}).items()},
        woodlot_stock=rules.woodlot_capacity,
    )
