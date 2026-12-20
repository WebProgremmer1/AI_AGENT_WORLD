"""Rules version 4: asking for help, the help dilemma, and refusals."""

from test_village import engine_with, place

from civilization.llm.types import ToolCall
from civilization.village.actions import AskForHelp, Decision, Wait
from civilization.village.engine import default_engine
from civilization.village.model import load_village
from civilization.village.policy import RoutinePolicy
from civilization.village.tools import ACTION_TOOL_NAMES, parse_decision


class Answers:
    """A policy that waits and answers every dilemma with a fixed option."""

    def __init__(self, option):
        self.option = option

    def decide(self, obs):
        return Decision(action=Wait(duration=1))

    def answer(self, d):
        if d.kind == "recruit":  # a rival leader's side thought, not what these tests are about
            return "ignore", "test"
        assert self.option in d.option_ids(), d.option_ids()
        return self.option, "test"


def v4(**scripts):
    e = engine_with(**scripts)
    e.rules_version = 4
    return e


def ask(e, asker="arthur", helper="emma", food=2):
    c = e.village.citizens[asker]
    assert e.validate(c, AskForHelp(to=helper, food=food)) is None
    e._apply(c, AskForHelp(to=helper, food=food), "hungry")


def types(e):
    return [ev.type for ev in e.events]


def test_leader_gives_from_store():
    e = v4(emma=Answers("from_store"))
    e.village.groups["emma_table"].store_food = 5
    arthur = e.village.citizens["arthur"]
    before = arthur.count("food")
    ask(e)
    assert "help_requested" in types(e)
    (d,) = e.village.dilemmas
    assert d.kind == "help" and d.citizen == "emma" and d.subject == "arthur"
    assert d.option_ids() == ["from_store", "own_food", "refuse"]
    e.step()
    given = [ev for ev in e.events if ev.type == "help_given"]
    assert len(given) == 1
    assert given[0].actor == "emma" and given[0].target == "arthur"
    assert given[0].data["source"] == "store" and given[0].data["food"] == 2
    assert arthur.count("food") > before
    assert e.village.groups["emma_table"].store_food == 3
    assert e.village.help_requests[0].answered
    rel = e.relationships.get("arthur", "emma")
    assert rel.affinity == e.village.rules.gift_affinity and rel.trust == 2


def test_own_food_gift_comes_from_the_helpers_pocket():
    e = v4(oliver=Answers("own_food"))
    e.village.citizens["oliver"].inventory["food"] = 10
    e.village.citizens["arthur"].inventory["food"] = 0
    ask(e, "arthur", "oliver", 2)
    e.run(2)  # one dilemma is answered per step: the rival invitation thought comes first
    given = [ev for ev in e.events if ev.type == "help_given"]
    assert given[0].data["source"] == "own" and given[0].data["food"] == 2
    assert e.village.citizens["oliver"].count("food") <= 8
    assert e.village.citizens["arthur"].count("food") >= 1


def test_unanswered_request_counts_as_refused():
    e = v4()
    e.village.citizens["emma"].activity.type = "working"  # busy: never reaches the dilemma
    e.village.citizens["emma"].activity.remaining_ticks = 10_000
    ask(e)
    tpd = e.village.rules.ticks_per_day
    e.run(tpd - e.village.tick % tpd)  # first day boundary
    assert "help_refused" not in types(e)
    e.run(tpd)  # second day boundary
    refused = [ev for ev in e.events if ev.type == "help_refused"]
    assert len(refused) == 1 and refused[0].data.get("timeout") == 1
    assert refused[0].actor == "emma" and refused[0].target == "arthur"
    assert e.village.help_requests[0].answered
    assert e.village.dilemmas == []


def test_refusal_is_remembered_by_both():
    e = v4(emma=Answers("refuse"))
    ask(e)
    e.step()
    refused = [ev for ev in e.events if ev.type == "help_refused"]
    assert len(refused) == 1 and "timeout" not in refused[0].data
    for cid in ("arthur", "emma"):
        mems = [m for m in e.memory.of(cid) if m.details.get("event_type") == "help_refused"]
        assert len(mems) == 1 and mems[0].salience == 0.85
    asker = [m for m in e.memory.of("arthur") if m.details.get("event_type") == "help_refused"]
    assert "Emma" in asker[0].content and "refused" in asker[0].content
    assert any(m.details.get("event_type") == "help_requested" for m in e.memory.of("emma"))
    rel = e.relationships.get("arthur", "emma")
    assert rel.affinity == -2 and rel.trust == 0


def test_ask_rejected_before_v4():
    e = engine_with()
    e.rules_version = 3
    arthur = e.village.citizens["arthur"]
    assert "not available" in e.validate(arthur, AskForHelp(to="emma"))


def test_ask_validation():
    e = v4()
    arthur = e.village.citizens["arthur"]
    assert "yourself" in e.validate(arthur, AskForHelp(to="arthur"))
    assert "nobody" in e.validate(arthur, AskForHelp(to="ghost"))
    ask(e)
    assert "already" in e.validate(arthur, AskForHelp(to="oliver"))


def test_store_option_absent_when_store_empty():
    e = v4(emma=Answers("refuse"))
    e.village.groups["emma_table"].store_food = 1  # asked for 2
    ask(e)
    (d,) = e.village.dilemmas
    assert "from_store" not in d.option_ids() and "refuse" in d.option_ids()
    # a helper who leads no group never has it either
    e2 = v4()
    ask(e2, "emma", "arthur", 1)
    assert "from_store" not in e2.village.dilemmas[0].option_ids()


def test_helper_without_means_refuses_at_once():
    e = v4()
    e.village.citizens["oliver"].inventory["food"] = 0
    e.village.groups["oliver_stores"].store_food = 0
    ask(e, "arthur", "oliver", 1)
    assert [d.kind for d in e.village.dilemmas] == [
        "recruit"
    ]  # no help dilemma, only the invite thought
    assert "help_refused" in types(e)


def test_store_emptied_before_answer_gives_nothing():
    e = v4(emma=Answers("from_store"))
    e.village.groups["emma_table"].store_food = 2
    ask(e)
    e.village.groups["emma_table"].store_food = 0
    e.step()
    assert "help_given" not in types(e) and "dilemma_expired" in types(e)
    assert e.village.groups["emma_table"].store_food == 0


def test_scripted_weights_follow_traits_and_keep_every_option_possible():
    e = v4()
    e.village.groups["emma_table"].store_food = 5
    e.village.citizens["emma"].traits.generosity = 0.0
    e.village.citizens["emma"].traits.greed = 1.0
    ask(e)
    (d,) = e.village.dilemmas
    w = {o.id: o.weight for o in d.options}
    assert all(x > 0 for x in w.values())
    assert w["refuse"] > w["own_food"]
    t = e.village.citizens["emma"].traits  # arthur is a member: 1.5x on the store option
    assert w["from_store"] == (t.generosity + t.fairness) * 1.5


def test_ask_for_help_is_an_llm_tool():
    assert "ask_for_help" in ACTION_TOOL_NAMES
    d = parse_decision(
        ToolCall(
            id="1",
            name="ask_for_help",
            arguments={"to": "emma", "food": 2, "current_goal": "", "decision_summary": ""},
        )
    )
    assert d.action == AskForHelp(to="emma", food=2)


def test_scripted_asker_asks_its_leader_first_then_a_friend():
    e = default_engine(load_village("three_citizens"))
    arthur = place(e, "arthur", "market")
    arthur.inventory["food"] = 0
    arthur.needs.hunger = 90
    e.village.groups["emma_table"].store_food = 0
    policy = RoutinePolicy()
    first = policy.decide(e.observe("arthur")).action
    assert first == AskForHelp(to="emma", food=1)
    e._apply(arthur, first, "")
    # one open request at a time: now it does something else
    assert not isinstance(policy.decide(e.observe("arthur")).action, AskForHelp)
    e.village.help_requests[0].answered = True
    e.relationships.edges["arthur->oliver"] = type(e.relationships.get("a", "b"))(affinity=30)
    e._log("help_refused", "emma", "Emma refused to help Arthur.", target="arthur", food=1)
    e.village.tick += e.village.rules.ticks_per_day  # one request a day: ask again tomorrow
    second = policy.decide(e.observe("arthur")).action
    assert second == AskForHelp(to="oliver", food=1)


def test_scripted_villagers_do_not_ask_before_v4():
    e = default_engine(load_village("three_citizens"))
    e.rules_version = 3
    arthur = place(e, "arthur", "market")
    arthur.inventory["food"] = 0
    arthur.needs.hunger = 90
    assert not isinstance(RoutinePolicy().decide(e.observe("arthur")).action, AskForHelp)


def test_old_answered_requests_are_pruned_at_the_day_boundary():
    e = v4(emma=Answers("refuse"))
    ask(e)
    e.step()
    assert e.village.help_requests[0].answered
    tpd = e.village.rules.ticks_per_day
    e.run(tpd)  # one day on: still kept
    assert len(e.village.help_requests) == 1
    e.run(2 * tpd)  # more than two days old: gone
    assert e.village.help_requests == []
    ask(e)  # ids keep counting up
    assert e.village.help_requests[0].id == 2


# --- limits on asking (demo fix: help spam) ----------------------------------------


def test_at_most_one_request_a_day_and_none_to_a_recent_refuser():
    e = v4(emma=Answers("refuse"))
    arthur = e.village.citizens["arthur"]
    ask(e)
    e.step()  # Emma refuses
    assert e.village.help_requests[0].answered
    assert "today" in e.validate(arthur, AskForHelp(to="oliver", food=1))
    tpd = e.village.rules.ticks_per_day
    e.run(tpd - e.village.tick % tpd)  # the next day
    assert e.validate(arthur, AskForHelp(to="oliver", food=1)) is None
    assert "refused" in e.validate(arthur, AskForHelp(to="emma", food=1))
    e.run(2 * tpd)  # more than two days after the refusal
    assert e.validate(arthur, AskForHelp(to="emma", food=1)) is None


def test_scripted_asker_skips_a_recent_refuser_and_asks_once_a_day():
    e = default_engine(load_village("three_citizens"))
    e.rules_version = 4
    arthur = place(e, "arthur", "market")
    arthur.inventory["food"] = 0
    arthur.needs.hunger = 90
    e.village.groups["emma_table"].store_food = 0
    policy = RoutinePolicy()
    e._apply(arthur, policy.decide(e.observe("arthur")).action, "")
    e.village.help_requests[0].answered = True
    e._log("help_refused", "emma", "Emma refused to help Arthur.", target="arthur", food=1)
    # answered, but already asked today
    assert not isinstance(policy.decide(e.observe("arthur")).action, AskForHelp)
    tpd = e.village.rules.ticks_per_day
    e.village.tick += tpd  # the next day: not Emma again, so the friend
    arthur.needs.hunger, arthur.inventory["food"] = 90, 0
    assert policy.decide(e.observe("arthur")).action == AskForHelp(to="oliver", food=1)
