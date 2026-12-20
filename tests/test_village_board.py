"""The clan board: one plain view of who is in which clan, who switched, who stole and
who could be tempted. Read only: it never changes the village."""

from fastapi.testclient import TestClient
from test_village_justice import Fixed
from test_village_justice import put as justice_put
from test_village_justice import village as justice_village
from test_village_theft import Answers, ten_village

from civilization.village import board, sides
from civilization.village.api import create_village_app
from civilization.village.engine import default_engine
from civilization.village.first_contact import build
from civilization.village.relationships import Relationship


def cards(view):
    out = [m for clan in view["clans"] for m in clan["members"]]
    return {m["id"]: m for m in out + view["loners"]}


def test_every_villager_appears_once_with_their_clan_and_role():
    e = ten_village()
    view = board.clan_board(e)
    everyone = [m["id"] for clan in view["clans"] for m in clan["members"]]
    everyone += [m["id"] for m in view["loners"]]
    assert sorted(everyone) == sorted(e.village.citizens)
    table = next(c for c in view["clans"] if c["id"] == "emma_table")
    assert table["name"] == "Emma's Table" and table["leader"] == "emma"
    assert table["color"].startswith("#") and len(table["color"]) == 7
    assert table["store_food"] == e.village.groups["emma_table"].store_food
    emma = cards(view)["emma"]
    assert (emma["clan"], emma["role"]) == ("emma_table", "leader")
    assert "leader" in emma["tags"]
    colors = [c["color"] for c in view["clans"]]
    assert len(set(colors)) == len(colors)


def test_temptation_follows_the_theft_rule_traits():
    e = ten_village()
    v = e.village
    v.citizens["ada"].traits.honesty, v.citizens["ada"].traits.greed = 0.1, 0.9
    v.citizens["ada"].traits.risk_tolerance = 0.8
    v.citizens["emma"].traits.honesty, v.citizens["emma"].traits.greed = 0.95, 0.1
    v.citizens["emma"].traits.loyalty = 0.9
    v.citizens["ada"].traits.loyalty = 0.2
    c = cards(board.clan_board(e))
    assert c["ada"]["steal_risk"] > c["emma"]["steal_risk"]
    assert c["ada"]["steal_band"] == "corruptible" and "corruptible" in c["ada"]["tags"]
    assert c["emma"]["steal_band"] == "honest"
    assert c["ada"]["loyalty_band"] == "wavering" and c["emma"]["loyalty_band"] == "loyal"
    assert 0 <= c["ada"]["steal_risk"] <= 100


def test_theft_shows_the_thief_and_whether_it_was_found_out():
    e = justice_village(
        oliver=Fixed(theft="take", response="deny"),
        emma=Fixed(ruling="bar"),
        arthur=Fixed(report="tell_leader"),
    )
    justice_put(e, "arthur", 1, 1)  # a witness sees the act
    e.relationships.edges["emma->arthur"] = Relationship(trust=6)
    e.step()
    view = board.clan_board(e)
    (crime,) = view["crimes"]
    assert crime["thief"] == "oliver" and crime["group_name"] == "Emma's Table"
    assert crime["food"] >= 1 and crime["found_out"] is False
    oliver = cards(view)["oliver"]
    assert oliver["thefts"] == 1 and "thief" in oliver["tags"]
    e.run(8)  # the witness reports, the leader accuses, Oliver denies, Emma rules
    crime = board.clan_board(e)["crimes"][0]
    assert crime["found_out"] is True
    assert crime["accused"] == "oliver" and crime["wrong_person"] is False
    assert (crime["answer"], crime["outcome"]) == ("denied", "bar")


def test_secret_theft_is_not_found_out():
    e = ten_village(oliver=Answers("take"))  # nobody near: the leader has not noticed yet
    e.step()
    (crime,) = board.clan_board(e)["crimes"]
    assert crime["found_out"] is False and crime["accused"] is None


def test_switch_shows_who_moved_from_where_to_where():
    e = ten_village()
    v = e.village
    sides.change_sides(e, v.citizens["ada"], v.groups["emma_table"])
    view = board.clan_board(e)
    (move,) = view["moves"]
    assert move["citizen"] == "ada"
    assert (move["from_group"], move["to_group"]) == ("sophie_hearth", "emma_table")
    assert (move["from_name"], move["to_name"]) == ("Sophie's Hearth", "Emma's Table")
    assert move["from_color"] != move["to_color"]
    ada = cards(view)["ada"]
    assert ada["switches"] == 1 and "switched" in ada["tags"] and ada["clan"] == "emma_table"


def test_switch_out_of_a_dissolved_clan_keeps_its_name():
    e = ten_village()
    v = e.village
    hearth = v.groups["sophie_hearth"]
    for m in ("henry", "iris", "ada"):
        sides.change_sides(e, v.citizens[m], v.groups["emma_table"])
    assert hearth.members == ["sophie"]
    sides.change_sides(e, v.citizens["sophie"], v.groups["emma_table"])
    assert "sophie_hearth" not in v.groups
    last = board.clan_board(e)["moves"][-1]
    assert last["from_name"] == "Sophie's Hearth" and last["from_color"].startswith("#")


def test_first_contact_cards_carry_the_settlement():
    e = default_engine(build(120, 14, 5, 10, 30, base_village="ten_citizens"))
    c = cards(board.clan_board(e))
    assert c["emma"]["settlement"] == "Riverside"
    assert any(m["settlement"] == "Hill" for m in c.values())


def test_board_endpoint(tmp_path):
    e = ten_village(oliver=Answers("take"))
    e.step()
    with TestClient(create_village_app(lambda _v=None: e, saves_dir=tmp_path)) as client:
        body = client.get("/api/clans/board").json()
    assert {"clans", "loners", "moves", "crimes"} <= set(body)
    assert body["crimes"][0]["thief"] == "oliver"
