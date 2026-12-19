"""Environmental events: validated changes to shared conditions (spec §10).

An event changes conditions only. It never tells anyone what to do: citizens learn about it
through their observations and decide for themselves. Effective values are derived from the
active events each time they're needed; the baseline rules are never overwritten.
"""

from typing import Literal

from pydantic import BaseModel, Field

EventType = Literal[
    "drought",
    "harvest",
    "wood_shortage",
    "winter",
    "storm",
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
PRESETS["storm", "mild"] = {}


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


def make_event(req: EventRequest, now: int, ticks_per_day: int, next_id: int) -> EnvironmentEvent:
    """Validate a request against the presets and build the event. Raises ValueError."""
    params = PRESETS.get((req.type, req.severity))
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
    if kind == "winter":
        return f"Winter for {days}. Food yields fall 25%, meals and work cost more."
    if kind == "storm":
        return f"The workshop is closed for {days} unless repaired sooner."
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
