"""The live dashboard's metrics and event feed read only what changed (review item 5)."""

import json

from fastapi.testclient import TestClient
from test_village import three_citizen_engine

from civilization.village.api import create_village_app
from civilization.village.factory import build_village
from civilization.village.metrics import CHRONICLE_TYPES, village_metrics
from civilization.village.saves import engine_state, restore_engine
from civilization.village.world_events import EventRequest


def from_whole_log(engine) -> dict:
    """The event-derived figures, computed the slow way over the whole log."""
    log = engine.events
    return {
        "gifts": [e.id for e in log if e.type == "gift_given"],
        "hungry": {
            cid: sum(e.type == "went_hungry" and e.actor == cid for e in log)
            for cid in sorted(engine.village.citizens)
        },
        "pantry": sum(e.type == "pantry_meal" for e in log),
        "chronicle": [e.id for e in log if e.type in CHRONICLE_TYPES][-25:],
    }


def tallied(metrics: dict) -> dict:
    return {
        "gifts": [g["event_id"] for g in metrics["gifts"]],
        "hungry": metrics["hungry_days"],
        "pantry": metrics["pantry_meals"],
        "chronicle": [c["id"] for c in metrics["chronicle"]],
    }


def test_running_totals_match_the_whole_log():
    engine, _ = build_village("mock", "ten_citizens")
    engine.schedule_event(EventRequest(type="drought", severity="severe", duration_days=7))
    for ticks in (1, 9, 40, 150, 400):
        engine.run(ticks)
        # Scripted runs rarely go hungry or give gifts, so record some between requests.
        engine._log("went_hungry", "emma", "Emma went hungry.")
        engine._log("pantry_meal", "arthur", "Arthur received a meal.", food=1)
        engine._log("gift_given", "emma", "Emma gave Arthur food.", target="arthur", food=1)
        assert tallied(village_metrics(engine)) == from_whole_log(engine)
    figures = from_whole_log(engine)
    assert len(figures["gifts"]) == 5 and figures["hungry"]["emma"] >= 5 and figures["pantry"] >= 5
    assert village_metrics(engine)["gifts"][-1]["items"] == {"food": 1}


def test_running_totals_restart_when_a_save_is_loaded():
    engine, _ = build_village("mock", "ten_citizens")
    engine.run(200)
    early = json.loads(json.dumps(engine_state(engine)))
    engine.run(300)
    village_metrics(engine)
    restore_engine(engine, early)  # a shorter log: nothing from the later run may remain
    assert tallied(village_metrics(engine)) == from_whole_log(engine)
    engine.run(50)
    assert tallied(village_metrics(engine)) == from_whole_log(engine)


def test_event_feed_finds_its_place_by_id():
    with TestClient(create_village_app(three_citizen_engine)) as client:
        client.post("/api/step", params={"ticks": 40})
        everything = client.get("/api/events", params={"limit": 1000}).json()["events"]
        ids = [e["id"] for e in everything]
        middle = ids[len(ids) // 2]
        after = client.get("/api/events", params={"since": middle, "limit": 1000}).json()
        assert [e["id"] for e in after["events"]] == [i for i in ids if i > middle]
        newest = client.get("/api/events", params={"since": 0, "limit": 5}).json()
        assert [e["id"] for e in newest["events"]] == ids[-5:]
        assert newest["last_id"] == ids[-1]


def test_snapshot_carries_its_event_watermark():
    # Review item 4: events fetched after a snapshot may be newer than it. The watermark
    # lets the page hold those until a snapshot that includes them arrives.
    with TestClient(create_village_app(three_citizen_engine)) as client:
        assert client.get("/api/snapshot").json()["last_event_id"] == 0
        client.post("/api/step", params={"ticks": 5})
        snap = client.get("/api/snapshot").json()
        feed = client.get("/api/events", params={"since": 0}).json()
        assert snap["last_event_id"] == feed["last_id"] > 0
