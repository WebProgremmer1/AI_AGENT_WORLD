"""Regression scenarios from the five village playtests."""

from collections import Counter

import pytest

from civilization.village.engine import default_engine
from civilization.village.model import Contract, Items, load_village
from civilization.village.policy import RoutinePolicy
from civilization.village.relationships import Relationship
from civilization.village.world_events import EventRequest


@pytest.mark.parametrize("size", ["default_village", "ten_citizens", "twenty_citizens"])
def test_tools_still_made_in_last_two_days(size):
    engine = default_engine(load_village(size))
    events = engine.run(480)
    assert any(
        e.type == "work_completed" and e.tick > 400 and e.data.get("tools", 0) > 0 for e in events
    )
    assert not any(e.type == "went_hungry" for e in events)
    assert any("agreed at" in m.text for m in engine.village.messages)
    for citizen in engine.village.citizens.values():
        if citizen.occupation == "forager":
            assert not any(
                o.proposer == citizen.id and o.requests.tools
                for o in engine.village.offers.values()
            )


def test_default_changes_credit_decision():
    engine = default_engine(load_village("ten_citizens"))
    obs = engine.observe("sam")
    obs.me.inventory["food"] = 8
    next(p for p in obs.citizens if p.id == "nora").distance = 0
    obs.contracts = [
        Contract(
            id="loan",
            proposer="nora",
            recipient="sam",
            created_tick=0,
            due_tick=60,
            advance=Items(food=2),
            delivery=Items(tools=1),
        )
    ]
    policy = RoutinePolicy()
    assert policy.decide(obs).action.accept
    obs.relationships["nora"] = Relationship(trust=-12)
    assert not policy.decide(obs).action.accept


@pytest.mark.parametrize("name,shock", [("twenty_citizens", "drought"), ("ten_citizens", "winter")])
def test_recovery_and_workshop_repair(name, shock):
    engine = default_engine(load_village(name))
    v = engine.village
    original = Counter(c.occupation for c in v.citizens.values())
    engine.schedule_event(
        EventRequest(
            type=shock, duration_days=10, severity="severe" if shock == "drought" else "mild"
        )
    )
    if shock == "drought":
        # Fractional output now carries over, so a severe drought alone no longer starves
        # anyone into retraining. A winter on top (x0.3 x 0.75) still does, which keeps
        # the retrain-and-return path under test.
        engine.schedule_event(EventRequest(type="winter", duration_days=10))
    engine.schedule_event(EventRequest(type="storm", start_tick=481, duration_days=5))
    events = engine.run(1200)
    assert any(e.type == "workshop_repaired" and 481 <= e.tick < 681 for e in events)
    if shock == "drought":
        assert any(e.type == "trained" for e in events)
    assert original == Counter(c.occupation for c in v.citizens.values())
    assert len({e.data["limit"] for e in events if e.type == "ballot_result"}) > 1


def test_map_marker_clicks_across_adjacent_tiles():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not (node := shutil.which("node")):
        pytest.skip("Node is needed for the JavaScript canvas regression")
    engine = default_engine(load_village("twenty_citizens"))
    frames = []
    for _ in range(38):  # includes former collisions at ticks 25 and 37
        frames.append(engine.snapshot()["citizens"])
        engine.step()
    subprocess.run(
        [node, Path(__file__).with_name("village_map.cjs")],
        input=json.dumps(frames),
        text=True,
        check=True,
    )


def test_toolmaker_can_buy_missing_wood_without_spending_last_meal():
    obs = default_engine().observe("oliver")
    obs.me.inventory = {"food": 2}
    assert RoutinePolicy._want(obs) == ("wood", Items(food=1), Items(wood=1))
    obs.me.inventory["food"] = 1
    assert RoutinePolicy._want(obs) is None
