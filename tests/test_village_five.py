"""Spec M4 step 1: the five-citizen default village and choosing a village."""

from fastapi.testclient import TestClient
from test_village import Scripted

from civilization.cli import main
from civilization.village.actions import Work
from civilization.village.api import create_village_app
from civilization.village.engine import VillageEngine, default_engine
from civilization.village.model import default_jobs, load_village
from civilization.village.pathfinding import find_path
from civilization.village.saves import write_save


def test_default_village_has_five_citizens():
    v = load_village()
    assert {c.name: c.occupation for c in v.citizens.values()} == {
        "Emma": "farmer",
        "Arthur": "lumberjack",
        "Oliver": "toolmaker",
        "Sophie": "farmer",
        "Henry": "lumberjack",
    }
    assert v.citizens["sophie"].home == v.citizens["henry"].home == "home_shared"
    assert len({c.color for c in v.citizens.values()}) == 5
    assert v.jobs == default_jobs(v.rules)


def test_every_building_is_reachable_from_every_home_in_the_default_village():
    v = load_village()
    walls = v.walls()

    def walkable(t):
        return 0 <= t[0] < v.width and 0 <= t[1] < v.height and t not in walls

    for c in v.citizens.values():
        for b in v.buildings.values():
            assert find_path(c.tile, b.door, walkable) is not None, (c.id, b.id)


def test_two_lumberjacks_never_overdraw_the_forest():
    village = load_village()
    policies = {cid: Scripted() for cid in village.citizens}
    policies["arthur"] = Scripted(Work(use_tool=False))
    policies["henry"] = Scripted(Work(use_tool=False))
    e = VillageEngine(village, policies)
    people = {}
    for cid in ("arthur", "henry"):
        c = village.citizens[cid]
        c.x, c.y = village.buildings["forest"].door
        people[cid] = c
    before = {cid: c.inventory["wood"] for cid, c in people.items()}
    village.woodlot_stock = 4
    e.run(4)
    gained = sum(c.inventory["wood"] - before[cid] for cid, c in people.items())
    assert village.woodlot_stock == 0
    assert gained == 4
    assert all(c.inventory["wood"] >= 0 for c in village.citizens.values())


def test_old_three_citizen_save_loads_on_the_five_citizen_server(tmp_path):
    old = default_engine(load_village("three_citizens"))
    old.run(50)
    write_save(old, tmp_path, "old")
    with TestClient(create_village_app(default_engine, saves_dir=tmp_path)) as client:
        assert len(client.get("/api/snapshot").json()["citizens"]) == 5
        assert client.post("/api/load", json={"name": "old"}).status_code == 200
        snap = client.get("/api/snapshot").json()
        assert {c["id"] for c in snap["citizens"]} == {"emma", "arthur", "oliver"}
        assert snap["tick"] == 50


def test_cli_village_option(capsys):
    main(["village", "--village", "three_citizens", "--ticks", "5"])
    assert "Sophie" not in capsys.readouterr().out


def test_cli_default_village_has_five(capsys):
    main(["village", "--ticks", "5"])
    assert "Sophie" in capsys.readouterr().out
