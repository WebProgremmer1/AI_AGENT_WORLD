"""Spec milestone 3: save and load the complete village (spec §9, §13, §16)."""

import json
import os
import shutil

import pytest
from fastapi.testclient import TestClient
from test_village import three_citizen_engine

from civilization.village.api import create_village_app
from civilization.village.factory import build_village
from civilization.village.saves import (
    engine_state,
    list_saves,
    read_save,
    restore_engine,
    write_save,
)
from civilization.village.world_events import RULES_VERSION, EventRequest

TPD = 40


def played(days=3):
    engine, _ = build_village("mock", "three_citizens")
    engine.schedule_event(EventRequest(type="drought", start_tick=TPD, duration_days=3))
    engine.run(days * TPD)
    return engine


def restored(tmp_path, engine):
    write_save(engine, tmp_path, "slot-1")
    fresh, _ = build_village("mock", "three_citizens")
    restore_engine(fresh, read_save(tmp_path, "slot-1"))
    return fresh


def test_save_and_load_preserve_everything(tmp_path):
    a = played()
    assert a.memory.records and a.relationships.edges and a.village.offers
    b = restored(tmp_path, a)
    assert b.village.model_dump() == a.village.model_dump()
    assert b.village.environment[0].status == "active"
    assert b.village.environment[0].end_tick == a.village.environment[0].end_tick
    assert b.relationships.model_dump() == a.relationships.model_dump()
    assert b.memory.model_dump() == a.memory.model_dump()
    assert [e.model_dump() for e in b.events] == [e.model_dump() for e in a.events]
    assert b.policies["emma"].state() == a.policies["emma"].state()


def test_restored_run_continues_identically(tmp_path):
    a = played()
    b = restored(tmp_path, a)
    after_a = [e.message for e in a.run(2 * TPD)]
    after_b = [e.message for e in b.run(2 * TPD)]
    assert after_a == after_b
    assert b.events[-1].id == a.events[-1].id


def test_no_double_effects_after_load(tmp_path):
    a = played()
    b = restored(tmp_path, a)
    rels, memories = b.relationships.model_dump(), b.memory.model_dump()
    for event in b.events:
        b.relationships.apply_event(event, b.village)
        b.memory.record_event(event, b.village)
    assert b.relationships.model_dump() == rels
    assert b.memory.model_dump() == memories


def test_thinking_citizens_resume_idle(tmp_path):
    a = played(1)
    a.village.citizens["emma"].activity.type = "thinking"
    b = restored(tmp_path, a)
    assert b.village.citizens["emma"].activity.type == "idle"


@pytest.mark.parametrize("name", ["../x", "", "a b", "x" * 41, "slot.json"])
def test_bad_save_names_are_refused(tmp_path, name):
    engine, _ = build_village("mock", "three_citizens")
    with pytest.raises(ValueError):
        write_save(engine, tmp_path, name)
    with pytest.raises(ValueError):
        read_save(tmp_path, name)
    assert list(tmp_path.iterdir()) == []


def test_mismatched_saves_are_refused(tmp_path):
    engine = played(1)
    data = engine_state(engine)
    fresh, _ = build_village("mock", "three_citizens")
    with pytest.raises(ValueError):
        restore_engine(fresh, {**data, "version": 99})
    village = json.loads(json.dumps(data["village"]))
    village["citizens"].pop("oliver")
    with pytest.raises(ValueError):
        restore_engine(fresh, {**data, "village": village})


def test_list_saves(tmp_path):
    engine = played(1)
    write_save(engine, tmp_path, "first")
    (listed,) = list_saves(tmp_path)
    assert listed["name"] == "first"
    assert listed["tick"] == TPD and listed["day"] == 1
    assert listed["saved_at"]


def test_load_missing_save_is_404(tmp_path):
    with TestClient(create_village_app(three_citizen_engine, saves_dir=tmp_path)) as client:
        assert client.post("/api/load", json={"name": "nothing"}).status_code == 404
        assert client.post("/api/save", json={"name": "../x"}).status_code == 422
        assert client.post("/api/load", json={"name": "a b"}).status_code == 422


def test_save_api_round_trip(tmp_path):
    with TestClient(create_village_app(three_citizen_engine, saves_dir=tmp_path)) as client:
        client.post("/api/step", params={"ticks": 25})
        assert client.post("/api/save", json={"name": "demo"}).json()["name"] == "demo"
        assert [s["name"] for s in client.get("/api/saves").json()["saves"]] == ["demo"]
        client.post("/api/reset")
        assert client.get("/api/snapshot").json()["tick"] == 0
        assert client.post("/api/load", json={"name": "demo"}).status_code == 200
        assert client.get("/api/snapshot").json()["tick"] == 25


def test_orchestrator_and_budget_state_round_trip():
    from test_village import Scripted

    from civilization.llm.budget import CallBudget
    from civilization.village.actions import Work
    from civilization.village.orchestrator import TriggeredPolicy

    engine, _ = build_village("mock", "three_citizens")
    obs = engine.observe("emma")
    policy = TriggeredPolicy(Scripted(Work()), max_calls_per_day=5)
    policy.decide(obs)
    copy = TriggeredPolicy(Scripted(), max_calls_per_day=5)
    copy.load_state(json.loads(json.dumps(policy.state())))
    assert copy.state() == policy.state()
    assert copy.calls == 1
    budget = CallBudget(10)
    budget.try_acquire()
    other = CallBudget(10)
    other.load_state(json.loads(json.dumps(budget.state())))
    assert other.calls == 1


def test_cli_starts_from_a_save(tmp_path, capsys):
    from civilization.cli import run_village

    write_save(played(1), tmp_path, "start")
    run_village("127.0.0.1", 0, ticks=1, policy="mock", load="start", saves_dir=tmp_path)
    out = capsys.readouterr().out
    assert "day 1 t01" in out


@pytest.mark.parametrize("path", [[], [[-1, -1]], [[0, 0], [1000, 1000]]])
def test_invalid_movement_does_not_replace_live_world(tmp_path, path):
    saved = engine_state(played(1))
    saved["village"]["citizens"]["emma"]["activity"] = dict(
        type="moving", destination="forest", path=path
    )
    (tmp_path / "bad.json").write_text(json.dumps(saved))
    with TestClient(create_village_app(saves_dir=tmp_path)) as client:
        before = client.get("/api/snapshot").json()
        assert client.post("/api/load", json={"name": "bad"}).status_code == 422
        assert client.get("/api/snapshot").json() == before
        assert client.post("/api/step").status_code == 200


# --- listing saves from small metadata files ---------------------------------------


def test_save_writes_metadata_and_listing_uses_it(tmp_path):
    path = write_save(played(1), tmp_path, "first")
    meta = tmp_path / ".meta" / "first.json"
    assert meta.is_file() and meta.stat().st_size < 1000
    # Same size and timestamp, different contents: only the metadata can supply the answer.
    stat = path.stat()
    path.write_text("x" * stat.st_size)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    (listed,) = list_saves(tmp_path)
    assert listed["name"] == "first" and listed["tick"] == TPD and listed["day"] == 1


def test_save_without_metadata_is_listed_and_gets_metadata(tmp_path):
    write_save(played(1), tmp_path, "old")
    shutil.rmtree(tmp_path / ".meta")  # as for saves made before metadata or by comparisons
    (listed,) = list_saves(tmp_path)
    assert listed["name"] == "old" and listed["tick"] == TPD
    assert (tmp_path / ".meta" / "old.json").is_file()


def test_stale_metadata_is_ignored(tmp_path):
    write_save(played(1), tmp_path, "slot")
    later = tmp_path / "later"
    write_save(played(2), later, "slot")
    shutil.copy(later / "slot.json", tmp_path / "slot.json")  # replaced behind write_save's back
    (listed,) = list_saves(tmp_path)
    assert listed["tick"] == 2 * TPD


def test_metadata_never_lists_a_missing_or_unreadable_save(tmp_path):
    write_save(played(1), tmp_path, "gone")
    (tmp_path / "gone.json").unlink()
    (tmp_path / "broken.json").write_text("{not json")
    assert list_saves(tmp_path) == []


def test_comparison_saves_are_listed(tmp_path):
    from civilization.village.branches import Comparison, compare

    write_save(played(1), tmp_path, "src")
    compare(
        tmp_path,
        Comparison(source="src", prefix="cmp", days=1, event=EventRequest(type="drought")),
    )
    assert [s["name"] for s in list_saves(tmp_path)] == ["cmp-base", "cmp-event", "src"]


def test_a_save_overwritten_while_listing_is_not_cached_stale(tmp_path, monkeypatch):
    # Review item 2: the listing read the old save, the save was replaced, and the old
    # summary was stored with the replacement's size and time, so it stayed stale.
    from civilization.village import saves

    write_save(played(1), tmp_path, "slot")
    shutil.rmtree(tmp_path / ".meta")
    newer = write_save(played(2), tmp_path / "newer", "slot")
    original = saves._summary

    def summary_then_overwrite(name, data):
        result = original(name, data)
        os.replace(newer, tmp_path / "slot.json")  # a save lands mid-listing
        return result

    monkeypatch.setattr(saves, "_summary", summary_then_overwrite)
    assert list_saves(tmp_path)[0]["tick"] == TPD  # what was read at the time
    monkeypatch.setattr(saves, "_summary", original)
    assert list_saves(tmp_path)[0]["tick"] == 2 * TPD


GOOD = {"name": "slot", "tick": 40, "day": 1, "ticks_per_day": 40}
GOOD |= {"saved_at": "", "policy_mode": ""}


@pytest.mark.parametrize(
    "summary",
    [
        GOOD | {"name": "other"},
        GOOD | {"tick": "40"},
        GOOD | {"ticks_per_day": 0},
        {"name": "slot", "tick": 40},
        ["not", "a", "summary"],
    ],
)
def test_invalid_metadata_is_never_listed(tmp_path, summary):
    path = write_save(played(1), tmp_path, "slot")
    meta = tmp_path / ".meta" / "slot.json"
    data = json.loads(meta.read_text())
    meta.write_text(json.dumps(data | {"summary": summary}))
    (listed,) = list_saves(tmp_path)
    assert listed["name"] == "slot" and listed["tick"] == TPD
    assert json.loads(meta.read_text())["summary"] == listed
    assert path.is_file()


def test_a_malformed_save_does_not_break_the_listing(tmp_path):
    write_save(played(1), tmp_path, "good")
    data = read_save(tmp_path, "good")
    data["village"]["rules"]["ticks_per_day"] = 0
    (tmp_path / "zero.json").write_text(json.dumps(data))
    data["village"]["rules"]["ticks_per_day"], data["village"]["tick"] = TPD, -3
    (tmp_path / "negative.json").write_text(json.dumps(data))
    assert [s["name"] for s in list_saves(tmp_path)] == ["good"]


def test_old_live_save_runs_under_current_rules(tmp_path):
    """A save from before rules version 4 has no groups, dilemmas or help requests. It
    loads with no groups (no stores to draw from or steal from) and runs under the
    current rules: villagers may still ask each other for help."""
    engine = played(1)
    write_save(engine, tmp_path, "old")
    data = read_save(tmp_path, "old")
    village = data["village"]
    for key in ("groups", "dilemmas", "help_requests", "next_dilemma_id", "next_help_id"):
        village.pop(key)
    for citizen in village["citizens"].values():
        for key in ("group", "drawn_today", "theft_day"):
            citizen.pop(key)
        for trait in ("greed", "honesty", "loyalty", "fairness"):
            citizen["traits"].pop(trait)
    for message in village["messages"]:
        message.pop("report", None)
    for contract in village["contracts"].values():
        contract.pop("store", None)
    fresh, _ = build_village("mock", "three_citizens")
    restore_engine(fresh, data)
    assert fresh.rules_version == RULES_VERSION
    assert fresh.village.groups == {}
    assert all(c.group is None for c in fresh.village.citizens.values())
    for citizen in fresh.village.citizens.values():
        t = citizen.traits
        assert (t.greed, t.honesty, t.loyalty, t.fairness) == (0.5,) * 4
    start = fresh.village.tick
    for _ in range(2):
        fresh.schedule_event(EventRequest(type="drought", severity="severe", duration_days=8))
    fresh.run(8 * TPD)
    assert fresh.village.tick == start + 8 * TPD
    assert any(e.type == "help_requested" for e in fresh.events)  # hungry villagers ask
    assert fresh.village.groups == {}
    store_events = {"food_deposited", "ration_drawn", "food_stolen", "accused", "changed_sides"}
    assert not [e for e in fresh.events if e.type in store_events]
    assert not [d for d in fresh.village.dilemmas if d.kind in ("theft", "recruit", "join")]


def test_strip_newer_fields_drops_only_newer_keys():
    from civilization.village.branches import strip_newer_fields

    engine, _ = build_village("mock", "three_citizens")
    state = engine_state(engine)
    v4_keys = {"groups", "dilemmas", "help_requests", "next_dilemma_id"}
    state["village"]["help_requests"] = []  # not a field yet; stripped all the same
    newest = json.loads(json.dumps(state))
    strip_newer_fields(newest, 4)
    assert v4_keys <= set(newest["village"])
    assert "greed" in next(iter(newest["village"]["citizens"].values()))["traits"]
    strip_newer_fields(state, 3)
    assert not v4_keys & set(state["village"])
    for citizen in state["village"]["citizens"].values():
        assert not {"group", "drawn_today", "theft_day"} & set(citizen)
        assert not {"greed", "honesty", "loyalty", "fairness"} & set(citizen["traits"])
    strip_newer_fields(state, 3)  # already gone: no error
