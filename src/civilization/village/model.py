"""State of the 2D village. Plain data: only the engine changes it (spec §2 rule 1)."""

import tomllib
from fractions import Fraction
from importlib import resources
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    Field,
    PlainSerializer,
    PlainValidator,
    PrivateAttr,
    model_validator,
)

from civilization.village.conflict import ClanPolitics
from civilization.village.dilemmas import Dilemma
from civilization.village.first_contact import PASS, FirstContact
from civilization.village.frontier import Frontier
from civilization.village.hazards import WeatherHazards
from civilization.village.survival import SurvivalRules, SurvivalState
from civilization.village.world_events import EnvironmentEvent

Tile = tuple[int, int]
ITEMS: tuple[str, ...] = ("food", "wood", "tools")


# Held only when nonzero: stone from the quarry; preserved food and medicine (survival).
RESOURCES = (*ITEMS, "stone", "preserved", "medicine")


def _remainder(value: object) -> Fraction:
    result = Fraction(str(value)) if isinstance(value, (int, str)) else value
    if not isinstance(result, Fraction) or not 0 <= result < 1:
        raise ValueError("a food remainder is a fraction from 0 up to 1")
    return result


# An exact fraction of a food unit, saved as text such as "3/10" so it never loses precision.
FoodRemainder = Annotated[Fraction, PlainValidator(_remainder), PlainSerializer(str)]


class Rules(BaseModel):
    """Tunable numbers. Defaults are the spec's §4 starting values."""

    ticks_per_day: int = Field(40, ge=1)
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
    training_ticks: int | None = Field(None, ge=2)
    forest_limit: int | None = Field(None, ge=1)  # per citizen, per day
    scripted_contracts: bool = False
    council: bool = False
    # Winter, food spoilage and illness (docs/survival.md); None keeps them off.
    survival: SurvivalRules | None = Field(None, exclude_if=lambda value: value is None)
    broken_promise_trust: int = -12
    # relationships (M3): applied once per resolved event, clamped to -100..100
    gift_affinity: int = 10  # the recipient's affinity toward the giver
    trade_trust: int = 3  # both sides of a completed trade
    own_product_respect: int = 2  # toward a partner who traded goods of their own making


class Job(BaseModel):
    """What one kind of work does. Jobs live in the village file (spec M4)."""

    workplace: str  # building id
    product: str | None = None
    service: Literal["builder", "merchant"] | None = None
    amount: int = Field(1, ge=1)  # base output per work action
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


class Items(BaseModel, extra="forbid", strict=True):
    """A bundle of goods. Quantities are non-negative integers."""

    food: int = Field(0, ge=0)
    wood: int = Field(0, ge=0)
    tools: int = Field(0, ge=0)

    stone: int = Field(0, ge=0)
    preserved: int = Field(0, ge=0, exclude_if=lambda n: n == 0)  # survival villages only
    medicine: int = Field(0, ge=0, exclude_if=lambda n: n == 0)

    def total(self) -> int:
        return self.food + self.wood + self.tools + self.stone + self.preserved + self.medicine

    def nonzero(self) -> dict[str, int]:
        return {k: v for k, v in self.model_dump().items() if v}

    def describe(self) -> str:
        parts = [
            f"{n} {'tool' if item == 'tools' and n == 1 else item}"
            for item, n in self.nonzero().items()
        ]
        return ", ".join(parts) if parts else "nothing"


class Contract(BaseModel):
    """The proposer owes delivery. The recipient may pay an advance at acceptance."""

    id: str
    proposer: str
    recipient: str
    delivery: Items
    advance: Items
    created_tick: int
    due_tick: int
    status: Literal["pending", "active", "declined", "expired", "kept", "broken"] = "pending"
    accepted_tick: int | None = None
    outcome_event: int | None = None
    # A repayment ruled by a group's leader is delivered into this group's store
    # (rules version 4); None for ordinary agreements between two villagers.
    store: str | None = None


class Message(BaseModel):
    id: int
    sender: str
    recipient: str
    text: str
    offer_id: str | None = None
    sent_tick: int
    deliver_tick: int
    # A witness's structured account of a theft (rules version 4): kind "report" (to the
    # group's leader) or "confront" (to the thief), with thief, group, food and event.
    report: dict[str, int | str] | None = None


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
    occupations: dict[str, str] = {}  # recorded at exchange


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
    kind: Literal["farm", "forest", "workshop", "market", "home", "quarry", "trail"]
    door: Tile
    planned: bool = Field(False, exclude_if=lambda planned: not planned)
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
    greed: float = Field(0.5, ge=0, le=1)
    honesty: float = Field(0.5, ge=0, le=1)
    loyalty: float = Field(0.5, ge=0, le=1)
    fairness: float = Field(0.5, ge=0, le=1)


class Accusation(BaseModel):
    """What a leader knew when they accused someone of a theft, pinned for the response
    and the ruling (rules version 4)."""

    suspect: str
    evidence: Literal["seen", "report", "motive"]
    source: str | None = None  # the witness who reported it
    food: int


class Group(BaseModel):
    """A set of villagers who share a food store kept at one building."""

    id: str
    name: str
    purpose: str
    founder: str
    leader: str
    members: list[str]
    store_food: int = Field(0, ge=0)
    store_door: str  # building id where the store is kept
    ration_per_day: int = 1
    barred: dict[str, int] = {}  # citizen -> tick when barring ends
    history: list[int] = []
    unseen_losses: list[int] = []  # theft event ids the leader has not yet noticed
    cases: list[int] = []  # theft event ids the leader has already acted on
    accusations: dict[str, Accusation] = {}  # theft event id -> the case as accused


class HelpRequest(BaseModel):
    """One villager's request for food to another (rules version 4)."""

    id: int
    asker: str
    helper: str
    food: int = Field(ge=1)
    tick: int
    answered: bool = False


class Needs(BaseModel):
    hunger: int = Field(0, ge=0, le=100)  # 0 = full, 100 = starving
    energy: int = Field(100, ge=0, le=100)


class Activity(BaseModel):
    type: Literal[
        "idle", "thinking", "moving", "working", "training", "resting", "waiting", "tending"
    ] = "idle"
    destination: str | None = None
    path: list[Tile] = []
    training_for: str | None = None
    remaining_ticks: int = 0
    use_tool: bool = False
    # A survival task while tending (repair, insulate, preserve, medicine, treat, care).
    task: str | None = Field(None, exclude_if=lambda value: value is None)
    task_target: str | None = Field(None, exclude_if=lambda value: value is None)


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
    # Survival only: health (100 = well) and cold exposure (0 = warm).
    health: int = Field(100, ge=0, le=100, exclude_if=lambda value: value == 100)
    cold: int = Field(0, ge=0, le=100, exclude_if=lambda value: value == 0)
    weather_injury_until: int = Field(0, ge=0, exclude_if=lambda tick: tick == 0)
    wealthy_merchant: bool = Field(False, exclude_if=lambda rich: not rich)
    equipped_tool_uses: int = 0
    activity: Activity = Activity()
    last_summary: str = ""
    return_job: str | None = None
    harvested_today: int = 0
    group: str | None = None
    drawn_today: int = 0  # rations drawn from the group store today
    theft_day: int = -1  # the last day this citizen faced (or found no) choice at a store
    # Food left over from work under changed conditions (a drought, winter, harvest or
    # storm), so fractional output adds up instead of being rounded away. Rules version 2
    # kept it in thousandths (food_carry); version 3 keeps it exact (food_remainder).
    food_carry: int = Field(0, ge=0, lt=1000)
    food_remainder: FoodRemainder = Fraction(0)
    messages_sent_today: int = 0
    seen_message_id: int = 0  # messages up to this id were shown to the policy

    @model_validator(mode="after")
    def _fill_inventory(self) -> "Citizen":
        unknown = set(self.inventory) - set(RESOURCES)
        if unknown:
            raise ValueError(f"unknown items {sorted(unknown)}")
        if any(n < 0 for n in self.inventory.values()):
            raise ValueError("inventory cannot be negative")
        self.inventory = {
            item: self.inventory.get(item, 0)
            for item in RESOURCES
            if item in ITEMS or item in self.inventory
        }
        return self

    @property
    def tile(self) -> Tile:
        return (self.x, self.y)

    def count(self, item: str) -> int:
        return self.inventory.get(item, 0)


class OpenIdCache(dict):
    """A lookup cache. Pydantic compares private attributes in `==`, and a cache must
    never make two villages with the same state compare as different."""

    def __eq__(self, other: object) -> bool:
        return isinstance(other, OpenIdCache)

    __hash__ = None


OPEN_OFFER = ("pending",)
OPEN_CONTRACT = ("pending", "active")


class Village(BaseModel):
    width: int
    height: int
    tick: int = 0
    rules: Rules = Rules()
    buildings: dict[str, Building]
    obstacles: list[Obstacle] = []
    citizens: dict[str, Citizen]
    politics: ClanPolitics = Field(
        default_factory=ClanPolitics, exclude_if=lambda politics: politics.dispute is None
    )
    hazards: WeatherHazards | None = Field(None, exclude_if=lambda value: value is None)
    frontier: Frontier | None = Field(None, exclude_if=lambda value: value is None)
    first_contact: FirstContact | None = Field(None, exclude_if=lambda value: value is None)
    survival: SurvivalState | None = Field(None, exclude_if=lambda value: value is None)
    woodlot_stock: int = 30
    messages: list[Message] = []
    offers: dict[str, TradeOffer] = {}
    votes: dict[str, int] = {}
    fed_days: int = 0
    pantry: int = Field(0, ge=0)
    contributions: dict[str, int] = {}
    sheltered: bool = False
    technologies: list[str] = []
    contracts: dict[str, Contract] = {}
    next_message_id: int = 1
    next_offer_id: int = 1
    environment: list[EnvironmentEvent] = []  # scheduled, active and ended events
    next_env_id: int = 1
    groups: dict[str, Group] = {}
    dilemmas: list[Dilemma] = []  # posed and not yet answered (rules version 4)
    next_dilemma_id: int = 1
    help_requests: list[HelpRequest] = []  # rules version 4
    next_help_id: int = 1
    jobs: dict[str, Job] = {}  # empty means the default jobs (also for saves from before jobs)
    # Ids of offers and agreements that may still be open, in creation order. Not saved.
    _open_ids: "OpenIdCache" = PrivateAttr(default_factory=lambda: OpenIdCache())

    def open_offers(self) -> list[TradeOffer]:
        """Pending offers in creation order, without rescanning every offer ever made."""
        return self._open("offers", self.offers, OPEN_OFFER)

    def open_contracts(self) -> list[Contract]:
        """Pending and active agreements in creation order."""
        return self._open("contracts", self.contracts, OPEN_CONTRACT)

    def _open(self, name: str, items: dict, open_statuses: tuple[str, ...]) -> list:
        # Statuses only ever move away from open, so a closed id can be dropped for good.
        # Anything added (by the engine, a test or a save) changes the dict's length or
        # identity, and the list is rebuilt from scratch.
        seen = self._open_ids.get(name)
        if seen is None or seen[0] != id(items) or seen[1] != len(items):
            candidates = list(items)
        else:
            candidates = seen[2]
        still_open = [k for k in candidates if k in items and items[k].status in open_statuses]
        self._open_ids[name] = (id(items), len(items), still_open)
        return [items[k] for k in still_open]

    @model_validator(mode="after")
    def _check(self) -> "Village":
        if not self.jobs:
            self.jobs = default_jobs(self.rules)
        for name, job in self.jobs.items():
            if job.workplace not in self.buildings:
                raise ValueError(f"job {name}: unknown workplace {job.workplace!r}")
            if job.service and (job.product or job.inputs or job.draws_from_forest):
                raise ValueError(f"job {name}: a service cannot also produce goods")
            if not job.service and job.product not in RESOURCES:
                raise ValueError(f"job {name}: unknown product {job.product!r}")
            for item, n in job.inputs.items():
                if item not in RESOURCES:
                    raise ValueError(f"job {name}: unknown input item {item!r}")
                if n < 1:
                    raise ValueError(f"job {name}: input {item} must be positive, got {n}")
        if any(cid != c.id for cid, c in self.citizens.items()):
            raise ValueError("citizen id mismatch")
        for gid, g in self.groups.items():
            if gid != g.id:
                raise ValueError(f"group id mismatch for {gid}")
            if g.store_door not in self.buildings:
                raise ValueError(f"group {gid}: unknown store door {g.store_door!r}")
            for member in g.members:
                if member not in self.citizens:
                    raise ValueError(f"group {gid}: unknown member {member!r}")
                if self.citizens[member].group != gid:
                    raise ValueError(f"group {gid}: member {member!r} lists another group")
        for c in self.citizens.values():
            if c.group is not None and (
                c.group not in self.groups or c.id not in self.groups[c.group].members
            ):
                raise ValueError(f"{c.id}: group {c.group!r} does not list them as a member")
        for k, deal in self.contracts.items():
            if (
                k != deal.id
                or deal.proposer not in self.citizens
                or deal.recipient not in self.citizens
                or deal.proposer == deal.recipient
                or not deal.delivery.total()
                or deal.due_tick <= deal.created_tick
                or (deal.status == "active" and deal.accepted_tick is None)
            ):
                raise ValueError(f"invalid contract {k}")
        for b in self.buildings.values():
            if b.door not in b.tiles():
                raise ValueError(f"{b.id}: door {b.door} is outside the building")
            if not self.walkable(b.door) and not (self.first_contact and b.id == PASS):
                raise ValueError(f"{b.id}: door {b.door} is blocked")
        for c in self.citizens.values():
            if c.home not in self.buildings:
                raise ValueError(f"{c.id}: unknown home {c.home}")
            if c.occupation not in self.jobs:
                raise ValueError(
                    f"{c.id}: unknown job {c.occupation!r} (jobs: {sorted(self.jobs)})"
                )
            act = c.activity
            if act.type == "moving":
                dest = self.buildings.get(act.destination or "")
                if not act.path or not dest or act.path[-1] != dest.door:
                    raise ValueError(f"{c.id}: missing path or incorrect destination")
                x, y = c.tile
                for tile in act.path:
                    if abs(tile[0] - x) + abs(tile[1] - y) != 1 or not self.walkable(tile):
                        raise ValueError(f"{c.id}: invalid path step")
                    x, y = tile
            if not self.walkable(c.tile):
                raise ValueError(f"{c.id}: standing on a blocked tile {c.tile}")
        return self

    @property
    def day(self) -> int:
        return self.tick // self.rules.ticks_per_day

    @property
    def winter(self) -> bool:
        return any(e.type == "winter" and e.status == "active" for e in self.environment)

    @property
    def storm(self) -> bool:
        return any(e.type == "storm" and e.status == "active" for e in self.environment)

    def recovery_candidate(self) -> str | None:
        """One volunteer at a time, prioritizing missing occupations."""
        if not self.rules.training_ticks or self.fed_days < 2:
            return None
        if any(e.type == "drought" and e.status == "active" for e in self.environment):
            return None
        people = list(self.citizens.values())
        if any(c.activity.type == "training" for c in people):
            return None
        ready = [
            c
            for c in people
            if c.return_job in self.jobs
            and (not self.storm or self.jobs[c.return_job].draws_from_forest)
            and c.count("food") >= 5
            and c.needs.hunger < self.rules.hungry_at
        ]
        if not ready:
            return None
        return min(
            ready, key=lambda c: (sum(p.occupation == c.return_job for p in people), c.id)
        ).id

    def community(self) -> dict:
        return {
            "recovery": self.recovery_candidate(),
            "forest_stock": self.woodlot_stock if self.rules.council else None,
            "pantry": self.pantry,
            "sheltered": self.sheltered,
            "technologies": self.technologies[:],
            "contributors": len(self.contributions),
            "donated": sum(self.contributions.values()),
            "sharing_custom": len(self.contributions) >= 3
            and sum(self.contributions.values()) >= 6,
            "ballot": self.rules.council and self.day % 4 == 3,
            "votes": len(self.votes),
            "storm": self.storm,
            "winter": self.winter,
        }

    def workshop_damaged(self, site: str) -> bool:
        return any(
            e.type == "storm" and e.status == "active" and site not in e.repaired_sites
            for e in self.environment
        )

    def forest_stock(self, site: str) -> int:
        world = self.first_contact
        if world:
            territory = world.territory(self.buildings[site].door[0])
            if territory:
                return world.settlements[territory].wood
        return self.woodlot_stock

    def harvest_wood(self, site: str, amount: int) -> None:
        world = self.first_contact
        if world:
            territory = world.territory(self.buildings[site].door[0])
            if territory:
                world.settlements[territory].wood -= amount
                return
        self.woodlot_stock -= amount

    def walls(self) -> set[Tile]:
        blocked: set[Tile] = set()
        for o in self.obstacles:
            blocked |= o.tiles()
        for b in self.buildings.values():
            if b.solid:
                blocked |= b.tiles() - {b.door}
        if self.first_contact and not self.first_contact.opened:
            blocked.add(self.first_contact.passage)
        return blocked

    def walkable(self, tile: Tile) -> bool:
        x, y = tile
        return 0 <= x < self.width and 0 <= y < self.height and tile not in self.walls()

    def distance(self, a: str, b: str) -> int:
        ca, cb = self.citizens[a], self.citizens[b]
        return abs(ca.x - cb.x) + abs(ca.y - cb.y)

    def job_of(self, cid: str) -> Job:
        return self.jobs[self.citizens[cid].occupation]

    def group_of(self, cid: str) -> Group | None:
        group = self.citizens[cid].group
        return self.groups.get(group) if group else None

    def store_at(self, building_id: str) -> Group | None:
        """The group whose food store is kept at this building, if any."""
        return next((g for g in self.groups.values() if g.store_door == building_id), None)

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
    if source in {"winter", "first_contact_winter"}:
        village = load_village(
            "first_contact" if source == "first_contact_winter" else "twenty_citizens"
        )
        village.rules.survival = SurvivalRules()
        return village
    if source in {"frontier", "first_contact_frontier"}:
        from civilization.village.frontier import found

        return found(load_village("first_contact" if source == "first_contact_frontier" else None))
    if source == "first_contact":
        from civilization.village.first_contact import build

        return build(120, 14, 5, 10, 30)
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
    if len(buildings) != len(data.get("buildings", [])):
        raise ValueError("duplicate building id")
    citizens = {}
    for c in data.get("citizens", []):
        if c["id"] in citizens or c["home"] not in buildings:
            raise ValueError(f"duplicate citizen or unknown home for {c['id']}")
        door = buildings[c["home"]].door
        citizens[c["id"]] = Citizen(**c, x=door[0], y=door[1])
    rules = Rules(**data.get("rules", {}))
    groups = {}
    for g in data.get("groups", []):
        if g["id"] in groups:
            raise ValueError(f"duplicate group {g['id']}")
        for member in g["members"]:
            if member not in citizens:
                raise ValueError(f"group {g['id']}: unknown member {member!r}")
            if citizens[member].group is not None:
                raise ValueError(f"{member} is in two groups")
            citizens[member].group = g["id"]
        if g["store_door"] not in buildings:
            raise ValueError(f"group {g['id']}: unknown store door {g['store_door']!r}")
        groups[g["id"]] = Group(**g, founder=g["leader"])
    return Village(
        groups=groups,
        width=data["width"],
        height=data["height"],
        rules=rules,
        buildings=buildings,
        obstacles=[Obstacle(**o) for o in data.get("obstacles", [])],
        citizens=citizens,
        jobs={name: Job(**j) for name, j in data.get("jobs", {}).items()},
        woodlot_stock=rules.woodlot_capacity,
    )
