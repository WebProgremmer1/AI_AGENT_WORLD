from civilization.village.actions import Build, GatherWood, Work
from civilization.village.engine import default_engine
from civilization.village.hazards import strike
from civilization.village.model import load_village
from civilization.village.saves import engine_state, restore_engine
from civilization.village.world_events import EventRequest


def test_founders_start_with_no_wood_and_gather_before_building():
    engine = default_engine(load_village("first_contact_frontier"))
    v = engine.village
    emma = v.citizens["emma"]
    assert all(c.count("wood") == 0 for c in v.citizens.values())
    assert "wood" in engine.validate(emma, Build(site=emma.home))
    forest = v.buildings["forest"]
    emma.x, emma.y = forest.door
    before = v.forest_stock(forest.id)
    assert engine.validate(emma, GatherWood()) is None
    engine._apply(emma, GatherWood(), "")
    assert emma.count("wood") == 2
    assert v.forest_stock(forest.id) == before - 2
    assert engine.validate(emma, Build(site=emma.home))
    emma.x, emma.y = v.buildings[emma.home].door
    assert engine.validate(emma, Build(site=emma.home)) is None


def test_lightning_fire_is_local_temporary_and_persists_in_a_save():
    engine = default_engine()
    v = engine.village
    target = v.citizens["emma"]
    bystander = v.citizens["oliver"]
    target.x, target.y = v.buildings["farm"].door
    strike(engine, target.tile, ignite=True)
    assert target.needs.energy == 78
    assert target.weather_injury_until > v.tick
    assert bystander.weather_injury_until == 0
    assert "injury" in engine.validate(target, Work())
    assert len(v.hazards.fires) == 1
    restored = default_engine()
    restore_engine(restored, engine_state(engine))
    assert restored.village.hazards == v.hazards
    engine.run(v.hazards.fires[0].until)
    assert not v.hazards.fires
    assert any(e.type == "fire_out" for e in engine.events)


def test_wealthy_merchant_arrives_in_gold_at_a_working_market():
    engine = default_engine(load_village("frontier"))
    event = engine.schedule_event(EventRequest(type="wealthy_trader"))
    engine.step()
    assert event.status == "scheduled"
    market = engine.village.buildings["market"]
    market.planned = False
    engine.step()
    merchant = next(c for c in engine.village.citizens.values() if c.wealthy_merchant)
    assert merchant.tile == market.door
    assert merchant.color == "#edb62f"
    assert merchant.count("wood") == 15
    assert event.status == "ended"
    card = next(c for c in engine.snapshot()["citizens"] if c["id"] == merchant.id)
    assert card["wealthy_merchant"]


def test_storm_can_strike_and_ignite_without_player_input():
    engine = default_engine(load_village("first_contact"))
    engine.schedule_event(EventRequest(type="storm"))
    engine.run(12)
    event_types = {e.type for e in engine.events}
    assert {"lightning_struck", "fire_started", "weather_injury"} <= event_types
