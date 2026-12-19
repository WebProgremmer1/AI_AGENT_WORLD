"""Future delivery is voluntary, local and recorded once."""

import json

import pytest
from test_village import Scripted, engine_with, place

from civilization.village.actions import AnswerContract, Decision, Deliver, ProposeContract, Wait
from civilization.village.model import Items
from civilization.village.orchestrator import triggers
from civilization.village.prompts import turn_prompt
from civilization.village.saves import engine_state, restore_engine

ACCEPT = AnswerContract(contract_id="deal-1", accept=True)
DELIVER = Deliver(contract_id="deal-1")


def offer(**overrides):
    fields = dict(recipient_id="arthur", delivery=Items(food=2), advance=Items(wood=1), due_tick=4)
    return ProposeContract(**(fields | overrides))


def setup_deal(answer=ACCEPT, **terms):
    e = engine_with(emma=Scripted(offer(**terms)), arthur=Scripted(Wait(), answer))
    place(e, "emma", "market")
    place(e, "arthur", "market")
    e.step()
    return e


def test_terms_visible_next_tick_to_parties_only():
    e = setup_deal()
    before = e.observe("arthur")
    assert not before.contracts
    e.village.tick += 1
    obs = e.observe("arthur")
    assert "deal-1" in turn_prompt(obs) and "2 food" in turn_prompt(obs)
    assert "your agreements changed" in triggers(before, Decision(action=Wait()), obs)
    assert not e.observe("oliver").contracts
    obs.contracts[0].delivery.food = 99
    assert e.village.contracts["deal-1"].delivery.food == 2


def test_advance_then_last_tick_delivery_survives_save():
    e = setup_deal()
    e.step()
    fresh = engine_with(emma=Scripted(Wait(), DELIVER))
    restore_engine(fresh, json.loads(json.dumps(engine_state(e))))
    a, b = (fresh.village.citizens[i] for i in ("emma", "arthur"))
    assert (a.count("wood"), b.count("wood")) == (1, 0)
    assert fresh.validate(b, ACCEPT)
    assert fresh.validate(b, DELIVER)
    fresh.run(2)
    k = fresh.village.contracts["deal-1"]
    assert k.status == "kept" and k.accepted_tick == 2
    assert (a.count("food"), b.count("food")) == (1, 5)
    assert fresh.validate(a, DELIVER)
    assert fresh.relationships.get("arthur", "emma").trust == 3
    assert fresh.relationships.get("emma", "arthur").trust == 0
    assert fresh.events[k.outcome_event - 1].type == "contract_kept"


def test_broken_only_once_injured_party_only():
    e = setup_deal()
    e.step()
    a = place(e, "emma", "farm")
    assert e.validate(a, DELIVER)
    a = place(e, "emma", "market")
    a.inventory["food"] = 0
    assert e.validate(a, DELIVER)
    e.run(6)
    k = e.village.contracts["deal-1"]
    assert k.status == "broken"
    assert sum(x.type == "contract_broken" for x in e.events) == 1
    assert not e.relationships.apply_event(e.events[k.outcome_event - 1], e.village)
    assert e.relationships.get("arthur", "emma").trust == -12
    assert e.relationships.get("emma", "arthur").trust == 0


@pytest.mark.parametrize(
    "answer,status",
    [(Wait(), "expired"), (AnswerContract(contract_id="deal-1", accept=False), "declined")],
)
def test_non_acceptance_is_not_debt(answer, status):
    e = setup_deal(answer)
    e.run(5)
    assert e.village.contracts["deal-1"].status == status
    assert e.village.citizens["arthur"].count("wood") == 1
    assert not e.relationships.edges


def test_revalidate_advance_and_identity():
    e = setup_deal()
    b = place(e, "arthur", "forest")
    e.step()
    assert e.validate(b, ACCEPT)
    assert e.validate(e.village.citizens["oliver"], ACCEPT)
    b = place(e, "arthur", "market")
    b.inventory["wood"] = 0
    assert e.validate(b, ACCEPT)
    assert e.village.contracts["deal-1"].status == "pending"
    assert e.village.citizens["emma"].count("wood") == 0


def test_free_promise_can_be_accepted_remotely():
    e = setup_deal(advance=Items())
    place(e, "arthur", "forest")
    e.step()
    assert e.village.contracts["deal-1"].status == "active"


@pytest.mark.parametrize(
    "bad",
    [
        dict(recipient_id="emma"),
        dict(recipient_id="nobody"),
        dict(delivery=Items()),
        dict(advance=Items(wood=99)),
        dict(due_tick=2),
        dict(due_tick=9999),
    ],
)
def test_invalid_proposals_are_atomic(bad):
    e = engine_with(emma=Scripted(offer(**bad)))
    e.step()
    assert not e.village.contracts
