"""Rules version 4: groups with food stores, daily rations and deposits."""

from importlib import resources

import pytest
from test_village import engine_with, place

from civilization.llm.types import ToolCall
from civilization.village.actions import Deposit, DrawRation
from civilization.village.engine import default_engine
from civilization.village.model import BUNDLED_VILLAGES, load_village
from civilization.village.policy import RoutinePolicy
from civilization.village.tools import ACTION_TOOL_NAMES, parse_decision


def v4_engine(**scripts):
    engine = engine_with(**scripts)
    engine.rules_version = 4
    return engine


def test_groups_load_from_village_files():
    v = load_village("three_citizens")
    assert set(v.groups) == {"emma_table", "oliver_stores"}
    assert v.groups["emma_table"].members == ["emma", "arthur"]
    assert v.groups["emma_table"].leader == v.groups["emma_table"].founder == "emma"
    assert v.groups["oliver_stores"].members == ["oliver"]
    assert v.groups["oliver_stores"].store_door == "home_oliver"
    for g in v.groups.values():
        assert all(v.citizens[m].group == g.id for m in g.members)
    assert v.group_of("arthur") is v.groups["emma_table"]
    assert v.store_at("home_oliver") is v.groups["oliver_stores"]
    assert v.store_at("market") is None


@pytest.mark.parametrize("name", BUNDLED_VILLAGES)
def test_every_bundled_village_has_two_groups_and_few_independents(name):
    v = load_village(name)
    assert len(v.groups) == 2
    assert sum(c.group is None for c in v.citizens.values()) <= 3


def test_loader_rejects_unknown_member_or_door(tmp_path):
    text = resources.files("civilization.village").joinpath("three_citizens.toml").read_text()
    bad_member = tmp_path / "m.toml"
    bad_member.write_text(text.replace('members = ["oliver"]', 'members = ["oliver", "ghost"]'))
    with pytest.raises(ValueError, match="unknown member"):
        load_village(bad_member)
    bad_door = tmp_path / "d.toml"
    bad_door.write_text(text.replace('store_door = "home_oliver"', 'store_door = "nowhere"'))
    with pytest.raises(ValueError, match="unknown store door"):
        load_village(bad_door)


def test_member_draws_one_ration_per_day():
    e = v4_engine()
    emma = place(e, "emma", "home_emma")
    e.village.groups["emma_table"].store_food = 3
    before = emma.count("food")
    assert e.validate(emma, DrawRation()) is None
    e._apply(emma, DrawRation(), "")
    assert emma.count("food") == before + 1
    assert e.village.groups["emma_table"].store_food == 2
    assert e.events[-1].type == "ration_drawn"
    assert e.events[-1].data == {"group": "emma_table", "food": 1}
    assert "already drew today" in e.validate(emma, DrawRation())
    e.run(e.village.rules.ticks_per_day)
    place(e, "emma", "home_emma")
    assert emma.drawn_today == 0
    assert e.validate(emma, DrawRation()) is None


def test_ration_needs_the_store_door_and_stock():
    e = v4_engine()
    emma = place(e, "emma", "market")
    e.village.groups["emma_table"].store_food = 3
    assert "store door" in e.validate(emma, DrawRation())
    place(e, "emma", "home_emma")
    e.village.groups["emma_table"].store_food = 0
    assert "empty" in e.validate(emma, DrawRation())


def test_non_member_and_barred_cannot_draw():
    e = v4_engine()
    e.village.groups["emma_table"].store_food = 3
    oliver = place(e, "oliver", "home_emma")
    assert "store door" in e.validate(oliver, DrawRation())  # his own store is elsewhere
    oliver.group = None
    assert "no group" in e.validate(oliver, DrawRation())
    arthur = place(e, "arthur", "home_emma")
    e.village.groups["emma_table"].barred["arthur"] = e.village.tick + 5
    assert "barred" in e.validate(arthur, DrawRation())
    e.village.tick += 5
    assert e.validate(arthur, DrawRation()) is None
    # A member of another group may not draw from this store.
    oliver.group = "oliver_stores"
    assert e.validate(oliver, DrawRation()) is not None


def test_deposit_moves_food_into_store():
    e = v4_engine()
    emma = place(e, "emma", "home_emma")
    emma.inventory["food"] = 5
    assert e.validate(emma, Deposit(food=6)) is not None
    e._apply(emma, Deposit(food=4), "")
    assert emma.count("food") == 1
    assert e.village.groups["emma_table"].store_food == 4
    assert e.events[-1].type == "food_deposited"
    assert e.events[-1].data == {"group": "emma_table", "food": 4}
    place(e, "emma", "market")
    assert "store door" in e.validate(emma, Deposit(food=1))


def test_group_actions_rejected_before_v4():
    e = engine_with()
    e.rules_version = 3
    emma = place(e, "emma", "home_emma")
    e.village.groups["emma_table"].store_food = 3
    for action in (DrawRation(), Deposit(food=1)):
        assert e.validate(emma, action) == "not available under these rules"


def test_scripted_member_deposits_spare_food():
    e = default_engine(load_village("three_citizens"))
    e.rules_version = 4
    emma = place(e, "emma", "home_emma")
    limit = 3 + round(5 * emma.traits.generosity)
    emma.inventory["food"] = limit + 2
    obs = e.observe("emma")
    assert obs.rules_version == 4 and obs.my_group.id == "emma_table"
    decision = RoutinePolicy().decide(obs)
    assert decision.action == Deposit(food=2)
    emma.inventory["food"] = limit
    assert not isinstance(RoutinePolicy().decide(e.observe("emma")).action, Deposit)


def test_scripted_hungry_member_draws_from_store():
    e = default_engine(load_village("three_citizens"))
    e.rules_version = 4
    e.village.groups["emma_table"].store_food = 2
    arthur = place(e, "arthur", "market")
    arthur.inventory["food"] = 0
    arthur.needs.hunger = 60
    assert RoutinePolicy().decide(e.observe("arthur")).action.model_dump() == {
        "type": "move_to",
        "destination_id": "home_emma",
    }
    place(e, "arthur", "home_emma")
    assert isinstance(RoutinePolicy().decide(e.observe("arthur")).action, DrawRation)


def test_scripted_policy_never_uses_groups_before_v4():
    e = default_engine(load_village("three_citizens"))
    e.rules_version = 3
    emma = place(e, "emma", "home_emma")
    emma.inventory["food"] = 30
    obs = e.observe("emma")
    assert obs.my_group is None and obs.rules_version == 3
    assert not isinstance(RoutinePolicy().decide(obs).action, Deposit)
    e.village.groups["emma_table"].store_food = 5
    arthur = place(e, "arthur", "home_emma")
    arthur.inventory["food"] = 0
    arthur.needs.hunger = 90
    assert not isinstance(RoutinePolicy().decide(e.observe("arthur")).action, DrawRation)


def test_group_actions_are_llm_tools():
    assert {"draw_ration", "deposit"} <= ACTION_TOOL_NAMES
    d = parse_decision(
        ToolCall(
            id="1",
            name="deposit",
            arguments={"food": 2, "current_goal": "", "decision_summary": ""},
        )
    )
    assert d.action == Deposit(food=2)
    assert isinstance(
        parse_decision(ToolCall(id="2", name="draw_ration", arguments={})).action, DrawRation
    )


def test_observation_shows_a_narrow_view_of_my_group():
    """A member sees their group's name, leader, store and ration, never the leader's
    private case notes (unseen losses, cases, accusations)."""
    e = default_engine(load_village("three_citizens"))
    e.rules_version = 4
    g = e.village.groups["emma_table"]
    g.unseen_losses, g.cases = [5], [4]
    mine = e.observe("arthur").my_group
    assert (mine.id, mine.leader, mine.store_door) == ("emma_table", g.leader, g.store_door)
    assert (mine.store_food, mine.ration_per_day, mine.barred) == (
        g.store_food,
        g.ration_per_day,
        g.barred,
    )
    assert mine.name == g.name and mine.members == g.members
    dumped = mine.model_dump()
    for private in ("unseen_losses", "cases", "accusations", "history"):
        assert private not in dumped


def test_v4_turn_prompt_tells_villagers_about_their_group_and_help():
    from civilization.village.model import HelpRequest
    from civilization.village.prompts import turn_prompt

    e = default_engine(load_village("three_citizens"))
    e.rules_version = 4
    v = e.village
    g = v.groups["emma_table"]
    g.store_food, g.barred["arthur"] = 6, 90
    e._log("help_refused", "oliver", "Oliver refused to help Arthur.", target="arthur", food=1)
    v.help_requests.append(HelpRequest(id=1, asker="arthur", helper="emma", food=2, tick=0))
    text = turn_prompt(e.observe("arthur"))
    assert "Your group:" in text
    assert g.name in text and "led by Emma" in text
    assert f"store is at {v.buildings[g.store_door].name} ({g.store_door})" in text
    assert "holds 6 food" in text and f"{g.ration_per_day} food a day" in text
    assert "barred from the store until tick 90" in text
    assert "asked Emma for 2 food at tick 0 (no answer yet)" in text
    assert "Refused you lately: Oliver" in text
    assert "one request a day" in text and "refused you in the last 2 days" in text


def test_v3_turn_prompt_is_unchanged():
    import hashlib

    from civilization.village.prompts import turn_prompt

    e = default_engine(load_village("ten_citizens"))
    e.rules_version = 3
    e.run(50)
    text = turn_prompt(e.observe("emma"))
    assert "Your group" not in text
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert digest == "e13d3710a384adde9fea5e19b823c7430fb477585dd07d6df5ce0efcb5f60e23"
