"""Engine rules for village projects, public food, arrivals and forest ballots."""

from typing import TYPE_CHECKING

from civilization.village.actions import Contribute, Quarry, Repair, Vote
from civilization.village.model import Building, Citizen, Job, Traits, Village
from civilization.village.pathfinding import find_path
from civilization.village.world_events import EnvironmentEvent, hard_weather

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

CivicAction = Contribute | Quarry | Repair | Vote


def validate(v: Village, c: Citizen, a: CivicAction) -> str | None:
    if isinstance(a, Vote):
        if not v.community()["ballot"] or a.day != v.day or c.id in v.votes:
            return "no open ballot for you"
        return None
    here = v.building_at(c.tile)
    if isinstance(a, Contribute):
        if not here or here.kind != "market" or here.planned or c.count("food") < a.food:
            return "bring enough food to the market"
    elif isinstance(a, Quarry):
        if not here or here.kind != "quarry" or c.needs.energy < 10:
            return "gather at the quarry with at least 10 energy"
    else:
        if not here or here.kind != "workshop" or not v.workshop_damaged(here.id):
            return "repairs require a damaged workshop at your location"
        if not c.count("stone") and c.count("wood") < 2:
            return "repairs require one stone or two wood"
    return None


def apply(engine: "VillageEngine", c: Citizen, a: CivicAction, why: str) -> None:
    v = engine.village
    if isinstance(a, Vote):
        v.votes[c.id] = a.limit
        engine._log(
            "voted",
            c.id,
            f"{c.name} voted on the forest allowance.",
            summary=why,
            limit=a.limit,
        )
    elif isinstance(a, Contribute):
        prior = v.community()["sharing_custom"]
        if v.first_contact:
            settlement = v.first_contact.territory(c.x)
            if settlement:
                v.first_contact.settlements[settlement].pantry += a.food
        else:
            v.pantry += a.food
        c.inventory["food"] -= a.food
        v.contributions[c.id] = v.contributions.get(c.id, 0) + a.food
        engine._log(
            "contributed",
            c.id,
            f"{c.name} left {a.food} food in the public pantry.",
            food=-a.food,
            summary=why,
        )
        if not prior and v.community()["sharing_custom"]:
            engine._log(
                "sharing_custom",
                None,
                "At least three residents have shared six meals. "
                "The village now has a tradition of stocking the pantry.",
            )
    elif isinstance(a, Quarry):
        c.needs.energy -= 10
        c.inventory["stone"] = c.count("stone") + 1
        engine._log("quarried", c.id, f"{c.name} quarried one stone.", stone=1, summary=why)
    else:
        item, qty = ("stone", 1) if c.count("stone") else ("wood", 2)
        c.inventory[item] -= qty
        for e in v.environment:
            if e.type == "storm" and e.status == "active":
                if not hard_weather(engine.rules_version):
                    e.status = "ended"
                    e.end_tick = v.tick
                else:
                    site = v.building_at(c.tile)
                    assert site is not None
                    e.repaired_sites.append(site.id)
        engine._log(
            "workshop_repaired",
            c.id,
            f"{c.name} repaired the workshop with {qty} {item}.",
            summary=why,
            **{item: -qty},
        )


def close_ballot(engine: "VillageEngine") -> None:
    v = engine.village
    if not v.rules.council or v.day % 4:
        return
    ballots = sorted(v.votes.values())
    if len(ballots) > len(v.citizens) // 2:
        v.rules.forest_limit = ballots[(len(ballots) - 1) // 2]
    engine._log(
        "ballot_result",
        None,
        f"{len(ballots)} votes. Daily wood allowance is {v.rules.forest_limit}.",
        ballots=len(ballots),
        limit=v.rules.forest_limit or 0,
    )
    v.votes.clear()


def site(v: Village) -> tuple[int, int] | None:
    homes = [b.door for b in v.buildings.values() if b.kind == "home"]
    used = set().union(*(b.tiles() for b in v.buildings.values()))
    for y in range(v.height):
        for x in range(v.width):
            if (
                v.walkable((x, y))
                and (x, y) not in used
                and all(find_path(h, (x, y), v.walkable) is not None for h in homes)
            ):
                return x, y
    return None


def check_event(v: Village, e: EnvironmentEvent) -> None:
    kind = e.type
    if kind in ("technology", "discovery") and any(old.type == kind for old in v.environment):
        raise ValueError("this discovery is already scheduled or in use")
    if kind == "discovery" and ("quarry" in v.buildings or site(v) is None):
        raise ValueError("no free quarry site")
    if kind in ("new_citizen", "wealthy_trader", "risky_trader"):
        pending = sum(
            old.status == "scheduled"
            and old.type in ("new_citizen", "wealthy_trader", "risky_trader")
            for old in v.environment
        )
        if len(v.citizens) + pending >= 30:
            raise ValueError("this map supports at most 30 citizens")
        if not any(b.kind == "home" for b in v.buildings.values()):
            raise ValueError("no home for arrivals")
        if kind == "new_citizen" and not any(j.product == "food" for j in v.jobs.values()):
            raise ValueError("no food occupation available")
        if kind != "new_citizen" and "market" not in v.buildings:
            raise ValueError("no market for a merchant")
    if kind == "storm" and any(
        old.type == "storm"
        and old.status != "ended"
        and old.start_tick < e.end_tick
        and e.start_tick < old.end_tick
        for old in v.environment
    ):
        raise ValueError("a storm is already active or scheduled in that interval")
    if kind == "storm" and not any(b.kind == "workshop" for b in v.buildings.values()):
        raise ValueError("this village has no workshop")


def introduce(engine: "VillageEngine", e: EnvironmentEvent) -> None:
    v = engine.village
    if e.type == "technology":
        v.technologies.append("improved implements")
        v.rules.tool_bonus += 1
        return
    if e.type == "discovery":
        x, y = site(v)
        v.buildings["quarry"] = Building(
            id="quarry", kind="quarry", name="Quarry", x=x, y=y, door=(x, y), solid=False
        )
        return
    homes = [b for b in v.buildings.values() if b.kind == "home"]
    world = v.first_contact
    rich = e.type == "wealthy_trader"
    arrival_market = None
    if rich and hard_weather(engine.rules_version):
        arrival_market = next(
            b for b in v.buildings.values() if b.kind == "market" and not b.planned
        )
        if world:
            region = world.territory(arrival_market.x)
            homes = [b for b in homes if world.territory(b.x) == region]
    home = min(
        homes,
        key=lambda b: (
            (b.planned, sum(c.home == b.id for c in v.citizens.values()))
            if hard_weather(engine.rules_version)
            else sum(c.home == b.id for c in v.citizens.values())
        ),
    )
    arrival = arrival_market or home
    region = world.territory(home.door[0]) if world else None
    workplaces = {
        site.id
        for site in v.buildings.values()
        if not world or world.territory(site.door[0]) == region
    }
    risky = e.type == "risky_trader"
    if rich or risky:
        market = (
            arrival_market.id
            if arrival_market
            else next(
                b.id for b in v.buildings.values() if b.kind == "market" and b.id in workplaces
            )
        )
        role = "merchant" if market == "market" else f"{market}_merchant"
        v.jobs.setdefault(role, Job(workplace=market, service="merchant"))
    else:
        role = next(
            n for n, j in v.jobs.items() if j.product == "food" and j.workplace in workplaces
        )
    number = len(v.citizens) + 1
    while f"arrival-{number}" in v.citizens:
        number += 1
    name = ("Morgan" if rich else "Kit" if risky else "Robin") + f" {number}"
    c = Citizen(
        id=f"arrival-{number}",
        name=name,
        occupation=role,
        home=home.id,
        x=arrival.door[0],
        y=arrival.door[1],
        wealthy_merchant=arrival_market is not None,
        color="#edb62f" if arrival_market else f"#{(number * 345871) % 0xFFFFFF:06x}",
        personality="Speculative and unreliable" if risky else "Patient and enterprising",
        traits=Traits(
            generosity=0.45,
            sociability=0.7,
            ambition=0.8,
            risk_tolerance=0.95 if risky else 0.4,
            curiosity=0.65,
        ),
        current_goal="Find trading partners.",
        long_term_goal="Grow quickly, even at the risk of default."
        if risky
        else "Build a dependable livelihood.",
        inventory={"food": 20, "tools": 8, "wood": 15}
        if rich
        else {"food": 1, "wood": 1}
        if risky
        else {"food": 3, "tools": 1},
    )
    engine.policies[c.id] = engine.new_policy()
    v.citizens[c.id] = c
    if world and region:
        world.residents[c.id] = region
        if v.politics.dispute:
            v.politics.membership[c.id] = region
    message = (
        f"{name}, a wealthy merchant, arrived at {arrival_market.name} with goods."
        if arrival_market
        else f"{name} joined the village as a {role}."
    )
    engine._log("arrived_in_village", c.id, message, **c.inventory)
