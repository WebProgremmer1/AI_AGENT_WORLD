"""Spec milestone 1: map, roster, movement, work, tools, days, decisions, clock and API."""

import time

import pytest
from fastapi.testclient import TestClient

from civilization.village.actions import Consume, Decision, MoveTo, Rest, Wait, Work
from civilization.village.api import create_village_app
from civilization.village.engine import VillageEngine, default_engine
from civilization.village.model import ITEMS, Citizen, load_village
from civilization.village.pathfinding import find_path
from civilization.village.policy import RoutinePolicy
from civilization.village.runner import VillageRunner


class Scripted:
    """Returns queued decisions, then waits. Records what it was shown."""

    def __init__(self, *actions):
        self.queue = [a if isinstance(a, Decision) else Decision(action=a) for a in actions]
        self.seen = []

    def decide(self, obs):
        self.seen.append(obs)
        return self.queue.pop(0) if self.queue else Decision(action=Wait(duration=1))


def three_citizen_engine(village=None):
    return default_engine(village or load_village("three_citizens"))


def engine_with(**scripts):
    village = load_village("three_citizens")
    policies = {cid: scripts.get(cid, Scripted()) for cid in village.citizens}
    return VillageEngine(village, policies)


def place(engine, cid, building):
    c = engine.village.citizens[cid]
    c.x, c.y = engine.village.buildings[building].door
    return c


# --- map and roster ------------------------------------------------------------


def test_default_village_matches_the_spec():
    v = load_village("three_citizens")
    assert (v.width, v.height) == (14, 10)
    assert {c.name: c.occupation for c in v.citizens.values()} == {
        "Emma": "farmer",
        "Arthur": "lumberjack",
        "Oliver": "toolmaker",
    }
    assert v.citizens["emma"].inventory == {"food": 3, "wood": 0, "tools": 1}
    assert v.citizens["arthur"].inventory == {"food": 3, "wood": 1, "tools": 0}
    assert v.citizens["oliver"].inventory == {"food": 3, "wood": 2, "tools": 0}
    assert {b.kind for b in v.buildings.values()} == {
        "farm",
        "forest",
        "workshop",
        "market",
        "home",
    }
    assert v.rules.ticks_per_day == 40 and v.woodlot_stock == 30
    assert v.walls(), "the map has blocked tiles"


def test_every_building_is_reachable_from_every_home():
    v = load_village("three_citizens")
    walls = v.walls()

    def walkable(t):
        return 0 <= t[0] < v.width and 0 <= t[1] < v.height and t not in walls

    for c in v.citizens.values():
        for b in v.buildings.values():
            assert find_path(c.tile, b.door, walkable) is not None, (c.id, b.id)


def test_invalid_inventory_is_rejected():
    with pytest.raises(ValueError):
        load_village("three_citizens").citizens["emma"].model_validate(
            {
                **load_village("three_citizens").citizens["emma"].model_dump(),
                "inventory": {"gold": 1},
            }
        )
    assert Citizen.model_fields["inventory"]
    assert set(ITEMS) == {"food", "wood", "tools"}


# --- pathfinding ----------------------------------------------------------------


def test_path_never_crosses_walls_and_moves_one_tile_at_a_time():
    walls = {(1, 0), (1, 1)}

    def walkable(t):
        return 0 <= t[0] < 3 and 0 <= t[1] < 3 and t not in walls

    path = find_path((0, 0), (2, 0), walkable)
    assert path[-1] == (2, 0)
    steps = [(0, 0), *path]
    assert all(
        abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 for a, b in zip(steps, steps[1:], strict=False)
    )
    assert not walls & set(path)
    assert find_path((0, 0), (0, 0), walkable) == []


def test_unreachable_goal_returns_none():
    def walkable(t):
        return 0 <= t[0] < 3 and 0 <= t[1] < 3 and t[0] != 1

    assert find_path((0, 0), (2, 2), walkable) is None


# --- movement -------------------------------------------------------------------


def test_move_to_walks_one_tile_per_tick_then_arrives():
    e = engine_with(emma=Scripted(MoveTo(destination_id="market")))
    emma = e.village.citizens["emma"]
    e.step()  # decides
    path = list(emma.activity.path)
    for i, tile in enumerate(path):
        e.step()
        assert emma.tile == tile, f"tick {i}"
        assert e.village.walkable(emma.tile)
    assert emma.tile == e.village.buildings["market"].door
    assert any(ev.type == "arrived" and ev.actor == "emma" for ev in e.events)


@pytest.mark.parametrize(
    ("destination", "reason"), [("castle", "no place called"), ("home_emma", "already at")]
)
def test_bad_moves_are_rejected_with_a_reason(destination, reason):
    e = engine_with(emma=Scripted(MoveTo(destination_id=destination)))
    e.step()
    rejected = [ev for ev in e.events if ev.type == "rejected"]
    assert rejected and reason in rejected[0].message
    assert e.village.citizens["emma"].activity.type == "idle"


# --- work and tools ---------------------------------------------------------------


def run_work(e, cid, ticks=4):
    e.run(ticks)
    return [ev for ev in e.events if ev.actor == cid and ev.type.startswith("work")]


def test_farm_work_takes_three_ticks_and_uses_a_tool():
    e = engine_with(emma=Scripted(Work()))
    emma = place(e, "emma", "farm")
    e.step()
    assert emma.activity.type == "working" and emma.inventory["tools"] == 0
    assert emma.equipped_tool_uses == 3
    e.run(2)
    assert emma.inventory["food"] == 3  # not finished yet
    e.step()
    assert emma.inventory["food"] == 3 + 5  # 3 base + 2 tool bonus
    assert emma.equipped_tool_uses == 2
    assert emma.needs.energy == 90


def test_work_without_a_tool_yields_the_base_amount():
    e = engine_with(emma=Scripted(Work(use_tool=False)))
    emma = place(e, "emma", "farm")
    run_work(e, "emma")
    assert emma.inventory["food"] == 6 and emma.inventory["tools"] == 1


def test_hunger_halves_output_rounding_down():
    e = engine_with(emma=Scripted(Work(use_tool=False)))
    emma = place(e, "emma", "farm")
    emma.needs.hunger = 50
    run_work(e, "emma")
    assert emma.inventory["food"] == 3 + 1  # floor(3 / 2)


def test_tool_breaks_after_three_uses():
    e = engine_with(emma=Scripted(Work(), Work(), Work(), Work()))
    emma = place(e, "emma", "farm")
    e.run(13)
    assert emma.inventory["food"] == 3 + 5 + 5 + 5 + 3
    assert emma.equipped_tool_uses == 0
    assert any(ev.type == "tool_broke" for ev in e.events)


def test_work_is_rejected_in_the_wrong_place_or_when_exhausted():
    e = engine_with(emma=Scripted(Work()), arthur=Scripted(Work()))
    place(e, "arthur", "forest").needs.energy = 5
    e.step()
    reasons = {ev.actor: ev.message for ev in e.events if ev.type == "rejected"}
    assert "must be at the Farm" in reasons["emma"]
    assert "too tired" in reasons["arthur"]


def test_toolmaker_turns_two_wood_into_one_tool():
    e = engine_with(oliver=Scripted(Work(), Work()))
    oliver = place(e, "oliver", "workshop")
    e.run(4)
    assert oliver.inventory["wood"] == 0 and oliver.inventory["tools"] == 1
    rejected = [ev for ev in e.events if ev.type == "rejected" and ev.actor == "oliver"]
    assert rejected and "needs 2 wood" in rejected[0].message


def test_inputs_are_rechecked_when_work_finishes():
    e = engine_with(oliver=Scripted(Work()))
    oliver = place(e, "oliver", "workshop")
    e.step()
    oliver.inventory["wood"] = 1  # e.g. lost in a trade during the work (later milestones)
    e.run(3)
    assert oliver.inventory == {"food": 3, "wood": 1, "tools": 0}
    assert any(ev.type == "work_failed" for ev in e.events)


def test_lumberjack_output_is_capped_by_forest_stock():
    e = engine_with(arthur=Scripted(Work(use_tool=False)))
    arthur = place(e, "arthur", "forest")
    e.village.woodlot_stock = 2
    run_work(e, "arthur")
    assert arthur.inventory["wood"] == 1 + 2 and e.village.woodlot_stock == 0


# --- needs, rest, days ----------------------------------------------------------------


def test_daily_meal_runs_exactly_once_per_day_boundary():
    e = engine_with()
    e.run(39)
    assert all(c.inventory["food"] == 3 for c in e.village.citizens.values())
    e.run(1)
    assert all(c.inventory["food"] == 2 for c in e.village.citizens.values())
    e.run(39)
    assert all(c.inventory["food"] == 2 for c in e.village.citizens.values())


def test_no_food_at_the_daily_meal_raises_hunger():
    e = engine_with()
    arthur = e.village.citizens["arthur"]
    arthur.inventory["food"] = 0
    e.run(40)
    assert arthur.needs.hunger == 25
    assert any(ev.type == "went_hungry" and ev.actor == "arthur" for ev in e.events)


def test_forest_regrows_daily_up_to_capacity():
    e = engine_with()
    e.village.woodlot_stock = 10
    e.run(40)
    assert e.village.woodlot_stock == 13
    e.village.woodlot_stock = 29
    e.run(40)
    assert e.village.woodlot_stock == 30


def test_eating_extra_food_lowers_hunger():
    e = engine_with(emma=Scripted(Consume(amount=2), Consume(amount=5)))
    emma = e.village.citizens["emma"]
    emma.needs.hunger = 75
    e.run(2)
    assert emma.inventory["food"] == 1 and emma.needs.hunger == 25
    assert any("has only 1 food" in ev.message for ev in e.events)


def test_rest_restores_energy_only_at_home():
    e = engine_with(emma=Scripted(Rest(duration=3)), arthur=Scripted(Rest(duration=1)))
    e.village.citizens["emma"].needs.energy = 70
    place(e, "arthur", "market")
    e.run(4)
    assert e.village.citizens["emma"].needs.energy == 94
    assert any("can only rest at Arthur's home" in ev.message for ev in e.events)


# --- decisions -------------------------------------------------------------------------


def test_policy_is_asked_only_when_idle():
    emma = Scripted(MoveTo(destination_id="forest"))
    e = engine_with(emma=emma)
    e.run(5)
    assert len(emma.seen) == 1  # walking needs no new decisions


def test_turn_order_rotates_each_day():
    e = engine_with()
    first = e.turn_order()
    e.run(40)
    assert e.turn_order() != first and sorted(e.turn_order()) == sorted(first)


def test_citizen_can_change_its_current_goal():
    decision = Decision(
        action=Wait(), current_goal="Find someone with wood", summary="Out of wood."
    )
    e = engine_with(oliver=Scripted(decision))
    e.step()
    oliver = e.village.citizens["oliver"]
    assert oliver.current_goal == "Find someone with wood" and oliver.last_summary == "Out of wood."


def test_observation_hides_other_citizens_private_state():
    emma = Scripted()
    e = engine_with(emma=emma)
    e.step()
    obs = emma.seen[0]
    dumped = obs.model_dump_json()
    assert "Build a substantial personal stockpile" not in dumped  # Arthur's private goal
    obs.me.inventory["food"] = 99
    assert e.village.citizens["emma"].inventory["food"] == 3  # a copy, not the real state


def test_policy_must_return_a_decision():
    class Bad:
        def decide(self, obs):
            return Wait()

    village = load_village("three_citizens")
    e = VillageEngine(village, {cid: Bad() for cid in village.citizens})
    with pytest.raises(TypeError):
        e.step()


def test_snapshot_is_public_and_details_are_private():
    e = default_engine(load_village("three_citizens"))
    snap = e.snapshot()
    assert "inventory" not in snap["citizens"][0]
    assert e.citizen_details("emma")["inventory"]["food"] == 3


# --- the mock village runs ----------------------------------------------------------------


def test_routine_village_runs_three_days_and_everyone_works():
    e = default_engine(load_village("three_citizens"))
    for _ in range(120):
        e.step()
        for c in e.village.citizens.values():
            assert e.village.walkable(c.tile)
            assert min(c.inventory.values()) >= 0
    done = {(ev.actor, ev.type) for ev in e.events}
    for cid in ("emma", "arthur", "oliver"):
        assert (cid, "work_completed") in done, cid
    v = e.village.citizens
    assert v["emma"].inventory["food"] > 3
    assert v["arthur"].inventory["wood"] > 1
    assert v["oliver"].inventory["tools"] >= 1


def test_routine_policy_is_deterministic():
    a, b = (
        default_engine(load_village("three_citizens")),
        default_engine(load_village("three_citizens")),
    )
    a.run(200)
    b.run(200)
    assert [ev.message for ev in a.events] == [ev.message for ev in b.events]
    assert isinstance(RoutinePolicy().decide(b.observe("emma")), Decision)


# --- clock and API ---------------------------------------------------------------------------


def test_runner_steps_plays_and_pauses():
    runner = VillageRunner(three_citizen_engine, speed=20)
    runner.step(3)
    assert runner.engine.village.tick == 3
    runner.play()
    with pytest.raises(RuntimeError):
        runner.step()
    time.sleep(0.3)
    runner.pause()
    time.sleep(0.1)
    paused_at = runner.engine.village.tick
    assert paused_at > 3
    time.sleep(0.2)
    assert runner.engine.village.tick == paused_at
    with pytest.raises(ValueError):
        runner.set_speed(100)
    runner.close()


def test_api_observes_but_never_controls_citizens():
    with TestClient(create_village_app(three_citizen_engine)) as client:
        assert "Village observer" in client.get("/").text
        snap = client.get("/api/snapshot").json()
        assert snap["tick"] == 0 and snap["playing"] is False and len(snap["citizens"]) == 3
        assert client.post("/api/step", params={"ticks": 5}).json()["tick"] == 5
        events = client.get("/api/events", params={"since": 0}).json()
        assert events["events"] and events["last_id"] == events["events"][-1]["id"]
        later = client.get("/api/events", params={"since": events["last_id"]}).json()
        assert later["events"] == []
        assert client.get("/api/citizens/emma").json()["occupation"] == "farmer"
        assert client.get("/api/citizens/nobody").status_code == 404
        assert client.post("/api/speed", json={"ticks_per_second": 50}).status_code == 422
        assert client.post("/api/play").json()["playing"] is True
        assert client.post("/api/step").status_code == 409
        client.post("/api/pause")
        client.post("/api/reset")
        assert client.get("/api/snapshot").json()["tick"] == 0
        routes = {r.path for r in client.app.routes}
        assert not any("move" in p or "inventory" in p for p in routes)
