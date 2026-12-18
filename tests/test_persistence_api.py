"""SQLite run storage, the HTTP API, and the CLI commands around them."""

from fastapi.testclient import TestClient

from civilization.api import create_app
from civilization.cli import main
from civilization.engine import Simulation
from civilization.llm.fake import FakeLLMClient, tool_response
from civilization.llm_mind import LLMMind
from civilization.persistence import Recorder, RunStore
from civilization.town import generate_town, scripted_minds


def test_store_round_trips_events_and_snapshots():
    store = RunStore()
    run_id = store.create_run(seed=3, agents=10, mind="scripted")
    world = generate_town(10, seed=3)
    sim = Simulation(world, scripted_minds(world, 3), seed=3)
    recorder = Recorder(store, run_id)
    for _ in range(30):
        recorder.record(world, sim.step())
    recorder.finish(world)
    assert store.events(run_id) == sim.events
    assert store.events(run_id, since_tick=29) == [e for e in sim.events if e.tick == 29]
    assert store.latest_snapshot(run_id) == world
    [info] = store.runs()
    assert (info.id, info.agents, info.events, info.last_tick) == (run_id, 10, len(sim.events), 29)


def test_store_persists_to_disk(tmp_path):
    path = tmp_path / "runs.sqlite"
    run_id = RunStore(path).create_run(seed=1, agents=3, mind="scripted")
    assert RunStore(path).runs()[0].id == run_id


def test_cli_records_lists_and_replays(tmp_path, capsys):
    db = str(tmp_path / "runs.sqlite")
    main(["run", "--agents", "10", "--ticks", "30", "--db", db])
    main(["runs", "--db", db])
    main(["replay", "1", "--db", db])
    output = capsys.readouterr().out
    assert "recording as run 1" in output
    assert "run 1:" in output and "10 agents" in output
    assert "=== emergence report after 30 ticks ===" in output.split("run 1:")[1]


def api(store=None, builder=None):
    kwargs = {"store": store}
    if builder:
        kwargs["builder"] = builder
    return TestClient(create_app(**kwargs))


def test_api_create_step_and_inspect():
    store = RunStore()
    client = api(store)
    created = client.post("/simulations", json={"agents": 12, "seed": 2})
    assert created.status_code == 201
    sim = created.json()
    assert len(sim["agents"]) == 12 and sim["tick"] == 0

    stepped = client.post(f"/simulations/{sim['id']}/step", json={"ticks": 5}).json()
    assert stepped["tick"] == 5
    assert {e["tick"] for e in stepped["events"]} == {0, 1, 2, 3, 4}

    assert client.get(f"/simulations/{sim['id']}").json()["tick"] == 5
    world = client.get(f"/simulations/{sim['id']}/world").json()
    assert world["tick"] == 5 and len(world["agents"]) == 12
    later = client.get(f"/simulations/{sim['id']}/events", params={"since": 4}).json()
    assert later and all(e["tick"] >= 4 for e in later)
    assert client.get(f"/simulations/{sim['id']}/metrics").json()["ticks"] == 5
    agent = sim["agents"][0]
    assert client.get(f"/simulations/{sim['id']}/agents/{agent}/mind").json() == {
        "type": "HeuristicMind"
    }
    # the run was recorded
    [run] = client.get("/runs").json()
    assert run["last_tick"] == 4
    assert len(client.get(f"/runs/{run['id']}/events").json()) == len(stepped["events"])


def test_api_errors():
    client = api()
    assert client.get("/simulations/99").status_code == 404
    assert client.post("/simulations", json={"agents": 1}).status_code == 422
    assert client.post("/simulations", json={"agents": 50}).status_code == 422
    sim_id = client.post("/simulations", json={"agents": 0}).json()["id"]
    assert client.post(f"/simulations/{sim_id}/step", json={"ticks": 0}).status_code == 422
    assert client.get(f"/simulations/{sim_id}/agents/nobody/mind").status_code == 404


def test_api_exposes_llm_mind_internals():
    def builder(mind, seed, agents, parallel):
        world = generate_town(3, seed)
        fake = FakeLLMClient(lambda s, m, t: tool_response("rest", thought="tired"))
        minds = {aid: LLMMind(fake, reflect_and_plan=False) for aid in world.agents}
        return Simulation(world, minds, seed=seed), None

    client = api(builder=builder)
    sim = client.post("/simulations", json={"agents": 3, "mind": "llm"}).json()
    client.post(f"/simulations/{sim['id']}/step", json={"ticks": 2})
    inside = client.get(f"/simulations/{sim['id']}/agents/{sim['agents'][0]}/mind").json()
    assert inside["type"] == "LLMMind"
    assert inside["traces"][-1]["action"] == "rest"
    assert "You are at the" in inside["traces"][-1]["prompt"]
