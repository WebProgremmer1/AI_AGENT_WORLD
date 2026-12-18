"""The social rule-based baseline, and a check that social/economic patterns emerge."""

from conftest import FixedMind, make_world

from civilization.actions import OfferTrade, Say
from civilization.engine import Simulation
from civilization.events import Event
from civilization.heuristic_mind import HeuristicMind, traits_from
from civilization.metrics import compute_metrics, daily_breakdown
from civilization.town import generate_town, scripted_minds
from civilization.world import Needs, Relationship


def test_traits_follow_personality_words():
    giver = traits_from("generous, kind, talkative")
    miser = traits_from("greedy, shy, suspicious")
    assert giver.generosity > miser.generosity
    assert miser.greed > giver.greed
    assert giver.sociability > miser.sociability


def observe(world, agent_id, events=()):
    sim = Simulation(world, {a: FixedMind() for a in world.agents})
    sim._last_tick_events = list(events)
    return sim.observe(agent_id)


def test_learns_who_has_food_from_what_people_say(agent_factory):
    world = make_world(
        agent_factory("ada", needs=Needs(satiety=30), inventory={"wood": 4}),
        agent_factory("bram"),
        agent_factory("cleo"),
    )
    heard = Event(
        tick=0, agent_id="cleo", kind="action", action="say to ada",
        detail='"I have 6 food to trade."', target="ada", location="yard",
    )  # fmt: skip
    action = HeuristicMind(work_location="yard").decide(observe(world, "ada", [heard]))
    assert isinstance(action, OfferTrade)
    assert (action.to, action.give_item, action.want_item) == ("cleo", "wood", "food")


def test_prefers_trading_with_friends(agent_factory):
    ada = agent_factory("ada", needs=Needs(satiety=30), inventory={"wood": 4})
    ada.relationships["cleo"] = Relationship(score=30)
    world = make_world(ada, agent_factory("bram"), agent_factory("cleo"))
    mind = HeuristicMind(work_location="yard")
    mind.holders["food"] = {"bram": 0, "cleo": 0}
    action = mind.decide(observe(world, "ada"))
    assert action.to == "cleo"


def test_asks_around_when_nobody_known_has_food(agent_factory):
    world = make_world(
        agent_factory("ada", needs=Needs(satiety=30), inventory={"wood": 4}), agent_factory("bram")
    )
    actions = {
        HeuristicMind(work_location="yard", seed=s).decide(observe(world, "ada")).kind
        for s in range(10)
    }
    # ask the person here; otherwise head for the market (this tiny test town has none: wait)
    assert actions == {"say", "wait"}


def test_generous_agent_feeds_a_hungry_neighbour_once_per_cooldown(agent_factory):
    ada = agent_factory("ada", personality="generous, kind, honest", inventory={"food": 5})
    world = make_world(ada, agent_factory("bram"))
    starving = Event(tick=0, agent_id="bram", kind="status", detail="is starving", location="yard")
    mind = HeuristicMind(work_location="yard")
    first = mind.decide(observe(world, "ada", [starving]))
    assert first.kind == "give" and first.to == "bram"
    again = mind.decide(observe(world, "ada", [starving]))
    assert again.kind != "give"


def test_greedy_agent_does_not_give(agent_factory):
    ada = agent_factory("ada", personality="greedy, proud, cunning", inventory={"food": 5})
    world = make_world(ada, agent_factory("bram"))
    starving = Event(tick=0, agent_id="bram", kind="status", detail="is starving", location="yard")
    assert (
        HeuristicMind(work_location="yard").decide(observe(world, "ada", [starving])).kind != "give"
    )


def test_friends_get_their_offers_accepted(agent_factory):
    ada = agent_factory("ada", personality="greedy", inventory={"water": 2})
    ada.relationships["bram"] = Relationship(score=20)
    world = make_world(ada, agent_factory("bram", inventory={"wood": 1}))
    minds = {
        "ada": HeuristicMind(work_location="yard"),
        "bram": FixedMind(
            OfferTrade(to="ada", give_item="wood", give_qty=1, want_item="water", want_qty=2)
        ),
    }
    Simulation(world, minds).run(2)
    assert world.agents["ada"].count("wood") == 1


def test_sociable_agents_talk_and_share_what_they_have(agent_factory):
    ada = agent_factory("ada", personality="talkative, cheerful, curious", inventory={"wood": 5})
    world = make_world(ada, agent_factory("bram", location="yard"))
    said = [
        HeuristicMind(work_location="yard", seed=s).decide(observe(world, "ada")) for s in range(40)
    ]
    messages = [a.message for a in said if isinstance(a, Say)]
    assert messages
    assert all(m == "I have 5 wood to trade." for m in messages)


def run_town(seed, agents=15, ticks=144):
    world = generate_town(agents, seed)
    sim = Simulation(world, scripted_minds(world, seed), seed=seed)
    sim.run(ticks)
    return world, sim.events


def test_social_and_economic_patterns_emerge():
    """Nothing pairs agents up, yet trade networks and friendships form."""
    world, events = run_town(seed=2)
    m = compute_metrics(world, events)
    assert m.trades >= 10 and m.trading_pairs >= 5
    assert m.repeat_partnerships >= 1  # some pairs keep coming back to each other
    assert m.gifts > 0 and m.messages > 50
    assert m.mean_relationship > 0
    assert m.strongest_bonds[0][2] > 30  # strong friendships formed
    assert m.starvation_events < len(world.agents)  # most never starve


def test_different_populations_develop_different_economies():
    gifts_vs_trades = set()
    for seed in (1, 4):
        world, events = run_town(seed)
        m = compute_metrics(world, events)
        gifts_vs_trades.add(m.gifts > m.trades)
    assert gifts_vs_trades == {True, False}  # one town leans on gifts, another on barter


def test_daily_breakdown_tracks_weather():
    world, events = run_town(seed=2, ticks=96)
    days = daily_breakdown(events, world.ticks_per_day)
    assert [d.day for d in days] == [0, 1, 2, 3]
    assert all(
        d.weather in {"normal", "drought", "bumper_harvest", "cold_snap", "storm"} for d in days
    )
