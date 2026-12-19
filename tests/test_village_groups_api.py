"""Rules version 4: what the player can see (groups, hidden events, villager knowledge)."""

from fastapi.testclient import TestClient
from test_village_theft import Answers, put, ten_village

from civilization.village.api import create_village_app


def client(e, tmp_path):
    return TestClient(create_village_app(lambda _v=None: e, saves_dir=tmp_path))


def stolen(e):
    put(e, "arthur", 1, 1)  # saw the act
    e.step()
    return [ev for ev in e.events if ev.type == "food_stolen"]


def test_groups_endpoint(tmp_path):
    e = ten_village(oliver=Answers("take"))
    stolen(e)
    with client(e, tmp_path) as c:
        groups = c.get("/api/groups").json()["groups"]
    g = next(x for x in groups if x["id"] == "emma_table")
    assert g["leader"] == "emma" and "emma" in g["members"]
    assert g["store_food"] == e.village.groups["emma_table"].store_food
    assert {"name", "purpose", "barred", "recent"} <= set(g)
    assert len(g["recent"]) <= 10


def test_events_flag_hidden_theft(tmp_path):
    e = ten_village(oliver=Answers("take"))
    (theft,) = stolen(e)
    with client(e, tmp_path) as c:
        rows = c.get("/api/events", params={"limit": 1000}).json()["events"]
    flags = {r["id"]: r["hidden"] for r in rows}
    assert flags[theft.id] is True
    assert any(not h for h in flags.values())


def test_citizen_knowledge_shows_only_their_own(tmp_path):
    e = ten_village(oliver=Answers("take"))
    stolen(e)
    with client(e, tmp_path) as c:
        arthur = c.get("/api/citizens/arthur").json()
        sam = c.get("/api/citizens/sam").json()
        emma = c.get("/api/citizens/emma").json()
    assert any(k["evidence"] == "saw_act" for k in arthur["knowledge"])
    assert {"content", "provenance", "evidence", "tick"} == set(arthur["knowledge"][0])
    assert not any("steal" in k["content"] or k["evidence"] for k in sam["knowledge"])
    assert len(arthur["traits"]) == 9
    assert (emma["group"], emma["role"]) == ("emma_table", "leader")
    assert arthur["role"] in ("member", None)


def test_citizen_knowledge_puts_theft_and_justice_before_help(tmp_path):
    e = ten_village(oliver=Answers("take"))
    stolen(e)
    for _ in range(20):  # many later refusals must not push the theft out
        e.village.tick += 1
        e._log("help_refused", "emma", "Emma refused to help Arthur.", target="arthur", food=1)
    with client(e, tmp_path) as c:
        knowledge = c.get("/api/citizens/arthur").json()["knowledge"]
    assert len(knowledge) == 15
    assert knowledge[0]["evidence"] == "saw_act"
    rest = [k["tick"] for k in knowledge[1:]]
    assert rest == sorted(rest, reverse=True)


def test_dilemma_events_are_flagged_hidden(tmp_path):
    """Ruling 21: dilemma bookkeeping stays in the feed but is marked hidden."""
    e = ten_village(oliver=Answers("take"))
    stolen(e)
    e.run(3)
    with client(e, tmp_path) as c:
        rows = c.get("/api/events", params={"limit": 1000}).json()["events"]
        groups = c.get("/api/groups").json()["groups"]
    dilemma_rows = [r for r in rows if r["type"].startswith("dilemma_")]
    assert dilemma_rows and all(r["hidden"] is True for r in dilemma_rows)
    assert any(r["type"] == "dilemma_posed" for r in dilemma_rows)
    g = next(x for x in groups if x["id"] == "emma_table")
    assert g["recent"] and all("hidden" in r for r in g["recent"])
    assert any(r["hidden"] for r in g["recent"] if r["type"] == "food_stolen")
    # the last ten of the group's events, oldest first
    mine = [
        ev.id
        for ev in e.events
        if ev.data.get("group") == "emma_table" or ev.id in e.village.groups["emma_table"].history
    ]
    assert [r["id"] for r in g["recent"]] == mine[-10:]
