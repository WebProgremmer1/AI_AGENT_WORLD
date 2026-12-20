"""ScriptedMind priorities, checked against real observations."""

from conftest import FixedMind, make_world

from civilization.actions import Consume, Gather, Move, OfferTrade, Rest, Wait
from civilization.engine import Simulation
from civilization.minds import ScriptedMind
from civilization.world import Needs


def decide(agent, food=1, work_location="field"):
    sim = Simulation(make_world(agent, food=food), {agent.id: FixedMind()})
    mind = ScriptedMind(work_location=work_location, food_location="field")
    return mind.decide(sim.observe(agent.id))


def test_tired_agent_rests(agent_factory):
    assert decide(agent_factory(needs=Needs(energy=10, satiety=10))) == Rest()


def test_hungry_agent_eats_what_it_carries(agent_factory):
    agent = agent_factory(needs=Needs(satiety=20), inventory={"food": 1})
    assert decide(agent) == Consume(item="food")


def test_hungry_agent_gathers_food_where_it_stands(agent_factory):
    assert decide(agent_factory(location="field", needs=Needs(satiety=20))) == Gather(item="food")


def test_hungry_agent_walks_toward_food(agent_factory):
    assert decide(agent_factory(location="yard", needs=Needs(satiety=20))) == Move(to="field")


def test_content_agent_walks_to_work(agent_factory):
    assert decide(agent_factory(location="yard")) == Move(to="field")


def test_content_agent_works_at_work_location(agent_factory):
    assert decide(agent_factory(location="field")) == Gather(item="food")


def test_agent_waits_when_nothing_to_do(agent_factory):
    assert decide(agent_factory(location="field"), food=0) == Wait()


def test_scripted_mind_accepts_food_when_hungry(agent_factory):
    world = make_world(
        agent_factory("ada", needs=Needs(satiety=60), inventory={"wood": 2}),
        agent_factory("bram", inventory={"food": 3}),
    )
    bram = FixedMind(
        OfferTrade(to="ada", give_item="food", give_qty=1, want_item="wood", want_qty=1)
    )
    sim = Simulation(world, {"ada": ScriptedMind(work_location="yard"), "bram": bram})
    sim.run(2)
    assert world.agents["ada"].count("food") == 1


def test_scripted_mind_crafts_before_eating_raw_food(agent_factory):
    agent = agent_factory(needs=Needs(satiety=20), inventory={"food": 1, "wood": 1})
    sim = Simulation(make_world(agent), {agent.id: FixedMind()})
    action = ScriptedMind(work_location="field").decide(sim.observe(agent.id))
    assert action.kind == "craft" and action.recipe == "meal"


def test_scripted_mind_offers_surplus_for_food(agent_factory):
    ada = agent_factory("ada", needs=Needs(satiety=20), inventory={"wood": 5})
    world = make_world(ada, agent_factory("bram", location="field"), food=0)
    world.agents["ada"].location = "field"  # a food spot that has run out
    sim = Simulation(world, {"ada": FixedMind(), "bram": FixedMind()})
    action = ScriptedMind(work_location="field", food_location="field").decide(sim.observe("ada"))
    assert action.kind == "offer_trade"
    assert (action.to, action.give_item, action.want_item) == ("bram", "wood", "food")
