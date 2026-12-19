"""Founding, construction, and crop cycles for a new settlement."""

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from civilization.village.world_events import food_multiplier

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine
    from civilization.village.model import Building, Citizen, Village

COSTS = {"home": 2, "farm": 2, "market": 3, "workshop": 4}
ExpansionKind = Literal["farm", "home", "market", "workshop"]


class Crop(BaseModel):
    planted: int
    ready: int


class Construction(BaseModel):
    builder: str
    ready: int


class Frontier(BaseModel):
    crops: dict[str, Crop] = Field(default_factory=dict)
    next_site: int = 1
    unstaffed: list[str] = Field(default_factory=list)
    construction: dict[str, Construction] = Field(default_factory=dict)


def open_land(village: "Village") -> None:
    from civilization.village.model import Obstacle

    first_new_row = village.height
    village.height += 7
    if village.first_contact:
        ridge, _ = village.first_contact.passage
        village.obstacles.append(Obstacle(kind="rock", x=ridge, y=first_new_row, w=1, h=7))


def found(village: "Village") -> "Village":
    open_land(village)
    if village.first_contact:
        for stock in village.first_contact.settlements.values():
            stock.pantry = 0
    village.pantry = 0
    village.frontier = Frontier()
    for building in village.buildings.values():
        if building.kind in COSTS:
            building.planned = True
            building.solid = False
    for citizen in village.citizens.values():
        citizen.inventory["food"] = max(7, citizen.count("food"))
        citizen.inventory["wood"] = 0
    return village


def projects(village: "Village", cid: str) -> dict[str, int]:
    if not village.frontier:
        return {}
    world = village.first_contact
    return {
        b.id: COSTS[b.kind]
        for b in village.buildings.values()
        if b.planned
        and b.id not in village.frontier.construction
        and (not world or world.territory(b.door[0]) == world.residents[cid])
    }


def check_build(village: "Village", citizen: "Citizen", site: str) -> str | None:
    cost = projects(village, citizen.id).get(site)
    if cost is None:
        return "choose an unfinished project in your settlement"
    if citizen.tile != village.buildings[site].door:
        return "travel to the surveyed site first"
    if citizen.count("wood") < cost:
        return f"construction needs {cost} wood"
    if citizen.weather_injury_until > village.tick:
        return "recovering from a weather injury"
    if citizen.needs.energy < village.rules.min_work_energy:
        return "too tired to build"
    return None


def build(engine: "VillageEngine", citizen: "Citizen", site: str) -> None:
    village = engine.village
    building = village.buildings[site]
    cost = COSTS[building.kind]
    citizen.inventory["wood"] -= cost
    citizen.needs.energy = max(0, citizen.needs.energy - village.rules.work_energy_cost)
    assert village.frontier is not None
    citizen.activity.type = "waiting"
    citizen.activity.remaining_ticks = village.rules.work_ticks + 2
    village.frontier.construction[site] = Construction(
        builder=citizen.id,
        ready=village.tick + village.rules.work_ticks + 2,
    )
    engine._log(
        "building_started",
        citizen.id,
        f"{citizen.name} began building {building.name}.",
        wood=-cost,
        site=site,
    )


def queue_expansion(engine: "VillageEngine", kind: ExpansionKind, settlement: str) -> "Building":
    from civilization.village.model import Building

    village = engine.village
    world = village.first_contact
    if world and settlement not in world.settlements:
        raise ValueError("Choose a settlement.")
    if not village.frontier:
        open_land(village)
        village.frontier = Frontier()
        engine._walls = village.walls()
    region = world.settlements[settlement] if world else None
    left, right = (region.origin_x, region.end_x) if region else (0, village.width)
    width, height = (3, 2) if kind == "farm" else (2, 2)
    occupied = set().union(*(b.tiles() for b in village.buildings.values()))
    occupied.update(c.tile for c in village.citizens.values())
    walls = village.walls()
    for y in range(village.height - height, -1, -1):
        for x in range(left, right - width + 1):
            tiles = {(a, b) for a in range(x, x + width) for b in range(y, y + height)}
            if tiles & (occupied | walls):
                continue
            ident = f"expansion-{village.frontier.next_site}"
            site = Building(
                id=ident,
                name=f"New {kind}",
                kind=kind,
                x=x,
                y=y,
                w=width,
                h=height,
                door=(x, y),
                solid=False,
                planned=True,
            )
            village.buildings[ident] = site
            village.frontier.next_site += 1
            engine._log("site_surveyed", None, f"A new {kind} site was surveyed.")
            return site
    raise ValueError("There is no free site of that size.")


def field_ready(village: "Village", site: str) -> str | None:
    if not village.frontier or village.buildings[site].kind != "farm":
        return None
    if food_multiplier(village.environment) == 0:
        return "the weather prevents growing crops"
    crop = village.frontier.crops.get(site)
    return "the crop is still growing" if crop and village.tick < crop.ready else None


def plant_or_harvest(engine: "VillageEngine", citizen: "Citizen", site: str) -> bool:
    """Return true when this work cycle plants instead of yielding food."""
    village = engine.village
    frontier = village.frontier
    if not frontier or village.buildings[site].kind != "farm":
        return False
    if frontier.crops.pop(site, None):
        return False
    frontier.crops[site] = Crop(
        planted=village.tick,
        ready=village.tick + max(4, village.rules.ticks_per_day // 3),
    )
    citizen.needs.energy = max(0, citizen.needs.energy - village.rules.work_energy_cost)
    engine._log(
        "crop_planted", citizen.id, f"{citizen.name} planted {village.buildings[site].name}."
    )
    return True


def clear_failed_crops(engine: "VillageEngine") -> None:
    village = engine.village
    if village.frontier and village.frontier.crops and food_multiplier(village.environment) == 0:
        village.frontier.crops.clear()
        engine._log("crops_failed", None, "The weather destroyed the growing crops.")


def develop(engine: "VillageEngine") -> None:
    village = engine.village
    frontier = village.frontier
    if not frontier:
        return
    for site, project in list(frontier.construction.items()):
        if project.ready > village.tick:
            continue
        building = village.buildings[site]
        building.planned = False
        del frontier.construction[site]
        if site.startswith("expansion-") and building.kind == "farm":
            frontier.unstaffed.append(site)
        engine._log("building_completed", project.builder, f"{building.name} is ready.", site=site)
    world = village.first_contact
    for site in frontier.unstaffed[:]:
        region = world.territory(village.buildings[site].x) if world else None
        farmers = [
            c
            for c in village.citizens.values()
            if c.activity.type == "idle"
            and village.job_of(c.id).product == "food"
            and not c.occupation.startswith("expansion-")
            and (not world or world.residents[c.id] == region)
        ]
        if farmers:
            farmer = min(farmers, key=lambda c: c.id)
            village.jobs[site] = village.job_of(farmer.id).model_copy(update={"workplace": site})
            farmer.occupation = site
            frontier.unstaffed.remove(site)
            engine._log("farm_staffed", farmer.id, f"{farmer.name} will farm the new plot.")
    if (
        village.tick % village.rules.ticks_per_day
        or village.day < 3
        or village.day % 3
        or frontier.next_site > 6
    ):
        return
    for name in world.settlements if world else ("Riverside",):
        if any(
            b.planned
            for b in village.buildings.values()
            if not world or world.territory(b.x) == name
        ):
            continue
        if (
            sum(
                c.count("wood")
                for c in village.citizens.values()
                if not world or world.residents[c.id] == name
            )
            < 10
        ):
            continue
        try:
            queue_expansion(engine, "farm", name)
        except ValueError:
            continue


def forest_for(village: "Village", cid: str) -> str | None:
    """The forest where a villager may gather wood by hand: for building on a frontier, and
    for firewood and repairs in a survival village."""
    if not village.frontier and village.rules.survival is None:
        return None
    world = village.first_contact
    return next(
        (
            b.id
            for b in village.buildings.values()
            if b.kind == "forest"
            and (not world or world.territory(b.door[0]) == world.residents[cid])
        ),
        None,
    )


def check_gather(village: "Village", citizen: "Citizen") -> str | None:
    forest = forest_for(village, citizen.id)
    if not forest or citizen.tile != village.buildings[forest].door:
        return "go to your settlement's forest to gather building wood"
    if citizen.weather_injury_until > village.tick:
        return "recovering from a weather injury"
    if citizen.needs.energy < village.rules.min_work_energy or not village.forest_stock(forest):
        return "too tired to gather or the forest is empty"
    if village.rules.forest_limit and citizen.harvested_today >= village.rules.forest_limit:
        return "daily forest allowance reached"
    return None


def gather(engine: "VillageEngine", citizen: "Citizen") -> None:
    village = engine.village
    forest = forest_for(village, citizen.id)
    assert forest is not None
    amount = min(2, village.forest_stock(forest))
    if village.rules.forest_limit:
        amount = min(amount, village.rules.forest_limit - citizen.harvested_today)
    citizen.harvested_today += amount
    village.harvest_wood(forest, amount)
    citizen.inventory["wood"] += amount
    citizen.needs.energy = max(0, citizen.needs.energy - village.rules.work_energy_cost)
    citizen.activity.type = "waiting"
    citizen.activity.remaining_ticks = village.rules.work_ticks
    engine._log(
        "wood_gathered",
        citizen.id,
        f"{citizen.name} gathered {amount} wood"
        + (" for construction." if village.frontier else "."),
        wood=amount,
    )
