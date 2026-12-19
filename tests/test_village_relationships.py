"""Spec milestone 3: directional trust, affinity and respect from actual events (spec §8)."""

from test_village import Scripted, engine_with
from test_village_social import WOOD_FOR_FOOD, events_of, side_by_side

from civilization.village.actions import (
    AcceptTrade,
    CancelTrade,
    CounterTrade,
    Decision,
    GiveGift,
    ProposeTrade,
    RejectTrade,
    Wait,
)
from civilization.village.model import Items
from civilization.village.prompts import turn_prompt
from civilization.village.relationships import Relationship, label

GIFT = GiveGift(recipient_id="arthur", items=Items(food=2))


def traded():
    """Arthur (lumberjack) gives 1 wood for 2 of Emma's (farmer) food."""
    e = engine_with(
        arthur=Scripted(WOOD_FOR_FOOD), emma=Scripted(Wait(), AcceptTrade(offer_id="offer-1"))
    )
    side_by_side(e)
    e.run(2)
    assert events_of(e, "trade_accepted")
    return e


def test_gift_raises_recipient_affinity_toward_giver_only():
    e = engine_with(emma=Scripted(GIFT))
    side_by_side(e)
    e.step()
    book = e.relationships
    gift = events_of(e, "gift_given")[0]
    assert gift.data == {"food": 2}
    assert book.get("arthur", "emma").affinity == 10
    assert book.get("arthur", "emma").history[0].event_id == gift.id
    assert book.get("emma", "arthur").affinity == 0
    assert book.toward("oliver") == {}
    assert book.get("oliver", "emma") == Relationship()


def test_completed_trade_raises_trust_both_ways():
    book = traded().relationships
    assert book.get("emma", "arthur").trust == 3
    assert book.get("arthur", "emma").trust == 3


def test_respect_for_goods_of_their_own_making():
    book = traded().relationships
    assert book.get("emma", "arthur").respect == 2  # Arthur gave wood, a lumberjack's product
    assert book.get("arthur", "emma").respect == 2  # Emma gave food, a farmer's product


def test_no_respect_for_goods_someone_did_not_make():
    swap = ProposeTrade(recipient_id="emma", gives=Items(food=1), requests=Items(food=1))
    e = engine_with(arthur=Scripted(swap), emma=Scripted(Wait(), AcceptTrade(offer_id="offer-1")))
    e.village.citizens["arthur"].inventory["food"] = 3
    side_by_side(e)
    e.run(2)
    assert e.relationships.get("emma", "arthur").respect == 0  # food isn't Arthur's product
    assert e.relationships.get("arthur", "emma").respect == 2


def test_refusal_counter_expiry_and_cancel_change_nothing():
    counter = CounterTrade(offer_id="offer-1", gives=Items(food=1), requests=Items(wood=1))
    e = engine_with(
        arthur=Scripted(WOOD_FOR_FOOD, Wait(), RejectTrade(offer_id="offer-2"), WOOD_FOR_FOOD),
        emma=Scripted(Wait(), counter),
    )
    side_by_side(e)
    e.run(4)
    cancel = CancelTrade(offer_id="offer-3")
    e.policies["arthur"].queue.append(Decision(action=cancel))
    e.run(1)
    other = ProposeTrade(recipient_id="oliver", gives=Items(wood=1), requests=Items(tools=1))
    e.policies["arthur"].queue.append(Decision(action=other))
    e.run(e.village.rules.ticks_per_day + 2)  # oliver never answers: it expires
    kinds = {ev.type for ev in e.events}
    assert {"trade_countered", "trade_rejected", "trade_cancelled", "trade_expired"} <= kinds
    assert e.relationships.edges == {}


def test_replaying_an_event_applies_nothing():
    e = engine_with(emma=Scripted(GIFT))
    side_by_side(e)
    e.step()
    gift = events_of(e, "gift_given")[0]
    assert e.relationships.apply_event(gift, e.village) == []
    assert e.relationships.get("arthur", "emma").affinity == 10
    assert len(e.relationships.get("arthur", "emma").history) == 1


def test_scores_are_clamped():
    gifts = [GiveGift(recipient_id="arthur", items=Items(food=1))] * 11
    e = engine_with(emma=Scripted(*gifts))
    e.village.citizens["emma"].inventory["food"] = 20
    side_by_side(e)
    e.run(11)
    assert len(events_of(e, "gift_given")) == 11
    assert e.relationships.get("arthur", "emma").affinity == 100


def test_labels_are_derived_from_scores():
    assert label(Relationship()) == "stranger"
    assert label(Relationship(trust=3, respect=2, history=[])) == "acquaintance"
    assert label(Relationship(trust=12)) == "trusted partner"
    assert label(Relationship(trust=6, affinity=20)) == "friend"
    assert label(Relationship(trust=-10)) == "distrustful"
    assert label(Relationship(affinity=-20)) == "rival"


def test_relationships_reach_the_prompt_and_inspector():
    e = traded()
    obs = e.observe("emma")
    assert obs.relationships["arthur"].trust == 3
    assert "Arthur: trust 3, affinity 0, respect 2" in turn_prompt(obs)
    details = e.citizen_details("emma")["relationships"]["arthur"]
    assert details["toward"]["label"] == "acquaintance"
    assert details["from"]["trust"] == 3
    assert details["toward"]["history"][0]["reason"]


def test_trade_credit_uses_job_at_exchange_even_after_retraining():
    from civilization.village.relationships import RelationshipBook

    e = traded()
    event = events_of(e, "trade_accepted")[0]
    e.village.citizens["emma"].occupation = "toolmaker"
    assert not e.relationships.apply_event(event, e.village)
    rebuilt = RelationshipBook()
    rebuilt.apply_event(event, e.village)
    assert rebuilt.get("arthur", "emma").respect == 2
