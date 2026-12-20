"""Engine behaviour: simultaneous decisions, phased resolution, world updates."""

import pytest
from conftest import FixedMind, make_world

from civilization.actions import Gather, Move, Rest
from civilization.engine import Simulation
from civilization.scenario import default_minds, default_world
from civilization.world import Needs


def contest_last_food(agent_factory, seed):
    """Two agents in the field both try to take the only unit of food."""
    world = make_world(
        agent_factory("ada", location="field"), agent_factory("bram", location="field"), food=1
    )
    minds = {"ada": FixedMind(Gather(item="food")), "bram": FixedMind(Gather(item="food"))}
    sim = Simulation(world, minds, seed=seed)
    events = sim.step()
    return sim, minds, events


def test_contested_gather_has_exactly_one_winner(agent_factory):
    sim, _, events = contest_last_food(agent_factory, seed=0)
    gathers = [e for e in events if e.action == "gather food"]
    assert sorted(e.success for e in gathers) == [False, True]
    loser = next(e for e in gathers if not e.success)
    assert loser.detail == "no food left at field"
    held = sum(a.count("food") for a in sim.world.agents.values())
    assert held == 1  # food is never duplicated


def test_contest_winner_depends_only_on_seed(agent_factory):
    def winner(seed):
        _, _, events = contest_last_food(agent_factory, seed)
        return next(e.agent_id for e in events if e.success and e.action == "gather food")

    assert winner(7) == winner(7)
    assert {winner(seed) for seed in range(20)} == {"ada", "bram"}  # both can win


def test_all_agents_observe_the_same_pre_tick_world(agent_factory):
    _, minds, _ = contest_last_food(agent_factory, seed=0)
    # Whoever resolved second still *saw* the food: decisions use the snapshot.
    assert minds["ada"].observations[0].resources_here["food"] == 1
    assert minds["bram"].observations[0].resources_here["food"] == 1


def test_phases_resolve_self_then_gather_then_move(agent_factory):
    world = make_world(
        agent_factory("ada", location="field"),
        agent_factory("bram", location="field"),
        agent_factory("cleo", location="field"),
        food=1,
    )
    minds = {
        "ada": FixedMind(Move(to="yard")),
        "bram": FixedMind(Gather(item="food")),
        "cleo": FixedMind(Rest()),
    }
    events = Simulation(world, minds).step()
    assert [e.action for e in events] == ["rest", "gather food", "move to yard"]


def test_observation_is_a_copy(agent_factory):
    world = make_world(agent_factory(inventory={"food": 1}))
    sim = Simulation(world, {"ada": FixedMind()})
    observation = sim.observe("ada")
    observation.me.inventory["food"] = 999
    observation.me.needs.satiety = 0
    assert world.agents["ada"].count("food") == 1
    assert world.agents["ada"].needs.satiety == 100


def test_rejection_is_shown_to_agent_next_tick(agent_factory):
    mind = FixedMind(Move(to="moon"))
    sim = Simulation(make_world(agent_factory()), {"ada": mind})
    sim.run(2)
    [feedback] = mind.observations[1].recent_events
    assert not feedback.success
    assert "not adjacent" in feedback.detail


def test_starving_status_reported_once(agent_factory):
    world = make_world(agent_factory(needs=Needs(satiety=3)))
    sim = Simulation(world, {"ada": FixedMind()})
    events = sim.run(5)
    starving = [e for e in events if e.kind == "status" and e.detail == "is starving"]
    assert len(starving) == 1
    assert starving[0].tick == 1  # 3 -> 1 -> 0
    assert world.agents["ada"].needs.satiety == 0


def test_resources_regrow_up_to_max(agent_factory):
    world = make_world(agent_factory(), food=3, food_regen=1)
    Simulation(world, {"ada": FixedMind()}).run(10)
    assert world.locations["field"].resources["food"].amount == 5


def test_tick_counter_advances(agent_factory):
    sim = Simulation(make_world(agent_factory()), {"ada": FixedMind()})
    sim.run(3)
    assert sim.world.tick == 3
    assert {e.tick for e in sim.events} == {0, 1, 2}


def test_every_agent_needs_a_mind(agent_factory):
    with pytest.raises(ValueError, match="no mind"):
        Simulation(make_world(agent_factory()), {})


def test_mind_must_return_an_action(agent_factory):
    class BrokenMind:
        def decide(self, observation):
            return "eat everything"

    sim = Simulation(make_world(agent_factory()), {"ada": BrokenMind()})
    with pytest.raises(TypeError):
        sim.step()


def test_default_scenario_is_reproducible():
    def run(seed):
        sim = Simulation(default_world(), default_minds(), seed=seed)
        return sim.run(50), sim.world

    events_a, world_a = run(seed=1)
    events_b, world_b = run(seed=1)
    assert events_a == events_b
    assert world_a == world_b


def test_default_scenario_agents_survive_two_days():
    sim = Simulation(default_world(), default_minds(), seed=1)
    events = sim.run(48)
    assert not [e for e in events if e.detail in ("is starving", "is exhausted")]
