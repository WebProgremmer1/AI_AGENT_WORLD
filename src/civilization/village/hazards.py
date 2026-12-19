"""Replayable lightning, local fires, and minor weather injuries."""

from random import Random
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from civilization.village.world_events import hard_weather

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine


class Strike(BaseModel):
    tick: int
    x: int
    y: int


class Fire(BaseModel):
    x: int
    y: int
    until: int


class WeatherHazards(BaseModel):
    strike: Strike | None = None
    fires: list[Fire] = Field(default_factory=list)


def advance(engine: "VillageEngine") -> None:
    village = engine.village
    if not hard_weather(engine.rules_version):
        return
    for event in village.environment:
        if event.type not in {"storm", "hurricane"} or event.status != "active":
            continue
        elapsed = village.tick - event.start_tick
        interval = max(6, village.rules.ticks_per_day // 3)
        if elapsed >= 2 and (elapsed - 2) % interval == 0:
            rng = Random(f"{event.id}:{event.start_tick}:{village.tick}:{village.width}")
            # A built site or an open tile may be struck. Fire is a separate chance.
            targets = [
                b.door
                for b in village.buildings.values()
                if not b.planned and b.kind not in {"trail", "quarry"}
            ]
            tile = (
                rng.choice(targets)
                if targets and rng.random() < 0.7
                else (rng.randrange(village.width), rng.randrange(village.height))
            )
            strike(engine, tile, ignite=rng.random() < 0.3)
            break
    hazards = village.hazards
    if not hazards:
        return
    for fire in hazards.fires[:]:
        if fire.until <= village.tick:
            hazards.fires.remove(fire)
            engine._log("fire_out", None, "The lightning fire burned out.", x=fire.x, y=fire.y)
        else:
            injure_near(engine, (fire.x, fire.y), 1, "the fire")


def strike(engine: "VillageEngine", tile: tuple[int, int], ignite: bool) -> None:
    village = engine.village
    x, y = tile
    if not village.hazards:
        village.hazards = WeatherHazards()
    hazards = village.hazards
    hazards.strike = Strike(tick=village.tick, x=x, y=y)
    engine._log("lightning_struck", None, "Lightning struck the village.", x=x, y=y)
    injure_near(engine, tile, 1, "lightning")
    water = any(o.kind == "water" and tile in o.tiles() for o in village.obstacles)
    if ignite and not water and not any((f.x, f.y) == tile for f in hazards.fires):
        hazards.fires.append(
            Fire(x=x, y=y, until=village.tick + max(4, village.rules.ticks_per_day // 3)),
        )
        engine._log("fire_started", None, "Lightning started a fire.", x=x, y=y)


def injure_near(engine: "VillageEngine", tile: tuple[int, int], radius: int, cause: str) -> None:
    village = engine.village
    for citizen in village.citizens.values():
        if (
            abs(citizen.x - tile[0]) + abs(citizen.y - tile[1]) > radius
            or citizen.weather_injury_until > village.tick
        ):
            continue
        home = village.buildings[citizen.home]
        if not home.planned and citizen.tile == home.door and citizen.activity.type == "resting":
            continue
        citizen.needs.energy = max(0, citizen.needs.energy - 22)
        citizen.weather_injury_until = village.tick + max(6, village.rules.ticks_per_day // 2)
        engine._log("weather_injury", citizen.id, f"{citizen.name} was injured by {cause}.")
