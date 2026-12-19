"""Rules version 4: reports, accusations, responses and rulings (telling and complaining)."""

import pytest

from civilization.village import contracts
from civilization.village.actions import Decision, Deliver, Wait
from civilization.village.branches import strip_newer_fields
from civilization.village.dilemmas import scripted_answer
from civilization.village.engine import VillageEngine
from civilization.village.groups import set_membership
from civilization.village.memory import PUBLIC
from civilization.village.model import Contract, Items, Message, load_village
from civilization.village.policy import RoutinePolicy
from civilization.village.relationships import Relationship

FAR = 30


class Fixed:
    """Waits; answers each dilemma kind it was given with that option, others by script.
    Keeps every dilemma it was shown."""

    def __init__(self, **answers):
        self.answers = answers
        self.seen = []

    def decide(self, obs):
        return Decision(action=Wait(duration=1))

    def answer(self, d):
        self.seen.append(d)
        choice = self.answers.get(d.kind)
        if choice is None:
            return scripted_answer(d), "scripted"
        assert choice in d.option_ids(), (d.kind, d.option_ids())
        return choice, "test"


def village(thief="oliver", **policies):
    """Ten villagers, all far away and fed except `thief`, hungry and empty-handed at
    Emma's store (home_emma, holding 5 food). The thief takes food when asked."""
    v = load_village("ten_citizens")
    policies.setdefault(thief, Fixed(theft="take"))
    e = VillageEngine(v, {cid: policies.get(cid, Fixed()) for cid in v.citizens})
    e.rules_version = 4
    door = v.buildings["home_emma"].door
    for cid, c in v.citizens.items():
        c.x, c.y = door if cid == thief else (door[0] + FAR, door[1])
        c.needs.hunger, c.inventory["food"] = (80, 0) if cid == thief else (0, 5)
    v.citizens[thief].drawn_today = 1  # a member has used up today's ration
    v.groups["emma_table"].store_food = 5
    return e


def put(e, cid, dx, dy=0):
    door = e.village.buildings["home_emma"].door
    c = e.village.citizens[cid]
    c.x, c.y = door[0] + dx, door[1] + dy
    return c


def of_type(e, kind):
    return [ev for ev in e.events if ev.type == kind]


def seen(policy, kind):
    return [d for d in policy.seen if d.kind == kind]


def weights(d):
    return {o.id: o.weight for o in d.options}


# --- reports -------------------------------------------------------------------------


def test_witness_report_reaches_leader_as_reported_statement():
    arthur = Fixed(report="tell_leader")
    e = village(arthur=arthur)
    w = put(e, "arthur", 1, 1)  # beside the door: saw the act
    w.traits.fairness, w.traits.loyalty, w.traits.risk_tolerance = 0.6, 0.5, 0.3
    e.relationships.edges["arthur->emma"] = Relationship(trust=10)
    e.relationships.edges["arthur->oliver"] = Relationship(affinity=20)
    e.run(4)
    (stolen,) = of_type(e, "food_stolen")
    (d,) = seen(arthur, "report")
    assert d.option_ids() == ["tell_leader", "stay_silent", "confront"]
    assert (d.subject, d.group, d.about_event, d.amount) == ("oliver", "emma_table", stolen.id, 1)
    assert weights(d)["tell_leader"] == pytest.approx(0.6 + 10 / 50 - 0.5 * 20 / 100)
    assert weights(d)["stay_silent"] == pytest.approx(0.5 * 20 / 50 + (1 - 0.3))
    assert weights(d)["confront"] == pytest.approx(0.3)
    (msg,) = [m for m in e.village.messages if m.report]
    assert (msg.sender, msg.recipient) == ("arthur", "emma")
    assert msg.report == {
        "kind": "report",
        "thief": "oliver",
        "group": "emma_table",
        "food": 1,
        "event": stolen.id,
    }
    (heard,) = [m for m in e.memory.of("emma") if m.details.get("evidence") == "reported"]
    assert heard.provenance == "reported_statement"
    assert heard.details["source"] == "arthur" and heard.details["thief"] == "oliver"
    assert heard.details["group"] == "emma_table" and heard.details["food"] == 1
    assert "Oliver" in heard.content and "theft" in heard.tags
    # emma was far away: she knows only what she was told
    assert not [m for m in e.memory.of("emma") if stolen.id in m.source_event_ids]


def test_silent_witness_sends_nothing_and_confronting_tells_the_thief():
    e = village(arthur=Fixed(report="stay_silent"))
    put(e, "arthur", 1, 1)
    e.run(4)
    assert not [m for m in e.village.messages if m.report]
    assert not of_type(e, "accused")
    e = village(arthur=Fixed(report="confront"))
    put(e, "arthur", 1, 1)
    e.run(4)
    (msg,) = [m for m in e.village.messages if m.report]
    assert (msg.sender, msg.recipient, msg.report["kind"]) == ("arthur", "oliver", "confront")
    (told,) = [m for m in e.memory.of("oliver") if "confronted_by" in m.details]
    assert told.details["confronted_by"] == "arthur"
    assert told.provenance == "reported_statement"
    assert not of_type(e, "accused")  # the leader still knows nothing


# --- accusation and response ------------------------------------------------------------


def test_report_leads_to_accusation_and_response():
    oliver = Fixed(theft="take", response="deny")
    emma = Fixed(ruling="bar")
    e = village(oliver=oliver, emma=emma, arthur=Fixed(report="tell_leader"))
    put(e, "arthur", 1, 1)
    e.village.citizens["oliver"].traits.honesty = 0.3
    e.relationships.edges["emma->arthur"] = Relationship(trust=6)  # a trusted witness
    e.run(8)
    (accused,) = of_type(e, "accused")
    assert (accused.actor, accused.target) == ("emma", "oliver")
    assert accused.data == {"group": "emma_table", "food": 1, "evidence": "report"}
    (resp,) = seen(oliver, "response")
    assert resp.option_ids() == ["admit", "deny"]
    assert weights(resp) == pytest.approx({"admit": 0.3, "deny": 0.7})
    (denied,) = of_type(e, "denied")
    assert (denied.actor, denied.target) == ("oliver", "emma")
    assert denied.data["lie"] == 1 and denied.data["trusted_witness"] == 1
    drop = [c for c in e.relationships.get("emma", "oliver").history if c.event_id == denied.id]
    assert [(c.dimension, c.delta) for c in drop] == [("trust", -5)]
    (ruling,) = seen(emma, "ruling")
    assert ruling.option_ids() == ["no_action", "repay", "bar"]  # an outsider who denied
    assert (ruling.subject, ruling.group, ruling.amount) == ("oliver", "emma_table", 1)
    order = [ev.type for ev in e.events]
    stolen, told = order.index("food_stolen"), order.index("message_delivered")
    assert stolen < told < order.index("accused") < order.index("denied")
    assert order.index("denied") < order.index("ruling_announced")
    assert e.village.groups["emma_table"].history == [
        accused.id,
        of_type(e, "ruling_announced")[0].id,
    ]


def test_confronted_thief_weighs_admission_more():
    oliver = Fixed(theft="take", response="admit")
    e = village(oliver=oliver, arthur=Fixed(report="confront"), nora=Fixed(report="tell_leader"))
    put(e, "arthur", 1, 1)
    put(e, "nora", 1, 0)
    e.village.citizens["oliver"].traits.honesty = 0.3
    e.run(8)
    (resp,) = seen(oliver, "response")
    assert weights(resp)["admit"] == pytest.approx(0.8)
    (admitted,) = of_type(e, "admitted")
    assert (admitted.actor, admitted.target) == ("oliver", "emma")


def test_motive_only_suspicion_from_refused_help():
    emma = Fixed(ruling="forgive")
    e = village(oliver=Fixed(theft="take", response="admit"), emma=emma)
    e._log("help_refused", "emma", "Emma refused to help Oliver.", target="oliver", food=1)
    e.step()  # nobody sees the theft
    assert of_type(e, "food_stolen") and not of_type(e, "accused")
    put(e, "emma", 0)  # back at her store: she finds food missing
    e.run(4)
    (accused,) = of_type(e, "accused")
    assert accused.target == "oliver" and accused.data["evidence"] == "motive"
    (ruling,) = seen(emma, "ruling")
    assert ruling.option_ids() == ["forgive", "repay", "bar"]  # admitted: forgiving is open
    w = weights(ruling)
    assert w["forgive"] > w["repay"] and w["forgive"] > w["bar"]  # suspicion alone is weak
    (announced,) = of_type(e, "ruling_announced")
    assert announced.data == {"ruling": "forgive", "group": "emma_table"}


def test_refusal_older_than_two_days_gives_no_suspect():
    e = village()
    e._log("help_refused", "emma", "Emma refused to help Oliver.", target="oliver", food=1)
    e.village.tick += 2 * e.village.rules.ticks_per_day + 1
    e.step()
    put(e, "emma", 0)
    e.run(3)
    assert of_type(e, "food_missing_noticed") and not of_type(e, "accused")


def test_leader_who_saw_the_theft_accuses_directly():
    e = village(oliver=Fixed(theft="take", response="admit"))
    put(e, "emma", 1, 1)
    e.run(4)
    (accused,) = of_type(e, "accused")
    assert (accused.actor, accused.target, accused.data["evidence"]) == ("emma", "oliver", "seen")
    assert not [m for m in e.village.messages if m.report]  # no report dilemma for her


def test_leader_never_rules_on_self():
    e = village(arthur=Fixed(report="tell_leader"))
    group = e.village.groups["emma_table"]
    set_membership(e.village, "oliver", "emma_table")
    group.leader = "oliver"  # the thief leads the group he stole from
    put(e, "arthur", 1, 1)
    e.run(8)
    (unheard,) = of_type(e, "complaint_unheard")
    assert (unheard.actor, unheard.target) == ("oliver", "arthur")
    assert unheard.data["group"] == "emma_table"
    assert not of_type(e, "accused") and not of_type(e, "ruling_announced")
    assert not [a for a in e.answers if a["kind"] in ("response", "ruling")]
    e.run(3)
    assert len(of_type(e, "complaint_unheard")) == 1  # once per theft


# --- consequences ----------------------------------------------------------------------


def _ruled(ruling, thief="oliver", response="admit"):
    policies = {thief: Fixed(theft="take", response=response), "emma": Fixed(ruling=ruling)}
    witness = "henry" if thief == "arthur" else "arthur"
    policies[witness] = Fixed(report="tell_leader")
    policies["sophie"] = Fixed(recruit="ignore")  # a rival's invitation is not under test here
    e = village(thief=thief, **policies)
    put(e, witness, 1, 1)
    e.run(8)
    (announced,) = of_type(e, "ruling_announced")
    assert announced.data["ruling"] == ruling
    return e, announced


def test_repay_creates_contract_into_store():
    e, announced = _ruled("repay")
    tpd = e.village.rules.ticks_per_day
    (k,) = e.village.contracts.values()
    assert (k.proposer, k.recipient, k.status, k.store) == (
        "oliver",
        "emma",
        "active",
        "emma_table",
    )
    assert k.delivery == Items(food=1) and k.advance.total() == 0
    assert k.due_tick == announced.tick + 2 * tpd
    oliver, emma = e.village.citizens["oliver"], e.village.citizens["emma"]
    group = e.village.groups["emma_table"]
    assert oliver.count("food") == 1  # still holds what he took
    obs = e.observe("oliver")
    assert RoutinePolicy().decide(obs).action == Deliver(contract_id=k.id)
    put(e, "oliver", 2, 0)
    assert e.validate(oliver, Deliver(contract_id=k.id)) is not None  # not at the store
    move = RoutinePolicy().decide(e.observe("oliver")).action
    assert move.type == "move_to" and move.destination_id == "home_emma"
    put(e, "oliver", 0)
    store, emma_food = group.store_food, emma.count("food")
    assert e.validate(oliver, Deliver(contract_id=k.id)) is None
    e._apply(oliver, Deliver(contract_id=k.id), "Repaying the store.")
    assert group.store_food == store + 1 and emma.count("food") == emma_food
    assert oliver.count("food") == 0 and k.status == "kept"
    kept = of_type(e, "contract_kept")[-1]
    gain = [c for c in e.relationships.get("emma", "oliver").history if c.event_id == kept.id]
    assert [(c.dimension, c.delta) for c in gain] == [("trust", e.village.rules.trade_trust)]


def test_broken_repayment_lowers_the_leaders_trust():
    e, _ = _ruled("repay")
    (k,) = e.village.contracts.values()
    e.village.tick = k.due_tick
    contracts.settle_due(e)
    assert k.status == "broken"
    broken = of_type(e, "contract_broken")[-1]
    loss = [c for c in e.relationships.get("emma", "oliver").history if c.event_id == broken.id]
    assert [(c.dimension, c.delta) for c in loss] == [
        ("trust", e.village.rules.broken_promise_trust)
    ]


def test_bar_and_expel_apply():
    tpd = load_village("ten_citizens").rules.ticks_per_day
    e, announced = _ruled("bar", thief="arthur")
    group = e.village.groups["emma_table"]
    assert group.barred["arthur"] == announced.tick + 3 * tpd
    assert "arthur" in group.members
    assert _trust_change(e, "arthur", "emma", announced) == -3

    e, announced = _ruled("expel", thief="arthur")
    group = e.village.groups["emma_table"]
    assert "arthur" not in group.members and e.village.citizens["arthur"].group is None
    assert _trust_change(e, "arthur", "emma", announced) == -3
    (ruling,) = seen(e.policies["emma"], "ruling")
    assert ruling.option_ids() == ["forgive", "repay", "bar", "expel"]  # a member

    e, announced = _ruled("forgive", thief="arthur")
    assert _trust_change(e, "arthur", "emma", announced) == 3
    assert "arthur" in e.village.groups["emma_table"].members


def _trust_change(e, source, target, event):
    changes = e.relationships.get(source, target).history
    return sum(c.delta for c in changes if c.event_id == event.id and c.dimension == "trust")


def test_set_membership_updates_both_sides():
    v = load_village("ten_citizens")
    set_membership(v, "arthur", "sophie_hearth")
    assert v.citizens["arthur"].group == "sophie_hearth"
    assert "arthur" in v.groups["sophie_hearth"].members
    assert "arthur" not in v.groups["emma_table"].members
    set_membership(v, "arthur", None)
    assert v.citizens["arthur"].group is None
    assert all("arthur" not in g.members for g in v.groups.values())
    with pytest.raises(ValueError):
        set_membership(v, "arthur", "nowhere")


def test_ruling_is_public_but_theft_stays_hidden():
    assert "ruling_announced" in PUBLIC
    e, announced = _ruled("bar")
    assert (announced.actor, announced.target) == ("emma", "oliver")
    for cid in e.village.citizens:
        mine = [m for m in e.memory.of(cid) if m.details.get("event_type") == "ruling_announced"]
        assert len(mine) == 1, cid
        assert mine[0].provenance == "reported_statement"
        assert mine[0].details["ruling"] == "bar" and mine[0].details["group"] == "emma_table"
    (stolen,) = of_type(e, "food_stolen")
    knows = {
        cid
        for cid in e.village.citizens
        if any(stolen.id in m.source_event_ids for m in e.memory.of(cid))
    }
    assert knows == {"oliver", "arthur"}


def test_new_saved_fields_are_stripped_for_older_rules():
    e = village()
    e.village.messages.append(
        Message(id=1, sender="arthur", recipient="emma", text="hi", sent_tick=0, deliver_tick=1)
    )
    e.village.contracts["deal-1"] = Contract(
        id="deal-1",
        proposer="oliver",
        recipient="emma",
        delivery=Items(food=1),
        advance=Items(),
        created_tick=0,
        due_tick=80,
    )
    state = {"village": e.village.model_dump(mode="json")}
    strip_newer_fields(state, 3)
    assert "report" not in state["village"]["messages"][0]
    assert "store" not in state["village"]["contracts"]["deal-1"]
    state = {"village": e.village.model_dump(mode="json")}
    strip_newer_fields(state, 4)
    assert "report" in state["village"]["messages"][0]
    assert "store" in state["village"]["contracts"]["deal-1"]


def test_case_is_pinned_at_accusation_when_a_report_arrives_late():
    henry, emma = Fixed(response="deny"), Fixed(ruling="no_action")
    e = village(arthur=Fixed(report="tell_leader"), henry=henry, emma=emma)
    put(e, "arthur", 1, 1)  # sees Oliver take the food
    e.relationships.edges["emma->arthur"] = Relationship(trust=10)  # a trusted witness
    e._log("help_refused", "emma", "Emma refused to help Henry.", target="henry", food=1)
    h = e.village.citizens["henry"]
    h.activity.type, h.activity.remaining_ticks = "resting", 6  # answers late
    e.step()  # the theft; Arthur's report is not delivered yet
    put(e, "emma", 0)
    e.step()  # Emma finds food missing and suspects Henry before the report lands
    (accused,) = of_type(e, "accused")
    assert (accused.target, accused.data["evidence"]) == ("henry", "motive")
    e.run(10)
    reported = [m for m in e.memory.of("emma") if m.details.get("evidence") == "reported"]
    assert reported and reported[0].details["thief"] == "oliver"  # it did arrive
    assert reported[0].created_tick < of_type(e, "denied")[0].tick
    (denied,) = of_type(e, "denied")
    assert denied.actor == "henry"
    assert denied.data["lie"] == 0 and denied.data["trusted_witness"] == 0
    assert not [c for c in e.relationships.get("emma", "henry").history if c.event_id == denied.id]
    (ruling,) = seen(emma, "ruling")
    assert ruling.subject == "henry"
    assert not any("Arthur" in line for line in ruling.context)
    assert any("refused" in line for line in ruling.context)
    w = weights(ruling)
    assert w["no_action"] > w["repay"] and w["no_action"] > w["bar"]  # still weak evidence


def test_missing_food_is_noticed_before_the_accusation_it_leads_to():
    """A leader told of a theft before visiting the store learns that the food is gone
    first, and does not notice the same loss again later."""
    e = village(emma=Fixed(ruling="bar"), arthur=Fixed(report="tell_leader"))
    put(e, "arthur", 1, 1)
    e.run(8)
    order = [ev.type for ev in e.events]
    assert order.index("food_missing_noticed") < order.index("accused")
    (noticed,) = of_type(e, "food_missing_noticed")
    assert noticed.actor == "emma" and noticed.data["group"] == "emma_table"
    assert e.village.groups["emma_table"].unseen_losses == []
    put(e, "emma", 0)  # back at the store door: nothing new to notice
    e.step()
    assert len(of_type(e, "food_missing_noticed")) == 1


# --- the accused's own knowledge (ruling 19) -----------------------------------------


def _motive_case(suspect, honesty, **policies):
    """Oliver takes food unseen; Emma, who refused `suspect` help, finds it missing."""
    accused = policies.setdefault(suspect, Fixed(theft="take"))
    e = village(**policies)
    e.village.citizens[suspect].traits.honesty = honesty
    e._log("help_refused", "emma", "Emma refused to help.", target=suspect, food=1)
    e.step()  # nobody sees the theft
    put(e, "emma", 0)
    e.run(4)
    (accused_ev,) = of_type(e, "accused")
    assert (accused_ev.target, accused_ev.data["evidence"]) == (suspect, "motive")
    (resp,) = seen(accused, "response")
    return e, resp


def test_innocent_accused_denies_honestly():
    from civilization.village.justice import FLOOR

    e, resp = _motive_case("arthur", 0.9, emma=Fixed(ruling="no_action"))
    assert weights(resp) == {"admit": FLOOR, "deny": 1}
    assert any("did not take" in line for line in resp.context)
    (denied,) = of_type(e, "denied")
    assert denied.actor == "arthur" and denied.data["lie"] == 0
    assert not of_type(e, "admitted")


def test_guilty_accused_still_follows_honesty():
    e, resp = _motive_case("oliver", 0.9)
    w = weights(resp)
    assert w["admit"] == pytest.approx(0.9) and w["deny"] == pytest.approx(0.1)
    assert any("You took" in line for line in resp.context)


def test_repayment_to_a_dissolved_store_goes_to_the_leader():
    """Ruling 22: once the group is gone, the food owed goes to the one it was owed to."""
    e, _ = _ruled("repay")
    (k,) = e.village.contracts.values()
    del e.village.groups["emma_table"]
    oliver, emma = e.village.citizens["oliver"], e.village.citizens["emma"]
    put(e, "oliver", 0)
    put(e, "emma", 1)
    emma_food = emma.count("food")
    assert RoutinePolicy().decide(e.observe("oliver")).action == Deliver(contract_id=k.id)
    assert e.validate(oliver, Deliver(contract_id=k.id)) is None
    e._apply(oliver, Deliver(contract_id=k.id), "Repaying Emma.")
    assert k.status == "kept" and emma.count("food") == emma_food + 1
    assert oliver.count("food") == 0
