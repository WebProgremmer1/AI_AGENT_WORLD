import json
from collections import Counter

import pytest
from test_village import Scripted, place

from civilization.village.actions import Train, Work
from civilization.village.engine import VillageEngine, default_engine
from civilization.village.model import load_village
from civilization.village.saves import engine_state, restore_engine


@pytest.mark.parametrize("name,count", [("ten_citizens", 10), ("twenty_citizens", 20)])
def test_larger_villages(name, count):
    v = load_village(name)
    assert len(v.citizens) == count
    e = default_engine(v)
    for c in v.citizens.values():
        assert all(e._path(c, b.door) is not None for b in v.buildings.values())
    limit = v.rules.forest_limit
    e.run(480)
    harvests = Counter()
    for event in e.events:
        if event.type == "work_completed" and event.data.get("wood", 0) > 0:
            harvests[event.actor, event.tick // 40] += event.data["wood"]
            assert harvests[event.actor, event.tick // 40] <= limit
        if event.type == "ballot_result":
            limit = event.data["limit"]
    assert max(harvests.values()) > 0 and limit == v.rules.forest_limit
    assert v.woodlot_stock >= 0 and all(min(c.inventory.values()) >= 0 for c in v.citizens.values())
    assert any(k.accepted_tick for k in v.contracts.values())
    assert any(k.status in ("kept", "broken") for k in v.contracts.values())


def scripted(**scripts):
    v = load_village("ten_citizens")
    return VillageEngine(v, {cid: scripts.get(cid, Scripted()) for cid in v.citizens})


def test_training_takes_time_at_the_new_workplace_and_survives_restore():
    train = Train(occupation="forager")
    e = scripted(arthur=Scripted(train))
    a = e.village.citizens["arthur"]
    assert e.validate(a, train)
    place(e, "arthur", "forest")
    assert e.validate(a, Train(occupation="unknown"))
    assert e.validate(a, Train(occupation="lumberjack"))
    e.run(8)
    copy = scripted()
    restore_engine(copy, json.loads(json.dumps(engine_state(e))))
    a = copy.village.citizens["arthur"]
    copy.run(8)
    assert a.occupation == "lumberjack" and a.activity.remaining_ticks == 1
    copy.step()
    assert a.occupation == "forager" and copy.village.job_of("arthur").product == "food"
    assert sum(x.type == "trained" for x in copy.events) == 1


def test_shared_stock_and_individual_allowance():
    e = scripted(arthur=Scripted(Work()), henry=Scripted(Work()))
    v = e.village
    v.woodlot_stock = 3
    v.rules.forest_limit = 2
    a = place(e, "arthur", "forest")
    b = place(e, "henry", "forest")
    e.run(4)
    assert (a.harvested_today, b.harvested_today, v.woodlot_stock) == (2, 1, 0)
    assert "allowance" in e.validate(a, Work())
    e.run(36)
    assert a.harvested_today == b.harvested_today == 0
    assert e.validate(a, Work()) is None
