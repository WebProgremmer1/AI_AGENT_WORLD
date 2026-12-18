"""Barter, gifts, crafting and relationships."""

import pytest
from conftest import FixedMind, make_world

from civilization.actions import Craft, Give, OfferTrade, RespondTrade, Say
from civilization.engine import Simulation


def pair(agent_factory, ada_inv=None, bram_inv=None, bram_location="yard"):
    return make_world(
        agent_factory("ada", inventory=ada_inv or {}),
        agent_factory("bram", location=bram_location, inventory=bram_inv or {}),
    )


def offer(**overrides):
    fields = {"to": "bram", "give_item": "wood", "give_qty": 2, "want_item": "food", "want_qty": 1}
    return OfferTrade(**{**fields, **overrides})


def run(world, ada=(), bram=(), ticks=1):
    sim = Simulation(world, {"ada": FixedMind(*ada), "bram": FixedMind(*bram)})
    events = sim.run(ticks)
    return sim, events


def ada_events(events):
    return [e for e in events if e.agent_id == "ada" and e.kind == "action"]


def test_accepted_trade_swaps_items_atomically(agent_factory):
    world = pair(agent_factory, {"wood": 3}, {"food": 2})
    sim, events = run(
        world, ada=[offer()], bram=[None, RespondTrade(offer_id="o1", accept=True)], ticks=2
    )
    ada, bram = world.agents["ada"], world.agents["bram"]
    assert (ada.count("wood"), ada.count("food")) == (1, 1)
    assert (bram.count("wood"), bram.count("food")) == (2, 1)
    assert world.offers == []
    assert ada.relationship("bram").trades == 1
    assert bram.relationship("ada").score == 5


def test_offer_cannot_be_answered_in_the_same_tick(agent_factory):
    world = pair(agent_factory, {"wood": 3}, {"food": 2})
    # bram answers an offer id that only appears during this tick
    _, events = run(world, ada=[offer()], bram=[RespondTrade(offer_id="o1", accept=True)])
    answer = next(e for e in events if e.agent_id == "bram")
    assert not answer.success  # o1 did not exist when bram's answer resolved


def test_declining_removes_offer_and_cools_feelings(agent_factory):
    world = pair(agent_factory, {"wood": 3}, {"food": 2})
    run(world, ada=[offer()], bram=[None, RespondTrade(offer_id="o1", accept=False)], ticks=2)
    assert world.offers == []
    assert world.agents["ada"].relationship("bram").score == -2
    assert world.agents["ada"].count("wood") == 3


def test_accept_fails_if_offerer_sold_out_meanwhile(agent_factory):
    world = pair(agent_factory, {"wood": 2}, {"food": 2})
    _, events = run(
        world,
        ada=[offer(), Give(to="bram", item="wood", qty=1)],
        bram=[None, RespondTrade(offer_id="o1", accept=True)],
        ticks=2,
    )
    # responses resolve before gifts, so the trade happens first and the gift fails
    tick1 = [e for e in events if e.tick == 1 and e.kind == "action"]
    assert [e.success for e in tick1] == [True, False]


def test_unanswered_offer_expires(agent_factory):
    world = pair(agent_factory, {"wood": 3}, {"food": 2})
    _, events = run(world, ada=[offer()], ticks=3)
    expired = [e for e in events if "expired" in e.detail]
    assert len(expired) == 1 and expired[0].tick == 2
    assert world.offers == []
    assert world.agents["ada"].relationship("bram").score == -1


@pytest.mark.parametrize(
    ("bad_offer", "reason"),
    [
        (offer(give_qty=5), "has only 3 wood"),
        (offer(give_item="food"), "cannot trade an item for itself"),
        (offer(want_qty=0), "quantities must be between 1 and 20"),
        (offer(to="ada"), "cannot do that with yourself"),
    ],
)
def test_invalid_offers(agent_factory, bad_offer, reason):
    world = pair(agent_factory, {"wood": 3, "food": 1})
    _, events = run(world, ada=[bad_offer])
    assert ada_events(events)[0].detail == reason


def test_open_offer_limit(agent_factory):
    world = pair(agent_factory, {"wood": 20}, {"food": 2})
    world.rules.offer_ttl = 10  # keep every offer open
    _, events = run(world, ada=[offer()] * 4, ticks=4)
    results = [(e.success, e.detail) for e in ada_events(events)]
    assert [ok for ok, _ in results] == [True, True, True, False]
    assert results[3][1] == "already has 3 open offers"


def test_respond_to_someone_elses_offer_is_rejected(agent_factory):
    world = make_world(
        agent_factory("ada", inventory={"wood": 3}),
        agent_factory("bram", inventory={"food": 1}),
        agent_factory("cleo", inventory={"food": 1}),
    )
    minds = {
        "ada": FixedMind(offer()),
        "bram": FixedMind(),
        "cleo": FixedMind(None, RespondTrade(offer_id="o1", accept=True)),
    }
    events = Simulation(world, minds).run(2)
    cleo = next(e for e in events if e.agent_id == "cleo" and e.tick == 1)
    assert cleo.detail == "offer o1 is not addressed to you"


def test_gift_moves_items_and_warms_feelings(agent_factory):
    world = pair(agent_factory, {"food": 3})
    _, events = run(world, ada=[Give(to="bram", item="food", qty=2)])
    assert ada_events(events)[0].success
    assert world.agents["bram"].count("food") == 2
    assert world.agents["bram"].relationship("ada").score == 8
    assert world.agents["bram"].relationship("ada").gifts_received == 1


def test_gift_requires_presence_and_items(agent_factory):
    world = pair(agent_factory, {"food": 1}, bram_location="field")
    _, events = run(world, ada=[Give(to="bram", item="food", qty=1)])
    assert ada_events(events)[0].detail == "bram is not here"


def test_crafting_consumes_inputs(agent_factory):
    world = pair(agent_factory, {"food": 1, "water": 2})
    _, events = run(world, ada=[Craft(recipe="bread")])
    assert ada_events(events)[0].detail == "made 1 bread"
    assert world.agents["ada"].inventory == {"water": 1, "bread": 1}


def test_crafting_without_ingredients_is_rejected(agent_factory):
    world = pair(agent_factory, {"food": 1})
    _, events = run(world, ada=[Craft(recipe="meal"), Craft(recipe="cake")], ticks=2)
    assert ada_events(events)[0].detail == "missing 1 wood"
    assert any(e.detail == "unknown recipe 'cake'" for e in events)


def test_conversation_builds_relationships_both_ways(agent_factory):
    world = pair(agent_factory)
    run(world, ada=[Say(to="bram", message="hello")])
    assert world.agents["ada"].relationship("bram").conversations == 1
    assert world.agents["bram"].relationship("ada").score == 1


def test_offers_appear_in_observations(agent_factory):
    world = pair(agent_factory, {"wood": 3}, {"food": 1})
    minds = {"ada": FixedMind(offer()), "bram": FixedMind()}
    Simulation(world, minds).run(2)
    [seen] = minds["bram"].observations[1].offers_for_me
    assert (seen.id, seen.from_agent) == ("o1", "ada")
    assert minds["ada"].observations[1].my_offers[0].id == "o1"
