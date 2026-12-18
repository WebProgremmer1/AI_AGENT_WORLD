"""Each action's rules, exercised through one engine tick.

Needs decay by satiety 2 / energy 1 at the end of every tick, so expected
values below include that decay.
"""

from conftest import FixedMind, make_world

from civilization.actions import Consume, Gather, Move, Rest, Wait
from civilization.engine import Simulation
from civilization.world import Needs


def run_one(world, action):
    sim = Simulation(world, {"ada": FixedMind(action)})
    [event, *_] = sim.step()
    return sim.world.agents["ada"], event


def test_consume_food_raises_satiety(agent_factory):
    world = make_world(agent_factory(needs=Needs(satiety=50), inventory={"food": 2}))
    ada, event = run_one(world, Consume(item="food"))
    assert event.success
    assert ada.needs.satiety == 50 + 30 - 2
    assert ada.count("food") == 1


def test_consume_missing_item_is_rejected(agent_factory):
    world = make_world(agent_factory(needs=Needs(satiety=50)))
    ada, event = run_one(world, Consume(item="food"))
    assert not event.success
    assert event.detail == "has no food"
    assert ada.needs.satiety == 48


def test_consume_inedible_item_is_rejected(agent_factory):
    world = make_world(agent_factory(inventory={"wood": 1}))
    ada, event = run_one(world, Consume(item="wood"))
    assert not event.success
    assert "not edible" in event.detail
    assert ada.count("wood") == 1


def test_rest_restores_energy_up_to_max(agent_factory):
    world = make_world(agent_factory(needs=Needs(energy=90)))
    ada, event = run_one(world, Rest())
    assert event.success
    assert ada.needs.energy == 100 - 1


def test_move_to_adjacent_location_costs_energy(agent_factory):
    world = make_world(agent_factory())
    ada, event = run_one(world, Move(to="field"))
    assert event.success
    assert ada.location == "field"
    assert ada.needs.energy == 100 - 3 - 1


def test_move_to_non_adjacent_location_is_rejected(agent_factory):
    world = make_world(agent_factory())
    ada, event = run_one(world, Move(to="moon"))
    assert not event.success
    assert "not adjacent" in event.detail
    assert ada.location == "yard"


def test_move_when_exhausted_is_rejected(agent_factory):
    world = make_world(agent_factory(needs=Needs(energy=2)))
    ada, event = run_one(world, Move(to="field"))
    assert not event.success
    assert event.detail == "too exhausted to move"


def test_gather_takes_one_unit(agent_factory):
    world = make_world(agent_factory(location="field"), food=3)
    ada, event = run_one(world, Gather(item="food"))
    assert event.success
    assert ada.count("food") == 1
    assert world.locations["field"].resources["food"].amount == 2


def test_gather_absent_resource_is_rejected(agent_factory):
    world = make_world(agent_factory(location="yard"))
    ada, event = run_one(world, Gather(item="food"))
    assert not event.success
    assert event.detail == "there is no food at yard"
    assert ada.inventory == {}


def test_wait_succeeds_and_changes_nothing_but_decay(agent_factory):
    world = make_world(agent_factory())
    ada, event = run_one(world, Wait())
    assert event.success
    assert ada.needs == Needs(satiety=98, energy=99)
