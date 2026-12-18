"""Generated towns, weather, parallel decisions and metrics."""

import random
import threading
import time

import pytest
from conftest import FixedMind, make_world

from civilization.actions import Move, Wait
from civilization.climate import CONDITIONS, roll_condition
from civilization.engine import Simulation
from civilization.events import Event
from civilization.metrics import compute_metrics, gini
from civilization.town import generate_town, scripted_minds
from civilization.world import Needs


def test_generated_town_is_valid_and_reproducible():
    a, b = generate_town(15, seed=4), generate_town(15, seed=4)
    assert a == b
    assert len(a.agents) == 15
    assert all(agent.personality and agent.goal for agent in a.agents.values())
    assert generate_town(15, seed=5) != a


@pytest.mark.parametrize("n", [1, 21])
def test_town_size_limits(n):
    with pytest.raises(ValueError):
        generate_town(n)


def test_twenty_scripted_agents_run_reproducibly():
    def run():
        world = generate_town(20, seed=2)
        sim = Simulation(world, scripted_minds(world, 2), seed=2)
        return sim.run(48)

    assert run() == run()


def test_weather_rolls_are_seeded():
    assert [roll_condition(random.Random(1)) for _ in range(5)] == [
        roll_condition(random.Random(1)) for _ in range(5)
    ]


def test_weather_changes_each_morning_and_is_announced(agent_factory):
    world = make_world(agent_factory())
    world.climate_enabled = True
    world.ticks_per_day = 2
    mind = FixedMind()
    events = Simulation(world, {"ada": mind}, seed=1).run(6)
    news = [e for e in events if e.agent_id == "town"]
    assert [e.tick for e in news] == [0, 2, 4]
    # every agent sees the morning's news all day long
    assert [mind.observations[t].news for t in (0, 1, 2, 3)] == [
        news[0].detail,
        news[0].detail,
        news[1].detail,
        news[1].detail,
    ]


def test_storm_blocks_paths(agent_factory):
    world = make_world(agent_factory())
    world.condition = "storm"
    CONDITIONS["storm"].blocked.append("field")
    try:
        events = Simulation(world, {"ada": FixedMind(Move(to="field"))}).step()
    finally:
        CONDITIONS["storm"].blocked.remove("field")
    assert events[0].detail == "the way to field is blocked (storm)"


def test_drought_stops_food_regrowth(agent_factory):
    world = make_world(agent_factory(), food=0, food_regen=1)
    world.condition = "drought"
    Simulation(world, {"ada": FixedMind()}).run(3)
    assert world.locations["field"].resources["food"].amount == 0


def test_cold_snap_and_starvation_drain_energy_faster(agent_factory):
    world = make_world(agent_factory(needs=Needs(satiety=0)))
    world.condition = "cold_snap"
    Simulation(world, {"ada": FixedMind()}).step()
    assert world.agents["ada"].needs.energy == 100 - 1 - 1 - 1  # base, cold, starving


def test_parallel_decisions_match_sequential():
    def run(parallel):
        world = generate_town(12, seed=9)
        return Simulation(world, scripted_minds(world, 9), seed=9, parallel_decisions=parallel).run(
            30
        )

    assert run(1) == run(6)


def test_parallel_decisions_overlap_in_time(agent_factory):
    """Slow minds (like LLM calls) run concurrently, not one after another."""
    active, peak, lock = [0], [0], threading.Lock()

    class SlowMind:
        def decide(self, observation):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            return Wait()

    agents = [agent_factory(f"a{i}") for i in range(4)]
    sim = Simulation(make_world(*agents), {a.id: SlowMind() for a in agents}, parallel_decisions=4)
    sim.step()
    assert peak[0] > 1


def test_gini():
    assert gini([5, 5, 5]) == 0.0
    assert gini([0, 0, 9]) == pytest.approx(0.667, abs=0.001)
    assert gini([]) == 0.0


def test_metrics_count_social_and_economic_activity(agent_factory):
    world = make_world(agent_factory("ada", inventory={"food": 4}), agent_factory("bram"))
    world.agents["ada"].relationship("bram").score = 12
    events = [
        Event(tick=0, agent_id="bram", kind="action", action="accept offer o1", target="ada"),
        Event(tick=0, agent_id="ada", kind="action", action="give 1 food to bram", target="bram"),
        Event(tick=0, agent_id="ada", kind="action", action="say to bram"),
        Event(tick=0, agent_id="ada", kind="action", action="gather food", success=False),
        Event(tick=1, agent_id="bram", kind="status", detail="is starving"),
    ]
    m = compute_metrics(world, events)
    assert (m.trades, m.trading_pairs, m.gifts, m.messages) == (1, 1, 1, 1)
    assert (m.rejected, m.starvation_events) == (1, 1)
    assert m.strongest_bonds[0] == ("ada", "bram", 12)
    assert m.wealth_gini == 0.5


def test_twelve_llm_agents_run_in_parallel_with_budget():
    """End to end: LLM minds (fake client), planning, talk, weather, threads."""
    from civilization.llm.budget import CallBudget
    from civilization.llm.fake import FakeLLMClient, tool_response
    from civilization.llm.types import LLMResponse
    from civilization.llm_mind import LLMMind

    def respond(system, messages, tools):
        prompt = messages[0].content
        if tools is None:
            return LLMResponse(text="Find food\nMake friends")
        if "Also here: nobody" not in prompt:
            other = prompt.split("Also here: ")[1].split(",")[0].split(".")[0]
            return tool_response("say", to=other, message="Hello neighbour!", thought="be social")
        return tool_response("rest", thought="")

    world = generate_town(12, seed=1)
    world.ticks_per_day = 6
    budget = CallBudget(max_calls=10_000)
    client = FakeLLMClient(respond)
    minds = {aid: LLMMind(client, budget) for aid in world.agents}
    sim = Simulation(world, minds, seed=1, parallel_decisions=4)
    events = sim.run(12)
    metrics = compute_metrics(world, events)
    assert metrics.messages > 0
    assert metrics.mean_relationship > 0
    # 12 decisions per tick, plus a plan per agent per day and a reflection from day 1
    assert budget.calls == 12 * 12 + 12 * 2 + 12
