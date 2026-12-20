"""Environmental events: validated changes to shared conditions (spec §10).

An event changes conditions only. It never tells anyone what to do: citizens learn about it
through their observations and decide for themselves. Effective values are derived from the
active events each time they're needed; the baseline rules are never overwritten.
"""

from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, Field

EventType = Literal[
    "drought",
    "harvest",
    "wood_shortage",
    "winter",
    "storm",
    "hurricane",
    "discovery",
    "new_citizen",
    "wealthy_trader",
    "risky_trader",
    "technology",
]
Severity = Literal["mild", "severe"]

# (type, severity) -> parameters. Harvest and wood shortage have a single preset.
PRESETS: dict[tuple[str, str], dict[str, float]] = {
    ("drought", "mild"): {"food_yield_multiplier": 0.5},
    ("drought", "severe"): {"food_yield_multiplier": 0.3},
    ("harvest", "mild"): {"food_yield_multiplier": 1.5},
    ("wood_shortage", "mild"): {"woodlot_fraction": 0.5},
}


PERMANENT = {
    "discovery": "A quarry opens. Anyone at its door can gather stone for repairs.",
    "new_citizen": "A new farmer comes to live in the village.",
    "wealthy_trader": "A merchant arrives with a large stock of goods.",
    "risky_trader": "A merchant arrives with little stock and a risky borrowing strategy.",
    "technology": "Improved implements add one more unit whenever a tool is used.",
}
PRESETS.update({(name, "mild"): {} for name in PERMANENT})
PRESETS["winter", "mild"] = {"food_yield_multiplier": 0.75}
# A storm also floods the fields: food yields fall 70% and field work costs 70% more energy.
PRESETS["storm", "mild"] = {"food_yield_multiplier": 0.3, "field_energy_multiplier": 1.7}

# Simulation rules version, recorded with every comparison so that replay can reproduce
# exactly the rules a recording was made under (see branches.replay).
#   1: food output rounded down (the published Milestone 4 rules)
#   2: under changed weather, the rounded-off fraction carried in thousandths
#   3: the fraction carried exactly; storms cut food yields and make field work harder
#   4: groups, help, theft, rulings, changing sides (the m4-all line)
#   5: persistent rain, crop failures in drought/frost, hurricane damage, lightning
#      injuries and fires, and visible merchant arrivals (the clan-conflict line,
#      which had no groups or theft; its own version 4 was an early form of this)
#   6: both: the version 4 society rules and the version 5 weather
RULES_VERSION = 6
CURRENT_PRESETS = {
    **PRESETS,
    ("drought", "mild"): {"food_yield_multiplier": 0.0},
    ("drought", "severe"): {"food_yield_multiplier": 0.0},
    ("winter", "mild"): {"food_yield_multiplier": 0.0},
    ("hurricane", "mild"): {"food_yield_multiplier": 0.0, "woodlot_fraction": 0.0},
}
LEGACY_PRESETS = {("storm", "mild"): {}}  # versions 1 and 2


def society_rules(version: int) -> bool:
    """Groups, help, theft, rulings and changing sides (versions 4 and 6+)."""
    return version == 4 or version >= 6


def hard_weather(version: int) -> bool:
    """Crop failures, hurricanes, lightning and merchant arrivals (versions 5+)."""
    return version >= 5


def presets_for(version: int) -> dict[tuple[str, str], dict[str, float]]:
    if hard_weather(version):
        return CURRENT_PRESETS
    return PRESETS if version >= 3 else PRESETS | LEGACY_PRESETS


class EventRequest(BaseModel):
    """What the player asks for in the experiment panel."""

    type: EventType
    severity: Severity = "mild"
    duration_days: int = Field(2, ge=1, le=10)
    start_tick: int | None = None  # None: the next tick


class EnvironmentEvent(BaseModel):
    id: str
    type: EventType
    start_tick: int
    end_tick: int  # the event is over from this tick on
    parameters: dict[str, float]
    public_description: str
    status: Literal["scheduled", "active", "ended"] = "scheduled"
    repaired_sites: list[str] = Field(default_factory=list, exclude_if=lambda sites: not sites)


def make_event(
    req: EventRequest,
    now: int,
    ticks_per_day: int,
    next_id: int,
    rules_version: int = RULES_VERSION,
) -> EnvironmentEvent:
    """Validate a request against the presets and build the event. Raises ValueError."""
    params = presets_for(rules_version).get((req.type, req.severity))
    if params is None:
        raise ValueError(f"{req.type} has no {req.severity} preset")
    start = now + 1 if req.start_tick is None else req.start_tick
    if start <= now:
        raise ValueError(f"an event must start in the future (now is tick {now})")
    days = f"{req.duration_days} day{'s' if req.duration_days != 1 else ''}"
    return EnvironmentEvent(
        id=f"env-{next_id}",
        type=req.type,
        start_tick=start,
        end_tick=start + req.duration_days * ticks_per_day,
        parameters=dict(params),
        public_description=_describe(req.type, params, days),
    )


def _describe(kind: str, params: dict[str, float], days: str) -> str:
    if kind in PERMANENT:
        return PERMANENT[kind]
    if kind == "hurricane":
        return f"A hurricane flattened the forest. Fields and forests yield nothing for {days}."
    if kind == "winter":
        if not params["food_yield_multiplier"]:
            return f"Winter for {days}. Fields produce no food, and meals and work cost more."
        return f"Winter for {days}. Food yields fall 25%, meals and work cost more."
    if kind == "storm":
        closed = f"The workshop is closed for {days} unless repaired sooner."
        if "food_yield_multiplier" not in params:
            return closed
        return f"{closed} Flooded fields: food yields fall 70% and field work is 70% harder."
    if kind == "drought":
        cut = round((1 - params["food_yield_multiplier"]) * 100)
        return f"A drought has reduced farm yields by {cut}% for {days}."
    if kind == "harvest":
        gain = round((params["food_yield_multiplier"] - 1) * 100)
        return f"An abundant harvest has raised farm yields by {gain}% for {days}."
    lost = round((1 - params["woodlot_fraction"]) * 100)
    return (
        f"A wood shortage: the forest lost {lost}% of its wood and has reduced capacity for {days}."
    )


def active(events: list[EnvironmentEvent]) -> list[EnvironmentEvent]:
    return [e for e in events if e.status == "active"]


def food_multiplier(events: list[EnvironmentEvent]) -> float:
    """Product of the farm-yield multipliers of all active events."""
    result = 1.0
    for e in active(events):
        result *= e.parameters.get("food_yield_multiplier", 1.0)
    return result


def wood_capacity(events: list[EnvironmentEvent], base: int) -> int:
    """The forest's current capacity: halved (again) for each active wood shortage."""
    capacity = base
    for e in active(events):
        if "woodlot_fraction" in e.parameters:
            capacity = int(capacity * e.parameters["woodlot_fraction"])
    return capacity


def exact_multiplier(events: list[EnvironmentEvent], name: str) -> Fraction:
    """The product of one parameter over the active events, as an exact fraction.
    Presets are short decimals, so Fraction(str(x)) is exactly the intended value."""
    result = Fraction(1)
    for e in active(events):
        if name in e.parameters:
            result *= Fraction(str(e.parameters[name]))
    return result
