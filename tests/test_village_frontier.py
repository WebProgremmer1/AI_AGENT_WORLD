import pytest
from fastapi.testclient import TestClient

from civilization.village.actions import Repair
from civilization.village.api import create_village_app
from civilization.village.engine import default_engine
from civilization.village.first_contact import build
from civilization.village.frontier import found
from civilization.village.model import load_village
from civilization.village.saves import engine_state, restore_engine
from civilization.village.world_events import EventRequest, food_multiplier


def test_repair_leaves_rain_and_flooding_active_for_two_full_days():
    engine = default_engine()
    village = engine.village
    rain = engine.schedule_event(EventRequest(type="storm"))
    engine.step()
    smith = village.citizens["oliver"]
    smith.x, smith.y = village.buildings["workshop"].door
    smith.inventory["wood"] = 2
    assert engine.validate(smith, Repair()) is None
    engine._apply(smith, Repair(), "")
    assert not village.workshop_damaged("workshop")
    assert engine.validate(smith, Repair())
    assert rain.status == "active"
    assert food_multiplier(village.environment) == 0.3
    engine.run(rain.end_tick - village.tick - 1)
    assert rain.status == "active"
    engine.step()
    assert rain.status == "ended"


@pytest.mark.parametrize("weather", ["winter", "drought", "hurricane"])
def test_bad_weather_clears_crops_then_residents_replant(weather):
    engine = default_engine(load_village("frontier"))
    world = engine.village.frontier
    assert not world.crops
    for _ in range(120):
        engine.step()
        if world.crops:
            break
    assert world.crops
    event = engine.schedule_event(EventRequest(type=weather, duration_days=2))
    engine.step()
    assert not world.crops
    assert food_multiplier(engine.village.environment) == 0
    if weather == "hurricane":
        assert engine.village.woodlot_stock == 0
    while engine.village.tick < event.end_tick - 1:
        engine.step()
        assert not world.crops
    assert not any(
        e.type == "work_completed" and e.data.get("food", 0) > 0
        for e in engine.events
        if event.start_tick <= e.tick < event.end_tick
    )
    if weather == "hurricane":
        assert engine.village.woodlot_stock == 0
    engine.run(80)
    assert any(e.type == "crop_planted" and e.tick >= event.end_tick for e in engine.events)


def test_two_villages_build_from_open_ground_and_staff_new_plot():
    engine = default_engine(found(build(120, 14, 5, 10, 30)))
    v = engine.village
    assert v.height > load_village().height
    assert all(
        b.planned for b in v.buildings.values() if b.kind in {"home", "market", "workshop", "farm"}
    )
    assert not v.frontier.crops
    engine.run(95)
    assert not v.buildings["farm"].planned
    assert not v.buildings["hill_farm"].planned
    with TestClient(create_village_app(lambda _: engine)) as client:
        response = client.post("/api/expansion", json={"kind": "farm", "settlement": "Hill"})
        assert response.status_code == 200
        site = response.json()
        assert site["planned"]
        assert v.first_contact.territory(site["x"]) == "Hill"
    # Supply a resident so this assertion tests the construction workflow, regardless
    # of the previous market bargains.
    resident = next(c for c in v.citizens.values() if c.id.startswith("hill_"))
    resident.inventory["wood"] = 12
    engine.run(120)
    assert not v.buildings[site["id"]].planned
    assert site["id"] in v.jobs
    assert any(c.occupation == site["id"] for c in v.citizens.values())
    restored = default_engine(found(build(120, 14, 5, 10, 30)))
    restore_engine(restored, engine_state(engine))
    assert restored.village.frontier == v.frontier
    assert restored.village.buildings == v.buildings


def test_existing_village_can_expand_without_losing_buildings():
    engine = default_engine(load_village("first_contact"))
    v = engine.village
    initial_height = v.height
    initial_homes = {b.id for b in v.buildings.values() if b.kind == "home"}
    with TestClient(create_village_app(lambda _: engine)) as client:
        reply = client.post("/api/expansion", json={"kind": "home", "settlement": "Hill"})
    assert reply.status_code == 200
    assert v.height == initial_height + 7
    assert all(not v.buildings[home].planned for home in initial_homes)
    assert reply.json()["y"] >= initial_height
    assert (v.first_contact.passage[0], initial_height) in engine._walls
