"""Spec milestone 3: environmental events, the experiment panel's API, scripted scarcity
reactions and metrics. No test calls a real model."""

import pytest
from pydantic import ValidationError
from test_village import Scripted, engine_with, place

from civilization.village.actions import Decision, Wait, Work
from civilization.village.orchestrator import triggers
from civilization.village.world_events import EventRequest, food_multiplier, wood_capacity


def events_of(e, kind):
    return [ev for ev in e.events if ev.type == kind]


def last_work(e, cid):
    return [ev for ev in events_of(e, "work_completed") if ev.actor == cid][-1]


def farming_engine(**work):
    """Emma at the farm without a tool, working forever without tiring."""
    e = engine_with(emma=Scripted(*[Work(**work)] * 200))
    e.village.rules.work_energy_cost = 0
    emma = place(e, "emma", "farm")
    emma.inventory["tools"], emma.equipped_tool_uses = 0, 0
    return e


# --- environmental events --------------------------------------------------------


def test_drought_halves_farm_output_then_restores():
    e = farming_engine()
    e.schedule_event(EventRequest(type="drought", duration_days=1))
    e.run(4)  # the drought starts at tick 1; the first work completes at tick 4
    assert events_of(e, "environment_started")
    assert last_work(e, "emma").data["food"] == 1  # floor(3 * 0.5)
    e.run(e.village.rules.ticks_per_day)
    assert events_of(e, "environment_ended")
    assert e.village.environment[0].status == "ended"
    assert last_work(e, "emma").data["food"] == 3


def test_severe_drought_can_yield_zero():
    e = farming_engine()
    e.schedule_event(EventRequest(type="drought", severity="severe", duration_days=1))
    e.run(4)
    work = last_work(e, "emma")
    assert work.data["food"] == 0  # floor(3 * 0.3)
    assert work.success


def test_two_droughts_stack_and_end_separately():
    e = farming_engine()
    tpd = e.village.rules.ticks_per_day
    first = e.schedule_event(EventRequest(type="drought", duration_days=1))
    second = e.schedule_event(EventRequest(type="drought", duration_days=1, start_tick=2))
    e.run(2)
    assert food_multiplier(e.village.environment) == pytest.approx(0.25)
    e.run(first.end_tick - 2)
    assert food_multiplier(e.village.environment) == pytest.approx(0.5)
    e.run(second.end_tick - first.end_tick)
    assert food_multiplier(e.village.environment) == pytest.approx(1.0)
    assert second.end_tick == 2 + tpd


def test_harvest_raises_output():
    e = farming_engine()
    e.schedule_event(EventRequest(type="harvest"))
    e.run(4)
    assert last_work(e, "emma").data["food"] == 4  # floor(3 * 1.5)


def test_harvest_with_a_tool():
    e = farming_engine(use_tool=True)
    e.village.citizens["emma"].inventory["tools"] = 1
    e.schedule_event(EventRequest(type="harvest"))
    e.run(4)
    assert last_work(e, "emma").data["food"] == 7  # floor((3 + 2) * 1.5)


def test_wood_shortage_halves_stock_and_caps_regrowth():
    e = engine_with()
    tpd = e.village.rules.ticks_per_day
    base = e.village.rules.woodlot_capacity
    assert e.village.woodlot_stock == 30
    event = e.schedule_event(EventRequest(type="wood_shortage", duration_days=1))
    e.run(1)
    assert e.village.woodlot_stock == 15
    assert wood_capacity(e.village.environment, base) == 15
    e.run(tpd)  # a day boundary passes while the shortage is active
    assert e.village.woodlot_stock == 15  # regrowth capped at the lowered capacity
    e.run(event.end_tick - e.village.tick)
    assert wood_capacity(e.village.environment, base) == base
    assert e.village.woodlot_stock == 15  # ending the shortage restores capacity, not stock


@pytest.mark.parametrize(
    "request_args",
    [
        {"type": "harvest", "severity": "severe"},
        {"type": "wood_shortage", "severity": "severe"},
        {"type": "drought", "start_tick": 0},  # not in the future
    ],
)
def test_invalid_event_requests_are_refused(request_args):
    e = engine_with()
    e.run(1)
    with pytest.raises(ValueError):
        e.schedule_event(EventRequest(**request_args))
    assert e.village.environment == []


@pytest.mark.parametrize("days", [0, 11])
def test_event_duration_is_bounded(days):
    with pytest.raises(ValidationError):
        EventRequest(type="drought", duration_days=days)


def test_citizens_observe_active_events_and_get_a_trigger():
    watcher = Scripted(*[Wait(duration=1)] * 10)
    e = engine_with(arthur=watcher)
    e.run(1)
    before = e.observe("arthur")
    e.schedule_event(EventRequest(type="drought"))
    e.run(1)
    after = e.observe("arthur")
    assert [ev.type for ev in after.active_events] == ["drought"]
    assert "drought" in after.active_events[0].public_description
    reasons = triggers(before, Decision(action=Wait(duration=1)), after)
    assert any(r.startswith("conditions changed") for r in reasons)
    snap = e.snapshot()
    assert [ev["type"] for ev in snap["active_events"]] == ["drought"]
