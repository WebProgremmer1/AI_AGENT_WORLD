"""Spec milestone 3: environmental events, the experiment panel's API, scripted scarcity
reactions and metrics. No test calls a real model."""

import math
from fractions import Fraction

import pytest
from pydantic import ValidationError
from test_village import Scripted, engine_with, place, three_citizen_engine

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
    e.rules_version = 3
    e.schedule_event(EventRequest(type="drought", duration_days=1))
    e.run(4)  # the drought starts at tick 1; the first work completes at tick 4
    assert events_of(e, "environment_started")
    assert last_work(e, "emma").data["food"] == 1  # floor(3 * 0.5)
    assert "(conditions: output x0.5)" in last_work(e, "emma").message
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


def works_of(e, cid):
    return [ev.data["food"] for ev in events_of(e, "work_completed") if ev.actor == cid]


def test_severe_drought_carries_the_remainder():
    # 3 x 0.3 = 0.9 food per work: the fractions add up instead of being lost,
    # so the advertised -70% holds on average instead of becoming -100%.
    e = farming_engine()
    e.rules_version = 3
    e.schedule_event(EventRequest(type="drought", severity="severe", duration_days=5))
    e.run(4 * 10)  # ten works of three ticks each, the first ending at tick 4
    made = works_of(e, "emma")
    assert made[:5] == [0, 1, 1, 1, 1]  # 0.9, 1.8, 2.7, 3.6, 4.5 accumulated
    assert sum(made) == math.floor(0.9 * len(made) + 1e-9)


def test_hungry_worker_in_a_drought_carries_the_remainder():
    # 3 x 0.5 (drought) x 0.5 (hungry) = 0.75 per work
    e = farming_engine()
    e.rules_version = 3
    e.village.citizens["emma"].inventory["food"] = 0
    e.village.citizens["emma"].needs.hunger = 100
    e.schedule_event(EventRequest(type="drought", duration_days=3))
    e.run(13)
    assert works_of(e, "emma")[:4] == [0, 1, 1, 1]  # 0.75, 1.5, 2.25, 3.0


def test_remainder_is_saved_and_unused_in_normal_conditions():
    from civilization.village.saves import engine_state, restore_engine

    e = farming_engine()
    e.rules_version = 3
    e.schedule_event(EventRequest(type="drought", severity="severe", duration_days=1))
    e.run(4)
    assert e.village.citizens["emma"].food_remainder == Fraction(9, 10)
    copy = farming_engine()
    restore_engine(copy, engine_state(e))
    assert copy.village.citizens["emma"].food_remainder == Fraction(9, 10)
    e.run(e.village.rules.ticks_per_day)  # the drought is over
    remainder = e.village.citizens["emma"].food_remainder
    e.run(e.village.rules.ticks_per_day)  # full output, remainder untouched
    assert set(works_of(e, "emma")[-10:]) == {3}
    assert e.village.citizens["emma"].food_remainder == remainder


def test_stacked_weather_keeps_the_exact_remainder():
    # Review item 6: five stacked severe droughts give 3 x 0.3^5 = 0.00729 food per work.
    # Rounding each work to thousandths made 2,000 works yield 14 food instead of 14.58.
    e = farming_engine()
    e.rules_version = 3
    for _ in range(5):
        e.schedule_event(EventRequest(type="drought", severity="severe", duration_days=10))
    e.step()  # the droughts start
    emma = e.village.citizens["emma"]
    made = sum(e._food_output(emma, 3, False, 0.3**5) for _ in range(2000))
    assert made == 14 and emma.food_remainder == Fraction(58, 100)


def test_version_2_rules_round_the_remainder_to_thousandths():
    e = farming_engine()
    e.rules_version = 2
    e.schedule_event(EventRequest(type="drought", severity="severe", duration_days=1))
    e.run(4)
    emma = e.village.citizens["emma"]
    assert emma.food_carry == 900 and emma.food_remainder == 0


def test_a_version_2_remainder_carries_into_exact_rules():
    e = farming_engine()
    e.rules_version = 3
    emma = e.village.citizens["emma"]
    emma.food_carry = 500
    e.schedule_event(EventRequest(type="drought", severity="severe", duration_days=1))
    e.run(4)  # 0.5 + 0.9 = 1.4
    assert works_of(e, "emma") == [1]
    assert emma.food_carry == 0 and emma.food_remainder == Fraction(2, 5)


def test_food_remainder_must_be_a_fraction_of_one_unit():
    from civilization.village.model import Citizen

    data = farming_engine().village.citizens["emma"].model_dump(mode="json")
    assert data["food_remainder"] == "0"
    for bad in ("1", "-1/2", "abc"):
        with pytest.raises(ValidationError):
            Citizen.model_validate(data | {"food_remainder": bad})


def test_storm_floods_the_fields():
    # The user's rule: a storm cuts every food job to 30% and field work costs 70% more.
    e = farming_engine()
    e.rules_version = 4  # isolate the flood multiplier from lightning injuries
    e.village.rules.work_energy_cost = 10
    emma = e.village.citizens["emma"]
    e.schedule_event(EventRequest(type="storm", duration_days=1))
    before = emma.needs.energy
    e.run(4)
    assert works_of(e, "emma") == [0] and emma.food_remainder == Fraction(9, 10)
    assert before - emma.needs.energy == 17
    assert "food yields fall 70%" in e.village.environment[0].public_description


def test_storm_leaves_other_work_at_normal_cost():
    e = engine_with(arthur=Scripted(*[Work()] * 5))
    arthur = place(e, "arthur", "forest")
    e.schedule_event(EventRequest(type="storm", duration_days=1))
    before = arthur.needs.energy
    e.run(4)
    assert before - arthur.needs.energy == e.village.rules.work_energy_cost


def test_older_rules_keep_the_old_storm():
    e = farming_engine()
    e.rules_version = 2
    event = e.schedule_event(EventRequest(type="storm", duration_days=1))
    assert event.parameters == {}
    e.run(4)
    assert works_of(e, "emma") == [3]


def test_normal_work_never_builds_a_remainder():
    e = farming_engine()
    e.run(40)
    assert set(works_of(e, "emma")) == {3}
    assert e.village.citizens["emma"].food_carry == 0


def test_two_droughts_stack_and_end_separately():
    e = farming_engine()
    e.rules_version = 3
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


# --- scripted scarcity reactions (mock policy) ------------------------------------

from test_village_social import side_by_side  # noqa: E402

from civilization.village.actions import ProposeTrade  # noqa: E402
from civilization.village.factory import build_village  # noqa: E402
from civilization.village.model import Activity, Items  # noqa: E402
from civilization.village.policy import RoutinePolicy  # noqa: E402

WOOD_FOR_3_FOOD = ProposeTrade(recipient_id="emma", gives=Items(wood=3), requests=Items(food=3))


def busy_for_a_tick(e, cid):
    """Keep a citizen waiting through tick 1, so it decides when an offer arrives at tick 2."""
    e.village.citizens[cid].activity = Activity(type="waiting", remaining_ticks=2)


def emma_answers(food):
    e = engine_with(arthur=Scripted(WOOD_FOR_3_FOOD), emma=RoutinePolicy())
    e.village.citizens["emma"].inventory["food"] = food
    e.village.citizens["arthur"].inventory["wood"] = 3
    side_by_side(e)
    busy_for_a_tick(e, "emma")
    e.run(2)
    return e


def test_farmer_short_of_food_counters_for_less():
    e = emma_answers(food=7)
    (counter,) = events_of(e, "trade_countered")
    offer = e.village.offers[counter.data["offer_id"]]
    assert offer.gives == Items(food=1)  # 3 // 2
    assert offer.requests == Items(wood=3)
    assert offer.parent_id == "offer-1"
    assert counter.summary.startswith("(scripted)")


def test_farmer_with_plenty_accepts():
    e = emma_answers(food=20)
    assert events_of(e, "trade_accepted")
    assert not events_of(e, "trade_countered")


def test_a_counter_offer_is_never_countered_again():
    counter = ProposeTrade(recipient_id="emma", gives=Items(wood=3), requests=Items(food=3))
    e = engine_with(arthur=Scripted(counter), emma=RoutinePolicy())
    e.village.offers.clear()
    e.village.citizens["emma"].inventory["food"] = 7
    e.village.citizens["arthur"].inventory["wood"] = 3
    side_by_side(e)
    busy_for_a_tick(e, "emma")
    e.step()
    e.village.offers["offer-1"].parent_id = "offer-0"  # make Arthur's offer a counter-offer
    e.step()
    assert not events_of(e, "trade_countered")
    assert events_of(e, "trade_accepted")


def test_two_expiries_pause_proposals_to_that_partner_for_a_day():
    e = engine_with(arthur=RoutinePolicy())  # Emma (scripted) never answers
    arthur = e.village.citizens["arthur"]
    arthur.inventory.update(food=0, wood=12)
    tpd = e.village.rules.ticks_per_day
    e.run(4 * tpd + 2)
    per_day = [0] * 5
    for ev in events_of(e, "trade_proposed"):
        if ev.actor == "arthur" and ev.target == "emma":
            per_day[ev.tick // tpd] += 1
    assert per_day[:4] == [1, 1, 0, 1]
    paused = [ev for ev in e.events if ev.actor == "arthur" and "expire" in ev.summary]
    assert paused and paused[0].summary.startswith("(scripted)")


def test_mock_village_survives_a_mild_drought():
    engine, _ = build_village("mock", "three_citizens")
    tpd = engine.village.rules.ticks_per_day
    engine.schedule_event(EventRequest(type="drought", start_tick=tpd, duration_days=2))
    engine.run(6 * tpd)
    during = [ev for ev in events_of(engine, "trade_accepted") if ev.tick >= tpd]
    assert during, "trade continues during and after the drought"
    assert all(c.needs.hunger < 100 for c in engine.village.citizens.values())
    assert any(
        ev.data.get("food") == 0 and tpd <= ev.tick < 3 * tpd
        for ev in events_of(engine, "work_completed")
    )


# --- metrics --------------------------------------------------------------------

from fastapi.testclient import TestClient  # noqa: E402
from test_village_relationships import traded  # noqa: E402

from civilization.village.api import create_village_app  # noqa: E402
from civilization.village.metrics import village_metrics  # noqa: E402
from civilization.village.model import TradeOffer  # noqa: E402


def test_metrics_count_offers_and_realised_ratios():
    e = traded()  # Arthur gave 1 wood for 2 of Emma's food
    for n, status in enumerate(["rejected", "expired"], start=10):
        e.village.offers[f"offer-{n}"] = TradeOffer(
            id=f"offer-{n}",
            proposer="arthur",
            recipient="oliver",
            gives=Items(wood=2),
            requests=Items(tools=1),
            status=status,
            created_tick=0,
            visible_from=1,
            expires_at=40,
        )
    m = village_metrics(e)
    assert m["offers_by_status"] == {
        "pending": 0,
        "accepted": 1,
        "rejected": 1,
        "countered": 0,
        "cancelled": 0,
        "expired": 1,
    }
    assert m["exchanges"] == [
        {
            "pair": "food/wood",
            "food": 2,
            "wood": 1,
            "ratio": 0.5,
            "unit": "wood per food",
            "count": 1,
        }
    ]
    assert m["totals"] == {
        item: sum(c.count(item) for c in e.village.citizens.values())
        for item in ("food", "wood", "tools")
    }
    assert m["stocks"]["emma"]["wood"] == e.village.citizens["emma"].count("wood")
    changes = m["relationship_changes"]
    assert {(c["source"], c["target"], c["dimension"]) for c in changes} >= {
        ("emma", "arthur", "trust"),
        ("arthur", "emma", "trust"),
    }
    assert all(c["event_id"] for c in changes)


def test_metrics_count_gifts_and_hungry_days():
    e = engine_with()
    e.village.citizens["oliver"].inventory["food"] = 0
    e.run(e.village.rules.ticks_per_day)
    m = village_metrics(e)
    assert m["hungry_days"]["oliver"] == 1
    assert m["hungry_days"]["emma"] == 0
    assert m["gifts"] == []


def add_contracts(e, statuses):
    """Contracts in creation order, as the engine stores them."""
    from civilization.village.model import Contract

    for n, status in enumerate(statuses, start=1):
        e.village.contracts[f"deal-{n}"] = Contract(
            id=f"deal-{n}",
            proposer="emma",
            recipient="arthur",
            delivery=Items(food=1),
            advance=Items(),
            created_tick=n,
            due_tick=n + 40,
            status=status,
        )


def test_metrics_send_open_and_recent_agreements_only():
    # The page polls metrics every tick, so a long run must not resend the whole ledger.
    from civilization.village.metrics import RECENT_AGREEMENTS

    e = engine_with()
    old = RECENT_AGREEMENTS + 10
    add_contracts(e, ["active"] + ["kept"] * old + ["pending", "broken"])
    m = village_metrics(e)
    ids = [k["id"] for k in m["agreements"]]
    total = old + 3
    # every open one, however old (deal-1, deal-62), plus only the 50 newest finished ones
    # (deal-63 and kept deal-13..61); creation order kept
    first_recent = total - RECENT_AGREEMENTS  # one slot of the tail is the open deal-62
    assert ids == ["deal-1", *[f"deal-{n}" for n in range(first_recent, total + 1)]]
    assert (
        len([k for k in m["agreements"] if k["status"] in ("kept", "broken")]) == RECENT_AGREEMENTS
    )
    assert m["agreements_total"] == total
    assert m["agreements_by_status"] == {
        "pending": 1,
        "active": 1,
        "declined": 0,
        "expired": 0,
        "kept": old,
        "broken": 1,
    }


def test_metrics_short_ledger_is_sent_whole():
    e = engine_with()
    add_contracts(e, ["kept", "pending", "declined"])
    m = village_metrics(e)
    assert [k["id"] for k in m["agreements"]] == ["deal-1", "deal-2", "deal-3"]
    assert m["agreements_total"] == 3


def test_metrics_endpoint():
    with TestClient(create_village_app(three_citizen_engine)) as client:
        client.post("/api/step", params={"ticks": 5})
        body = client.get("/api/metrics").json()
    assert set(body) >= {
        "offers_by_status",
        "exchanges",
        "gifts",
        "hungry_days",
        "stocks",
        "totals",
        "relationship_changes",
    }


# --- experiment panel API ---------------------------------------------------------


def test_trigger_event_endpoint():
    with TestClient(create_village_app(three_citizen_engine)) as client:
        r = client.post("/api/environment", json={"type": "drought", "duration_days": 2})
        assert r.status_code == 200
        assert r.json()["event"]["type"] == "drought"
        client.post("/api/step")
        snap = client.get("/api/snapshot").json()
        assert [e["type"] for e in snap["active_events"]] == ["drought"]


def test_trigger_event_rejects_bad_request():
    with TestClient(create_village_app(three_citizen_engine)) as client:
        bad = {"type": "harvest", "severity": "severe"}
        assert client.post("/api/environment", json=bad).status_code == 422
        assert client.post("/api/environment", json={"type": "flood"}).status_code == 422
        too_long = {"type": "drought", "duration_days": 30}
        assert client.post("/api/environment", json=too_long).status_code == 422


def test_inspector_shows_memories_with_sources():
    e = traded()
    memories = e.citizen_details("emma")["memories"]
    assert set(memories) == {"working", "episodic", "beliefs"}
    trade = memories["episodic"][-1]
    assert trade["content"] == "I traded 2 food to Arthur for 1 wood."
    assert trade["source_event_ids"]
