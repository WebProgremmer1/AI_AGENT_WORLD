import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_village import Scripted, engine_with, place
from village_helpers import golden_digest

from civilization.village.actions import (
    Contribute,
    Decision,
    ProposeTrade,
    Quarry,
    Repair,
    Vote,
    Wait,
    Work,
)
from civilization.village.api import create_village_app
from civilization.village.engine import default_engine
from civilization.village.metrics import village_metrics
from civilization.village.model import Items, load_village
from civilization.village.report import CallCounter, format_report, run_scaling
from civilization.village.saves import engine_state, restore_engine, write_save
from civilization.village.world_events import EventRequest


def test_messaging_notes_are_optional_linked_and_bounded():
    offer = ProposeTrade(
        recipient_id="arthur",
        gives=Items(food=1),
        requests=Items(wood=1),
        message="Meet at market?",
    )
    e = engine_with(emma=Scripted(offer))
    e.step()
    assert not e.observe("arthur").new_messages
    assert not any(x.type == "message_sent" for x in e.observe("arthur").recent_results)
    e.step()
    assert e.policies["arthur"].seen[-1].new_messages[0].offer_id == "offer-1"
    assert not e.policies["oliver"].seen[-1].new_messages
    other = engine_with(emma=Scripted(offer.model_copy(update={"message": "a" * 281})))
    other.step()
    assert not other.village.messages and not other.village.offers


def test_invalid_goods():
    for terms in ({"gold": 1}, {"food": True}, {"food": 1.5}, {"tools": -1}):
        with pytest.raises(ValidationError):
            Items(**terms)


def test_goal_log_and_private_evidence():
    e = engine_with(
        emma=Scripted(
            Decision(
                action=Wait(),
                current_goal="Find a buyer",
                summary="Stocked enough food.",
                previous_goal_status="achieved",
            )
        )
    )
    e.step()
    details = e.citizen_details("emma")
    change = details["goal_history"][0]
    assert change["data"]["reported_status"] == "achieved"
    assert details["decisions"][0]["event_id"] == change["data"]["next_event"]
    assert "decisions" not in e.snapshot()
    assert "decisions" not in e.observe("arthur").citizens[0].model_dump()


def test_winter_and_discovery():
    e = engine_with(emma=Scripted(Work(use_tool=False)))
    c = place(e, "emma", "farm")
    e.schedule_event(EventRequest(type="winter", duration_days=1))
    e.schedule_event(EventRequest(type="technology"))
    e.run(4)
    assert (c.count("food"), c.needs.energy) == (3, 85)
    assert e.village.rules.tool_bonus == 3
    with pytest.raises(ValueError):
        e.schedule_event(EventRequest(type="technology"))
    e.run(36)
    assert c.count("food") == 1
    e.step()
    assert not e.village.winter


def test_storm_revalidates_work_and_can_be_repaired():
    e = engine_with(oliver=Scripted(Work()))
    c = place(e, "oliver", "workshop")
    e.schedule_event(EventRequest(type="storm", start_tick=3))
    e.run(4)
    assert c.count("wood") == 2 and c.count("tools") == 0 and e.validate(c, Work())
    assert not e.validate(c, Repair())
    e._apply_decision(c, Decision(action=Repair()))
    assert c.count("wood") == 0 and not e.village.workshop_damaged("workshop")
    assert e.validate(c, Repair())


def test_quarry_is_reachable_and_stone_repairs():
    e = engine_with()
    e.schedule_event(EventRequest(type="discovery"))
    e.schedule_event(EventRequest(type="storm"))
    e.step()
    a = e.village.citizens["arthur"]
    assert e._path(a, e.village.buildings["quarry"].door) is not None
    assert e.validate(a, Quarry())
    place(e, "arthur", "quarry")
    e._apply_decision(a, Decision(action=Quarry()))
    assert a.count("stone") == 1 and a.needs.energy == 90
    place(e, "arthur", "workshop")
    e._apply_decision(a, Decision(action=Repair()))
    assert a.count("stone") == 0 and a.count("wood") == 1
    assert not e.village.workshop_damaged("workshop")


@pytest.mark.parametrize("kind", ["new_citizen", "wealthy_trader", "risky_trader"])
def test_arrival_has_own_policy_and_no_fabricated_reputation(tmp_path, kind):
    e = default_engine()
    e.schedule_event(EventRequest(type=kind))
    e.step()
    v = e.village
    assert len(v.citizens) == 6 and set(e.policies) == set(v.citizens)
    assert not e.relationships.edges
    write_save(e, tmp_path, "arrival")
    with TestClient(create_village_app(saves_dir=tmp_path)) as client:
        assert client.post("/api/load", json={"name": "arrival"}).status_code == 200
        assert client.post("/api/step?ticks=30").status_code == 200
        assert client.get("/api/snapshot").json()["population"] == 6


def test_pantry_conserves_and_records_custom():
    e = engine_with()
    v = e.village
    for cid in v.citizens:
        c = place(e, cid, "market")
        e._apply_decision(c, Decision(action=Contribute(food=2)))
    assert sum(c.count("food") for c in v.citizens.values()) + v.pantry == 9
    assert v.community()["sharing_custom"]
    e.run(80)
    assert v.pantry == 3
    assert sum(x.type == "sharing_custom" for x in e.events) == 1
    assert not any(x.type == "went_hungry" for x in e.events)


def test_governance_needs_turnout_and_prevents_duplicate_ballots():
    e = engine_with()
    v = e.village
    v.rules.council = True
    v.rules.forest_limit = 3
    v.tick = 120
    a = v.citizens["arthur"]
    vote = Vote(limit=1, day=3)
    e._apply_decision(a, Decision(action=vote))
    assert e.validate(a, vote)
    e.run(40)
    assert v.rules.forest_limit == 3 and not v.votes
    assert e.validate(a, vote)
    v.tick = 280
    for c in v.citizens.values():
        e._apply_decision(c, Decision(action=Vote(limit=2, day=7)))
    e.run(40)
    assert v.rules.forest_limit == 2


def test_counter_is_observational_and_by_job_reconciles():
    plain = default_engine()
    counted = default_engine()
    counted.policies = {cid: CallCounter(p, 1) for cid, p in counted.policies.items()}
    plain.run(120)
    counted.run(120)
    assert golden_digest(plain) == golden_digest(counted)
    assert all(p.capped_calls <= 4 and p.reflections == 3 for p in counted.policies.values())
    m = village_metrics(counted)
    assert m["by_job"]["farmer"]["citizens"] == 2
    assert sum(x["food"] for x in m["by_job"].values()) == m["totals"]["food"]
    assert "three_citizens" in format_report([run_scaling("three_citizens", 2)])


def test_partner_rotation_nearby_and_existing_offer():
    e = default_engine()
    p = e.policies["arthur"]
    obs = e.observe("arthur")
    assert p._choose_partner(obs, "food").id == "emma"
    obs.day = 1
    assert p._choose_partner(obs, "food").id == "sophie"
    p.skip_until_day["sophie"] = 2
    assert p._choose_partner(obs, "food").id == "emma"
    p.skip_until_day.clear()
    place(e, "arthur", "farm")
    place(e, "sophie", "farm")
    assert p._choose_partner(e.observe("arthur"), "food").id == "sophie"
    a = e.village.citizens["arthur"]
    e._apply_decision(
        a,
        Decision(
            action=ProposeTrade(recipient_id="emma", gives=Items(wood=1), requests=Items(food=1))
        ),
    )
    assert p._choose_partner(e.observe("arthur"), "food").id == "emma"


def test_village_services_and_restart():
    e = default_engine(load_village("twenty_citizens"))
    for kind in ["winter", "storm", "discovery", "technology", "risky_trader"]:
        e.schedule_event(EventRequest(type=kind))
    e.run(130)
    state = json.loads(json.dumps(engine_state(e)))
    other = default_engine(e.village.model_copy(deep=True))
    restore_engine(other, state)
    e.run(200)
    other.run(200)
    assert e.village == other.village and golden_digest(e) == golden_digest(other)
    assert e.village.sheltered
    assert not any("open offers" in ev.message and ev.type == "rejected" for ev in e.events)
