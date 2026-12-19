"""Survival data: the balance numbers and the state of winter, food and illness.

Plain data only (the rules are in winter.py, provisions.py and illness.py). A village runs
these systems only when its rules carry a `survival` block, so villages and saves without
one behave exactly as before. See docs/survival.md.
"""

import hashlib
from typing import Literal

from pydantic import BaseModel, Field

Season = Literal["spring", "summer", "autumn", "winter"]
SEASONS: tuple[Season, ...] = ("spring", "summer", "autumn", "winter")
Warmth = Literal["warm", "cool", "cold"]
RationPolicy = Literal["normal", "reduced", "sick_first"]
WinterPlan = Literal["firewood", "preserve", "repairs"]


class SurvivalRules(BaseModel):
    """Every balance number for winter, food and illness, in one place."""

    # --- seasons and temperature (degrees Celsius) ---
    season_days: int = Field(6, ge=2)
    start_season: Season = "summer"
    temperatures: dict[Season, int] = {"spring": 10, "summer": 20, "autumn": 6, "winter": -6}
    temperature_swing: int = Field(3, ge=0)  # daily variation either side of the typical value
    cold_snap_drop: int = 8  # an active winter event makes the day this much colder
    winter_food_yield: str = "1/2"  # farm and forage output in the winter season
    warning_days_before_winter: int = 2  # a second warning this many days before winter

    # --- houses and heating ---
    comfort_temperature: int = 14
    wall_shelter: int = 8  # degrees a sound house keeps out without a fire
    insulation_shelter: int = 4  # extra degrees kept out per insulation level
    degrees_per_wood: int = 12  # one wood makes up this many degrees for a day
    damaged_below: int = 60  # condition under this is a damaged house
    damaged_heat_loss: str = "3/2"  # a damaged house needs this much more wood
    insulation_saving: str = "1/4"  # each insulation level needs this much less wood
    max_insulation: int = 2
    warm_at: int = 12  # indoor temperature for "warm"
    cool_at: int = 5  # indoor temperature for "cool" (below: "cold")
    house_capacity: int = 4  # residents plus guests
    start_condition_damaged: int = 40  # every third house (by a fixed hash) starts damaged
    start_woodpile: int = 2
    repair_wood: int = 2
    repair_amount: int = 40
    repair_ticks: int = 6
    repair_ticks_with_tool: int = 3
    insulate_wood: int = 2
    insulate_ticks: int = 6

    # --- cold exposure and health (checked every cold_check_ticks) ---
    cold_check_ticks: int = Field(5, ge=1)
    cold_threshold: int = 5  # exposure builds below this temperature
    cold_degrees_per_point: int = 4
    hungry_cold_extra: int = 1
    warm_recovery: int = 5
    chilled_at: int = 30
    very_cold_at: int = 60
    freezing_at: int = 85
    freezing_health_loss: int = 2
    chilled_energy_cost: int = 5
    very_cold_energy_cost: int = 10
    starving_health_loss: int = 5  # per day at hunger 100
    health_recovery_per_day: int = 6
    weak_below: int = 40  # health under this: too weak to work

    # --- food ---
    fresh_shelf_days: int = 4
    cold_shelf_days: int = 8  # when the day is colder than cold_threshold
    preserved_shelf_days: int = 30
    preserve_batch: int = 4  # most fresh food preserved in one go
    preserve_wood: int = 1  # wood for the smoking fire per batch
    preserve_ticks: int = 4
    preserve_spoil_warning: int = 3  # fresh food this many units or more close to spoiling
    ration_low_days: int = 3  # a store below this many days of food prompts rationing
    ration_ok_days: int = 6  # a store at or above this lets rationing end
    stash_discovery_chance: float = 0.25  # per housemate per day

    # --- illness ---
    incubation_days: int = 2
    min_sick_days: int = 2
    recovering_days: int = 2
    immune_days: int = 10
    serious_chance: float = 0.25
    house_transmission: float = 0.35  # per night sharing a house with someone sick
    contact_transmission: float = 0.08  # per check within one tile of someone sick
    contact_check_ticks: int = Field(5, ge=1)
    cold_vulnerability: float = 1.5  # very cold villagers catch it this much more easily
    hunger_vulnerability: float = 1.3
    isolation_contact: float = 0.25  # staying home cuts housemate transmission to this
    base_recovery: float = 0.35  # per day once the minimum sickness has passed
    treated_recovery: float = 0.3
    care_recovery: float = 0.1
    hungry_recovery_penalty: float = 0.15
    cold_recovery_penalty: float = 0.15
    mild_health_loss: int = 1
    serious_health_loss: int = 6
    treated_loss_factor: str = "1/2"
    mild_energy_cost: int = 10
    merchant_illness_chance: float = 0.3  # a merchant arriving in autumn or winter
    start_medicine: int = 1
    medicine_ticks: int = 6
    treat_ticks: int = 4
    care_ticks: int = 3


class House(BaseModel):
    """One home's winter state. Capacity counts residents and guests."""

    condition: int = Field(100, ge=0, le=100)
    insulation: int = Field(0, ge=0)
    woodpile: int = Field(0, ge=0)
    capacity: int = Field(2, ge=1)
    guests: list[str] = []
    need: int = 0  # wood the house needed this morning (whole units, after the carry)
    heat_carry: int = Field(0, ge=0, lt=1000)  # thousandths of a wood still owed
    burned: int = 0  # wood it actually burned this morning
    indoor: int = 20  # indoor temperature today
    warmth: Warmth = "warm"
    stash: dict[str, int] = {}  # owner -> food hidden here (known only to them)
    found_by: dict[str, list[str]] = {}  # owner -> who has discovered their stash


class Illness(BaseModel):
    """A villager's fever. Incubating is invisible to everyone, the villager included."""

    state: Literal["incubating", "sick", "recovering"]
    since_day: int
    severity: Literal["mild", "serious"] = "mild"
    source: str  # "contact", "house", "traveler" or "merchant"
    caught_from: str | None = None
    treated: bool = False
    cared_day: int = -1
    isolating: bool = False
    asked_isolation: bool = False


class SurvivalState(BaseModel):
    houses: dict[str, House] = {}
    # Fresh food by place ("c:<citizen>", "pantry", "pantry:<settlement>", "store:<group>"):
    # [day made, amount], oldest first; always sums to the place's food count.
    batches: dict[str, list[list[int]]] = {}
    preserved_batches: dict[str, list[list[int]]] = {}  # "c:<citizen>" -> [day made, amount]
    temperature: int = 20
    day_seen: int = -1  # the last day whose morning has been processed
    warnings: list[str] = []
    healers: list[str] = []
    illness: dict[str, Illness] = {}
    immune_until: dict[str, int] = {}  # citizen -> first day they can catch it again
    rations: dict[str, RationPolicy] = {}  # group -> policy (missing: normal)
    ration_day: dict[str, int] = {}  # citizen -> last day they drew a ration under rationing
    ration_asked: dict[str, int] = {}  # group -> last day the leader was asked
    plans: dict[str, WinterPlan] = {}  # group or settlement -> priority before winter
    tasks: dict[str, int] = {}  # citizen -> tick their current task started (for the card)
    caring: dict[str, str] = {}  # healer -> the patient they chose to treat next
    treat_asked: dict[str, int] = {}  # healer -> last day they weighed whom to treat


def chance(*key: object) -> float:
    """A repeatable number in [0, 1) for a key, so runs replay without saved randomness."""
    digest = hashlib.sha256(":".join(map(str, key)).encode()).hexdigest()
    return int(digest[:8], 16) / 2**32
