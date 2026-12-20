"""Rules version 4: the theft dilemma, hidden theft events, witnesses and discovery."""

from fastapi.testclient import TestClient
from test_village import engine_with, place

from civilization.village.actions import Decision, Wait
from civilization.village.api import create_village_app
from civilization.village.dilemmas import Dilemma, Option, scripted_answer
from civilization.village.engine import VillageEngine, default_engine
from civilization.village.events import HIDDEN_EVENT_TYPES, Event
from civilization.village.model import HelpRequest, load_village
from civilization.village.policy import RoutinePolicy

FAR = 30  # a tile offset far from everything


class Answers:
    """Waits, and answers every theft or help dilemma with a fixed option (the later
    reports, responses and rulings by script)."""

    def __init__(self, option="take"):
        self.option = option

    def decide(self, obs):
        return Decision(action=Wait(duration=1))

    def answer(self, d):
        if d.kind in ("report", "response", "ruling"):
            return scripted_answer(d), "scripted"
        assert self.option in d.option_ids(), d.option_ids()
        return self.option, "test"


def v4(**scripts):
    e = engine_with(**scripts)
    e.rules_version = 4
    return e


def hungry(e, cid="oliver", at="home_emma"):
    c = place(e, cid, at)
    c.needs.hunger = 80
    c.inventory["food"] = 0
    return c


def types(e):
    return [ev.type for ev in e.events]


def ten_village(**scripts):
    """Ten villagers; everyone but `oliver` starts far away. Emma's store is at home_emma."""
    village = load_village("ten_citizens")
    policies = {cid: scripts.get(cid, Answers("leave")) for cid in village.citizens}
    e = VillageEngine(village, policies)
    e.rules_version = 4
    door = village.buildings["home_emma"].door
    for cid, c in village.citizens.items():
        c.x, c.y = door if cid == "oliver" else (door[0] + FAR, door[1])
        c.needs.hunger, c.inventory["food"] = (80, 0) if cid == "oliver" else (0, 5)
    village.groups["emma_table"].store_food = 5
    return e


def put(e, cid, dx, dy=0):
    door = e.village.buildings["home_emma"].door
    c = e.village.citizens[cid]
    c.x, c.y = door[0] + dx, door[1] + dy
    return c


def memories_of(e, cid, evidence=None):
    return [
        m
        for m in e.memory.of(cid)
        if "evidence" in m.details and evidence in (None, m.details["evidence"])
    ]


# --- the dilemma ---------------------------------------------------------------------


def test_hungry_outsider_at_store_gets_theft_dilemma():
    e = v4(oliver=Answers("leave"))
    e.village.groups["emma_table"].store_food = 5
    oliver = hungry(e)
    e._advance(oliver)
    (d,) = e.village.dilemmas
    assert d.kind == "theft" and d.citizen == "oliver" and d.group == "emma_table"
    assert d.option_ids() == ["take", "ask_leader", "leave"]
    assert d.amount == e.village.rules.daily_food
    assert all(o.weight > 0 for o in d.options)
    e.village.dilemmas.clear()
    e._advance(oliver)  # at most once per citizen per day
    assert e.village.dilemmas == []
    e.run(e.village.rules.ticks_per_day)  # a new day: he is asked again (and says leave)
    posed = [ev for ev in e.events if ev.type == "dilemma_posed"]
    assert [ev.tick // e.village.rules.ticks_per_day for ev in posed] == [0, 1]


def test_theft_dilemma_needs_hunger_empty_hands_and_a_store():
    e = v4()
    oliver = hungry(e)
    oliver.needs.hunger = 10
    e._advance(oliver)
    oliver.needs.hunger, oliver.inventory["food"] = 80, 1
    e._advance(oliver)
    place(e, "oliver", "market")
    oliver.inventory["food"] = 0
    e._advance(oliver)
    assert e.village.dilemmas == []
    e.rules_version = 3
    hungry(e)
    e._advance(oliver)
    assert e.village.dilemmas == []


def test_empty_store_offers_no_take_and_is_skipped_without_a_second_option():
    e = v4()
    oliver = hungry(e)
    e.village.groups["emma_table"].store_food = 0
    e._advance(oliver)
    (d,) = e.village.dilemmas
    assert d.option_ids() == ["ask_leader", "leave"]
    # the leader himself cannot ask himself: only "leave" is left, so nothing is posed
    e.village.dilemmas.clear()
    emma = hungry(e, "emma", "home_emma")
    emma.drawn_today = 1
    e._advance(emma)
    assert e.village.dilemmas == []


def test_member_with_ration_left_gets_no_theft_dilemma():
    e = v4()
    e.village.groups["emma_table"].store_food = 5
    arthur = hungry(e, "arthur")
    e._advance(arthur)
    assert e.village.dilemmas == []
    arthur.drawn_today = 1  # ration used up
    e._advance(arthur)
    assert [d.citizen for d in e.village.dilemmas] == ["arthur"]
    e.village.dilemmas.clear()
    arthur.theft_day = -1
    arthur.drawn_today = 0
    e.village.groups["emma_table"].barred["arthur"] = e.village.tick + 50
    e._advance(arthur)
    assert [d.citizen for d in e.village.dilemmas] == ["arthur"]


# --- theft ---------------------------------------------------------------------------


def test_theft_moves_food_and_is_hidden():
    assert HIDDEN_EVENT_TYPES == {"food_stolen", "stash_hidden", "infected"}
    e = v4(oliver=Answers("take"))
    e.village.groups["emma_table"].store_food = 5
    oliver = hungry(e)
    put(e, "emma", FAR)
    put(e, "arthur", FAR)
    e.step()
    (stolen,) = [ev for ev in e.events if ev.type == "food_stolen"]
    assert stolen.actor == "oliver" and stolen.target is None
    assert stolen.data == {"group": "emma_table", "food": 1}
    assert e.village.groups["emma_table"].store_food == 4
    assert oliver.count("food") == 1
    assert e.village.groups["emma_table"].unseen_losses == [stolen.id]
    mine = [m for m in e.memory.of("oliver") if m.source_event_ids == [stolen.id]]
    assert len(mine) == 1 and mine[0].content.startswith("I took")
    assert all(
        stolen.id not in m.source_event_ids for cid in ("emma", "arthur") for m in e.memory.of(cid)
    )
    with TestClient(create_village_app(lambda village=None: e)) as client:
        shown = client.get("/api/events", params={"since": 0}).json()["events"]
    assert "food_stolen" in {x["type"] for x in shown}  # the player sees the truth
    assert any(x["type"] == "dilemma_answered" for x in shown)


def test_take_is_capped_by_the_store():
    e = v4(oliver=Answers("take"))
    e.village.rules.daily_food = 3
    e.village.groups["emma_table"].store_food = 2
    hungry(e)
    e.step()
    (stolen,) = [ev for ev in e.events if ev.type == "food_stolen"]
    assert stolen.data["food"] == 2 and e.village.groups["emma_table"].store_food == 0


def test_stolen_store_that_emptied_before_the_answer_expires():
    e = v4(oliver=Answers("take"))
    oliver = hungry(e)
    e.village.groups["emma_table"].store_food = 3
    e._advance(oliver)
    e.village.groups["emma_table"].store_food = 0
    e._decide(oliver)
    assert "food_stolen" not in types(e) and "dilemma_expired" in types(e)
    assert oliver.count("food") == 0


def test_ask_leader_sends_a_help_request():
    e = v4(oliver=Answers("ask_leader"), emma=Answers("refuse"))
    hungry(e)
    e.village.groups["emma_table"].store_food = 3
    e.step()
    (req,) = e.village.help_requests
    assert (req.asker, req.helper) == ("oliver", "emma")
    assert "help_requested" in types(e) and "food_stolen" not in types(e)


def test_leave_does_nothing():
    e = v4(oliver=Answers("leave"))
    hungry(e)
    e.village.groups["emma_table"].store_food = 3
    e.step()
    assert e.village.groups["emma_table"].store_food == 3
    assert "food_stolen" not in types(e) and e.village.help_requests == []


# --- witnesses -----------------------------------------------------------------------


def test_witness_distance_sets_evidence():
    e = ten_village(oliver=Answers("take"))
    put(e, "arthur", 1, 1)  # diagonal neighbour: saw the act
    put(e, "henry", 3, -3)  # three tiles: saw someone near
    put(e, "sam", 4, 0)  # four tiles: saw nothing
    e.step()
    (stolen,) = [ev for ev in e.events if ev.type == "food_stolen"]
    (act,) = memories_of(e, "arthur")
    assert act.details == {
        "evidence": "saw_act",
        "group": "emma_table",
        "food": 1,
        "thief": "oliver",
    }
    assert act.provenance == "personally_observed" and act.salience == 0.9
    assert act.source_event_ids == [stolen.id] and "Oliver" in act.content
    (near,) = memories_of(e, "henry")
    assert near.details == {"evidence": "saw_near", "group": "emma_table", "food": 1}
    assert "Oliver" not in near.content
    for cid in ("sam", "emma", "nora", "iris"):
        assert not [m for m in e.memory.of(cid) if stolen.id in m.source_event_ids], cid


def test_someone_inside_another_building_sees_nothing():
    e = ten_village(oliver=Answers("take"))
    farm = e.village.buildings["farm"].door
    inside = e.village.citizens["arthur"]
    inside.x, inside.y = farm
    door = e.village.buildings["home_emma"].door
    e.village.buildings["farm"].door = (door[0] + 1, door[1])  # farm door right next to it
    inside.x, inside.y = door[0] + 1, door[1]
    inside.activity.type, inside.activity.remaining_ticks = "working", 10
    out = put(e, "henry", 0, 1)
    out.activity.type = "waiting"
    e.step()
    assert memories_of(e, "arthur") == []
    assert len(memories_of(e, "henry", "saw_act")) == 1


def test_leader_discovers_missing_food_on_next_visit():
    e = ten_village(oliver=Answers("take"))
    e.step()
    group = e.village.groups["emma_table"]
    (stolen,) = [ev for ev in e.events if ev.type == "food_stolen"]
    assert group.unseen_losses == [stolen.id]
    assert memories_of(e, "emma") == []  # she was far away
    put(e, "emma", 0)  # back at the store door
    e.step()
    (found,) = memories_of(e, "emma")
    assert found.details == {"evidence": "discovered", "group": "emma_table", "food": 1}
    assert found.source_event_ids == [stolen.id] and found.salience == 0.9
    (noticed,) = [ev for ev in e.events if ev.type == "food_missing_noticed"]
    assert noticed.actor == "emma" and noticed.target is None
    assert "food_missing_noticed" not in HIDDEN_EVENT_TYPES
    assert group.unseen_losses == []
    e.step()
    assert len(memories_of(e, "emma")) == 1  # only once


def test_leader_stealing_from_own_store_leaves_nothing_to_discover():
    e = ten_village(oliver=Answers("take"))
    e.village.citizens["oliver"].group = None
    e.village.groups["emma_table"].leader = "oliver"
    e.village.groups["emma_table"].members = ["arthur"]
    e.step()
    assert e.village.groups["emma_table"].unseen_losses == []


# --- scripted weights ----------------------------------------------------------------


def _answers(honesty, n=100):
    e = v4()
    e.village.groups["emma_table"].store_food = 5
    oliver = hungry(e)
    oliver.traits.honesty = honesty
    oliver.traits.greed = oliver.traits.risk_tolerance = 1.0
    options = [
        Option(id="take", text="t", weight=_weight(e, oliver, "take")),
        Option(id="ask_leader", text="a", weight=_weight(e, oliver, "ask_leader")),
        Option(id="leave", text="l", weight=_weight(e, oliver, "leave")),
    ]
    picks = [
        scripted_answer(
            Dilemma(id=i, kind="theft", citizen="oliver", tick=i, options=options, context=[])
        )
        for i in range(n)
    ]
    return picks.count("take")


def _weight(e, oliver, option):
    e._advance(oliver)
    (d,) = e.village.dilemmas
    e.village.dilemmas.clear()
    oliver.theft_day = -1
    return next(o.weight for o in d.options if o.id == option)


def test_honest_villager_rarely_steals():
    honest, dishonest = _answers(0.95), _answers(0.05)
    assert 0 < honest < dishonest, (honest, dishonest)


def test_witnesses_lower_and_a_remembered_refusal_raises_the_take_weight():
    e = ten_village()
    oliver = e.village.citizens["oliver"]
    alone = _weight(e, oliver, "take")
    put(e, "arthur", 2)
    watched = _weight(e, oliver, "take")
    assert abs(watched - alone * 0.4) < 1e-9
    refusal = Event(
        id=9000,
        tick=e.village.tick,
        type="help_refused",
        actor="emma",
        target="oliver",
        message="Emma refused to help Oliver.",
        data={"food": 1},
    )
    e.memory.record_event(refusal, e.village)
    assert abs(_weight(e, oliver, "take") - watched * 1.5) < 1e-9
    e.village.tick += 3 * e.village.rules.ticks_per_day  # long enough ago: forgotten
    assert abs(_weight(e, oliver, "take") - watched) < 1e-9


def test_scripted_outsider_walks_to_a_store_when_out_of_options():
    e = default_engine(load_village("three_citizens"))
    e.rules_version = 4
    oliver = e.village.citizens["oliver"]
    oliver.inventory.update(food=0, wood=0, tools=0)
    oliver.needs.hunger = 90
    e.village.pantry = 0
    obs = e.observe("oliver")
    assert obs.stores == {"emma_table": "home_emma", "oliver_stores": "home_oliver"}
    assert RoutinePolicy().decide(obs).action.type == "ask_for_help"
    for other in ("emma", "arthur"):  # asked and refused: nobody left to ask
        e.village.help_requests.append(
            HelpRequest(
                id=len(e.village.help_requests) + 1,
                asker="oliver",
                helper=other,
                food=1,
                tick=0,
                answered=True,
            )
        )
    decision = RoutinePolicy().decide(e.observe("oliver"))
    assert decision.action.type == "move_to"
    assert decision.action.destination_id == "home_emma"  # his own group store is skipped
    e.village.pantry = 2  # a pantry meal is coming: no walk
    assert RoutinePolicy().decide(e.observe("oliver")).action.type != "move_to"
    e.village.pantry = 0
    oliver.theft_day = e.village.day  # already faced the choice today
    assert RoutinePolicy().decide(e.observe("oliver")).action.type != "move_to"
    e.rules_version = 3
    oliver.theft_day = -1
    assert not e.observe("oliver").stores


# --- tightened rules -----------------------------------------------------------------


def test_leader_who_witnessed_the_theft_does_not_also_discover_it():
    e = ten_village(oliver=Answers("take"))
    put(e, "emma", 1)  # right beside the store door: she saw it
    e.step()
    group = e.village.groups["emma_table"]
    assert group.unseen_losses == []
    put(e, "emma", 0)
    e.step()
    assert "food_missing_noticed" not in types(e)
    assert [m.details["evidence"] for m in memories_of(e, "emma")] == ["saw_act"]


def test_late_theft_answer_rechecks_eligibility():
    for change in ("fed", "food", "member"):
        e = v4(oliver=Answers("take"))
        oliver = hungry(e)
        group = e.village.groups["emma_table"]
        group.store_food = 3
        e._advance(oliver)
        assert [d.kind for d in e.village.dilemmas] == ["theft"]
        if change == "fed":
            oliver.needs.hunger = 0
        elif change == "food":
            oliver.inventory["food"] = 2
        else:
            group.members.append("oliver")
            oliver.group = "emma_table"
        e._decide(oliver)
        assert "food_stolen" not in types(e), change
        assert "dilemma_expired" in types(e), change
        assert group.store_food == 3, change


def test_store_with_no_choice_to_offer_is_not_revisited_the_same_day():
    e = v4()
    oliver = hungry(e)
    e.village.groups["emma_table"].store_food = 0  # nothing to take
    e.village.help_requests.append(
        HelpRequest(id=1, asker="oliver", helper="arthur", food=1, tick=0)
    )  # an open request: he may not ask the leader either
    e.village.pantry = 0
    e._advance(oliver)
    assert e.village.dilemmas == []
    assert oliver.theft_day == e.village.day  # the store had nothing to offer today
    place(e, "oliver", "market")
    decision = RoutinePolicy().decide(e.observe("oliver"))
    assert not (decision.action.type == "move_to" and decision.action.destination_id == "home_emma")


def test_expired_dilemmas_share_one_log_helper():
    e = v4()
    d = Dilemma(
        id=7,
        kind="theft",
        citizen="oliver",
        tick=0,
        options=[Option(id="a", text="a", weight=1), Option(id="b", text="b", weight=1)],
        context=[],
    )
    event = e.expire(d, "Oliver's choice no longer applies.")
    assert (event.type, event.actor, event.success) == ("dilemma_expired", "oliver", False)
    assert event.data == {"dilemma_id": 7, "dilemma": "theft"}
