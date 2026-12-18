"""State of the 2D village. Plain data: only the engine changes it (spec §2 rule 1)."""

import tomllib
from importlib import resources
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Tile = tuple[int, int]
ITEMS: tuple[str, ...] = ("food", "wood", "tools")
Occupation = Literal["farmer", "lumberjack", "toolmaker"]
WORKPLACE: dict[str, str] = {"farmer": "farm", "lumberjack": "forest", "toolmaker": "workshop"}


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
    type: Literal["idle", "moving", "working", "resting", "waiting"] = "idle"
    destination: str | None = None
    path: list[Tile] = []
    remaining_ticks: int = 0
    use_tool: bool = False


class Citizen(BaseModel):
    id: str
    name: str
    occupation: Occupation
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

    @model_validator(mode="after")
    def _check(self) -> "Village":
        for b in self.buildings.values():
            if b.door not in b.tiles():
                raise ValueError(f"{b.id}: door {b.door} is outside the building")
            if not self.walkable(b.door):
                raise ValueError(f"{b.id}: door {b.door} is blocked")
        for c in self.citizens.values():
            if c.home not in self.buildings:
                raise ValueError(f"{c.id}: unknown home {c.home}")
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

    def building_at(self, tile: Tile) -> Building | None:
        """The building whose door is on this tile (where work, rest and meetings happen)."""
        return next((b for b in self.buildings.values() if b.door == tile), None)


def load_village(path: str | Path | None = None) -> Village:
    """Build a village from a TOML file (the default roster and map when no path is given)."""
    if path is None:
        text = resources.files("civilization.village").joinpath("default_village.toml").read_text()
    else:
        text = Path(path).read_text()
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
        woodlot_stock=rules.woodlot_capacity,
    )
