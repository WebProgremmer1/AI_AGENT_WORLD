from fastapi.testclient import TestClient

from civilization.village.api import create_village_app
from civilization.village.branches import replay
from civilization.village.engine import default_engine
from civilization.village.model import load_village
from civilization.village.saves import read_save, write_save

PAIR = dict(source="v0", prefix="trial", days=2, event=dict(type="drought", severity="severe"))


def test_compare_two_fresh_branches_and_continue(tmp_path):
    e = default_engine(load_village("three_citizens"))
    e.run(30)
    path = write_save(e, tmp_path, "v0")
    original = path.read_bytes()
    with TestClient(create_village_app(saves_dir=tmp_path)) as client:
        result = client.post("/api/compare", json=PAIR).json()
        assert (result["start"], result["end"]) == (30, 110)
        base, changed = result["runs"]
        assert base["figures"]["food"] > changed["figures"]["food"]
        assert client.get("/api/snapshot").json()["tick"] == 0
        assert client.post("/api/compare", json=PAIR).status_code == 409
        assert client.post("/api/compare", json=PAIR | {"prefix": "../bad"}).status_code == 422
        assert client.post("/api/compare", json=PAIR | {"source": "absent"}).status_code == 404
        assert path.read_bytes() == original
        e.run(80)
        for run in (base, changed):
            data = read_save(tmp_path, run["name"])
            assert data["decisions"][data["branch"]["decision_start"]]["tick"] == 32
            assert data["village"]["tick"] == 110
            assert bool(data["village"]["environment"]) == (run == changed)
            assert replay(tmp_path, run["name"])["tick"] == 110
            if run == base:
                assert data["village"] == e.village.model_dump(mode="json")
                assert data["events"] == [x.model_dump() for x in e.events]


def test_replay_handles_new_policy_and_detects_source_changes(tmp_path):
    import pytest

    e = default_engine()
    write_save(e, tmp_path, "v0")
    with TestClient(create_village_app(saves_dir=tmp_path)) as client:
        r = client.post("/api/compare", json=PAIR | {"event": {"type": "new_citizen"}})
        assert r.status_code == 200
    assert replay(tmp_path, "trial-event")["tick"] == 80
    e.step()
    write_save(e, tmp_path, "v0")
    with pytest.raises(ValueError, match="changed"):
        replay(tmp_path, "trial-event")
