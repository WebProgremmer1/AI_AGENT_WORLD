"""ScriptedMind priorities, checked against real observations."""

from conftest import FixedMind, make_world

from civilization.actions import Consume, Gather, Move, Rest, Wait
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
