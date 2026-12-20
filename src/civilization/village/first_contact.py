"""The first-contact scenario and the information its residents can discover."""

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from civilization.village.conflict import ClanPolitics, Dispute

if TYPE_CHECKING:
    from civilization.village.actions import ContactResponse
    from civilization.village.engine import VillageEngine
    from civilization.village.events import Event
    from civilization.village.model import Building, Village

WEST, EAST = "Riverside", "Hill"
VISIBILITY = 4
PASS = "mountain_pass"


class Settlement(BaseModel):
    origin_x: int
    end_x: int
    pantry: int = Field(ge=0)
    wood: int = Field(ge=0)
    capacity: int = Field(ge=1)


class FirstContact(BaseModel):
    open_tick: int = Field(ge=1)
    passage: tuple[int, int]
    settlements: dict[str, Settlement]
    residents: dict[str, str]
    opened: bool = False
    first_meeting: int | None = None
    acquainted: dict[str, list[str]] = Field(default_factory=dict)
    landmarks: dict[str, list[str]] = Field(default_factory=dict)
    responses: dict[str, dict[str, int]] = Field(default_factory=dict)
    warnings: dict[str, list[str]] = Field(default_factory=dict)
    warnings_sent: dict[str, list[str]] = Field(default_factory=dict)
    chronicle: list[tuple[int, str]] = Field(default_factory=list)

    def local(self, cid: str) -> Settlement:
        return self.settlements[self.residents[cid]]

    def territory(self, x: int) -> str | None:
        return next(
            (name for name, s in self.settlements.items() if s.origin_x <= x < s.end_x), None
        )

    def knows_person(self, observer: str, other: str) -> bool:
        return self.residents.get(observer) == self.residents.get(
            other
        ) or other in self.acquainted.get(observer, [])

    def knows_place(self, cid: str, place: "Building") -> bool:
        if place.id == PASS:
            return self.opened
        return self.residents[cid] == self.territory(
            place.door[0]
        ) or place.id in self.landmarks.get(cid, [])


# Names for the second village's residents: the original five, or a longer list for
# bigger villages, chosen so they never repeat a bundled resident's name.
HILL_NAMES = ["Maya", "Noah", "Ava", "Leo", "Iris"]
LARGE_HILL_NAMES = [
    "Noah", "Ava", "Mila", "Owen", "Ruth", "Elias", "Lena", "Tomas", "Hana", "Jonah",
    "Clara", "Milo", "Freya", "Isaac", "Lucia", "Viktor", "Esme", "Rafael", "Greta", "Anton",
]  # fmt: skip


def build(
    open_tick: int,
    west_food: int,
    east_food: int,
    west_wood: int,
    east_wood: int,
    base_village: str = "default",
) -> "Village":
    """Two copies of `base_village` either side of a closed mountain pass."""
    from civilization.village.model import Building, Obstacle, Village, load_village

    base = load_village(base_village)
    other = load_village(base_village)
    offset = base.width + 5
    middle = base.width + 2
    # The pass row: the open row nearest the middle where both trail tiles are walkable.
    y = min(
        (row for row in range(base.height)
         if base.walkable((base.width - 1, row)) and other.walkable((0, row))),
        key=lambda row: (abs(row - base.height // 2), row),
    )  # fmt: skip
    west = base.model_dump()
    for b in other.buildings.values():
        new = b.model_dump() | {
            "id": f"hill_{b.id}",
            "name": f"Hill {b.name}",
            "x": b.x + offset,
            "door": (b.door[0] + offset, b.door[1]),
        }
        west["buildings"][new["id"]] = new
    for job, specification in other.jobs.items():
        west["jobs"][f"hill_{job}"] = specification.model_dump() | {
            "workplace": f"hill_{specification.workplace}",
        }
    names = HILL_NAMES if len(other.citizens) <= len(HILL_NAMES) else LARGE_HILL_NAMES
    if len(other.citizens) > len(names):
        raise ValueError(f"first contact supports at most {len(names)} residents per village")
    for index, c in enumerate(other.citizens.values()):
        new = c.model_dump() | {
            "id": f"hill_{c.id}",
            "name": names[index],
            "x": c.x + offset,
            "occupation": f"hill_{c.occupation}",
            "home": f"hill_{c.home}",
            "color": "#986eb2",
            "group": f"hill_{c.group}" if c.group else None,
        }
        west["citizens"][new["id"]] = new
    # The second village keeps its own copies of the groups (rules version 4), led and
    # stocked from its own buildings.
    renamed = {c.id: names[index] for index, c in enumerate(other.citizens.values())}
    for g in other.groups.values():
        name = g.name.replace(other.citizens[g.leader].name, renamed[g.leader])
        new = g.model_dump() | {
            "id": f"hill_{g.id}",
            "name": name,
            "founder": f"hill_{g.founder}",
            "leader": f"hill_{g.leader}",
            "members": [f"hill_{m}" for m in g.members],
            "store_door": f"hill_{g.store_door}",
        }
        west["groups"][new["id"]] = new
    for b in west["buildings"].values():
        if b["kind"] == "home" and b["id"].startswith("hill_"):
            tenants = [c["name"] for c in west["citizens"].values() if c["home"] == b["id"]]
            if tenants:
                b["name"] = " & ".join(tenants) + "'s home"
    west["width"] = offset + base.width
    west["obstacles"] += [o.model_dump() | {"x": o.x + offset} for o in other.obstacles]
    west["obstacles"] += [
        Obstacle(kind="rock", x=middle, y=0, w=1, h=y).model_dump(),
        Obstacle(kind="rock", x=middle, y=y + 1, w=1, h=base.height - y - 1).model_dump(),
    ]
    for ident, name, x in (
        (PASS, "Mountain pass", middle),
        ("west_trail", "Riverside trail", base.width - 1),
        ("east_trail", "Hill trail", offset),
    ):
        west["buildings"][ident] = Building(
            id=ident,
            name=name,
            kind="trail",
            x=x,
            y=y,
            w=1,
            h=1,
            door=(x, y),
            solid=False,
        ).model_dump()
    west["first_contact"] = FirstContact(
        open_tick=open_tick,
        passage=(middle, y),
        residents={cid: EAST if cid.startswith("hill_") else WEST for cid in west["citizens"]},
        settlements={
            WEST: Settlement(
                origin_x=0,
                end_x=base.width,
                pantry=west_food,
                wood=west_wood,
                capacity=max(1, west_wood),
            ),
            EAST: Settlement(
                origin_x=offset,
                end_x=west["width"],
                pantry=east_food,
                wood=east_wood,
                capacity=max(1, east_wood),
            ),
        },
    )
    return Village.model_validate(west)


def advance(engine: "VillageEngine") -> None:
    village = engine.village
    world = village.first_contact
    if not world:
        return
    if village.tick >= world.open_tick and not world.opened:
        world.opened = True
        engine._walls.remove(world.passage)
        engine._log("pass_opened", None, "The mountain pass is now open.")
    if not world.opened:
        return
    for cid, citizen in village.citizens.items():
        for b in village.buildings.values():
            distance = abs(citizen.x - b.door[0]) + abs(citizen.y - b.door[1])
            if (
                distance <= VISIBILITY
                and not world.knows_place(cid, b)
                and (route := engine._path(citizen, b.door)) is not None
                and len(route) <= VISIBILITY
            ):
                world.landmarks.setdefault(cid, []).append(b.id)
                engine._log("landmark_discovered", cid, f"{citizen.name} discovered {b.name}.")
    residents = list(village.citizens)
    for index, a in enumerate(residents):
        for b in residents[index + 1 :]:
            if world.knows_person(a, b) or village.distance(a, b) > 3:
                continue
            path = engine._path(village.citizens[a], village.citizens[b].tile)
            if path is None or len(path) > 3:
                continue
            world.acquainted.setdefault(a, []).append(b)
            world.acquainted.setdefault(b, []).append(a)
            first = world.first_meeting is None
            if first:
                world.first_meeting = village.tick
                forest = next(
                    site.id for site in village.buildings.values() if site.kind == "forest"
                )
                village.politics = ClanPolitics(
                    membership=world.residents.copy(),
                    leaders={
                        name: next(cid for cid in residents if world.residents[cid] == name)
                        for name in world.settlements
                    },
                    dispute=Dispute(location=forest, tension=10),
                )
            site = village.building_at(village.citizens[a].tile)
            where = site.name if site else "on the road"
            message = f"{engine._name(a)} encountered {engine._name(b)} at {where}."
            if not site:
                message = f"{engine._name(a)} encountered {engine._name(b)} {where}."
            prefix = "First contact: " if first else ""
            engine._log("first_contact" if first else "contact_met", a, prefix + message, target=b)


def overview(engine: "VillageEngine") -> dict | None:
    village = engine.village
    world = village.first_contact
    if not world:
        return None
    dispute = village.politics.dispute
    return {
        "open_tick": world.open_tick,
        "opened": world.opened,
        "passage": world.passage,
        "first_meeting": world.first_meeting,
        "chronicle": world.chronicle[:],
        "tension": dispute.tension if dispute else None,
        "at_war": bool(dispute and dispute.war),
        "settlements": {
            name: stock.model_dump()
            | {
                "citizens": [
                    c.id for c in village.citizens.values() if world.residents.get(c.id) == name
                ],
                "food": sum(
                    c.count("food")
                    for c in village.citizens.values()
                    if world.residents.get(c.id) == name
                ),
            }
            for name, stock in world.settlements.items()
        },
    }


def remember_event(engine: "VillageEngine", event: "Event") -> None:
    world = engine.village.first_contact
    if not world:
        return
    cross_village = bool(
        event.actor
        and event.target
        and world.residents.get(event.actor) != world.residents.get(event.target)
    )
    if event.type in {
        "pass_opened",
        "first_contact",
        "landmark_discovered",
        "contact_warning",
        "contact_threatened",
        "contact_greeted",
        "clan_war",
        "clan_contest",
        "clan_ceasefire",
        "clan_peace",
        "clan_investigation",
    } or (cross_village and event.type in {"trade_accepted", "contract_broken"}):
        world.chronicle.append((event.tick, event.message))
        del world.chronicle[:-80]
    dispute = engine.village.politics.dispute
    if not dispute or not event.actor or not event.target:
        return
    if event.type == "contact_warning":
        dispute.tension = min(100, dispute.tension + 1)
        return
    if not cross_village:
        return
    if event.type == "contact_greeted":
        dispute.tension = max(0, dispute.tension - 2)
    elif event.type == "contact_threatened":
        dispute.tension = min(100, dispute.tension + 12)


def knowledge(engine: "VillageEngine", cid: str) -> dict | None:
    village = engine.village
    world = village.first_contact
    if not world:
        return None
    home = world.residents[cid]
    discovered = world.landmarks.get(cid, [])
    partner = "east_trail" if home == WEST else "west_trail"
    destination = partner if partner in discovered else PASS
    nearby = [
        person
        for person in world.acquainted.get(cid, [])
        if validate_response_target(engine, cid, person)
    ]
    return {
        "settlement": home,
        "nearby_visitors": nearby,
        "warnings": world.warnings.get(cid, [])[:],
        "unshared_warnings": [
            p for p in world.acquainted.get(cid, []) if p not in world.warnings_sent.get(cid, [])
        ],
        "pass_open": world.opened,
        "known_visitors": world.acquainted.get(cid, [])[:],
        "landmarks": discovered[:],
        "explore_destination": destination if world.opened else None,
    }


def validate_response_target(engine: "VillageEngine", cid: str, visitor: str) -> bool:
    village = engine.village
    world = village.first_contact
    assert world is not None
    day = village.rules.ticks_per_day
    last = world.responses.get(cid, {}).get(visitor, -day)
    if village.tick - last < day or village.distance(cid, visitor) > 3:
        return False
    path = engine._path(village.citizens[cid], village.citizens[visitor].tile)
    return path is not None and len(path) <= 3


def audience(engine: "VillageEngine", cid: str) -> list[str]:
    village = engine.village
    world = village.first_contact
    assert world is not None
    return [
        peer
        for peer in village.citizens
        if peer != cid
        and world.residents.get(peer) == world.residents[cid]
        and village.distance(cid, peer) <= 3
        and (route := engine._path(village.citizens[cid], village.citizens[peer].tile)) is not None
        and len(route) <= 3
    ]


def validate_response(engine: "VillageEngine", cid: str, action: "ContactResponse") -> str | None:
    world = engine.village.first_contact
    if world is None or action.visitor not in world.acquainted.get(cid, []):
        return "you must have encountered this visitor"
    if action.choice == "warn":
        if action.visitor in world.warnings_sent.get(cid, []) or not audience(engine, cid):
            return "you have already shared this warning or have nobody nearby to tell"
    elif not validate_response_target(engine, cid, action.visitor):
        return "the visitor is no longer nearby or you have already reacted today"
    return None


def respond(engine: "VillageEngine", cid: str, action: "ContactResponse") -> None:
    from civilization.village.actions import MoveTo

    village = engine.village
    world = village.first_contact
    assert world is not None
    visitor = action.visitor
    name, other = engine._name(cid), engine._name(visitor)
    if action.choice == "warn":
        world.warnings_sent.setdefault(cid, []).append(visitor)
        for peer in audience(engine, cid):
            accounts = world.warnings.setdefault(peer, [])
            text = f"{name} warned {engine._name(peer)} about {other}: “I saw them nearby.”"
            if visitor not in accounts:
                accounts.append(visitor)
            engine._log("contact_warning", cid, text, target=peer)
        return
    world.responses.setdefault(cid, {})[visitor] = village.tick
    kind, text = {
        "greet": ("greeted", f"{name} greeted {other} as a visitor."),
        "observe": ("observed", f"{name} watched {other} from nearby."),
        "threaten": ("threatened", f"{name} threatened {other} and demanded they leave."),
        "leave": ("left", f"{name} turned back rather than approach {other}."),
    }[action.choice]
    engine._log(f"contact_{kind}", cid, text, target=visitor)
    if action.choice == "leave":
        citizen = village.citizens[cid]
        move = MoveTo(destination_id=citizen.home)
        if engine.validate(citizen, move) is None:
            engine._apply(citizen, move, "Heading home after an encounter.")
