"""Comparisons recorded under older simulation rules still replay exactly."""

import shutil
from pathlib import Path

import pytest

from civilization.village.branches import replay

FIXTURES = Path(__file__).parent / "fixtures" / "replays"
RUNS = [
    (version, f"{event}-{side}")
    for version in ("v1", "v2")
    for event in ("winter", "storm", "drought")
    for side in ("base", "event")
]


@pytest.mark.parametrize("version,name", RUNS)
def test_older_recordings_replay(tmp_path, version, name):
    saves = tmp_path / version
    shutil.copytree(FIXTURES / version, saves)  # replay must never need to write
    assert replay(saves, name)["tick"] == 110


def storm_comparison(tmp_path):
    from civilization.village.branches import Comparison, compare
    from civilization.village.engine import default_engine
    from civilization.village.model import load_village
    from civilization.village.saves import write_save

    e = default_engine(load_village("three_citizens"))
    e.run(30)
    write_save(e, tmp_path, "src")
    request = dict(source="src", prefix="storm", days=2, event=dict(type="storm"))
    return compare(tmp_path, Comparison.model_validate(request))


def test_new_recordings_note_their_rules_and_replay(tmp_path):
    from civilization.village.saves import read_save
    from civilization.village.world_events import RULES_VERSION

    storm_comparison(tmp_path)
    data = read_save(tmp_path, "storm-event")
    assert data["branch"]["rules_version"] == RULES_VERSION == 6
    assert data["village"]["environment"][0]["parameters"]["food_yield_multiplier"] == 0.3
    assert replay(tmp_path, "storm-event")["tick"] == 110


def test_an_unknown_rules_version_is_refused(tmp_path):
    import json

    storm_comparison(tmp_path)
    path = tmp_path / "storm-event.json"
    data = json.loads(path.read_text())
    data["branch"]["rules_version"] = 99
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="rules version 99"):
        replay(tmp_path, "storm-event")


def test_versions_4_and_5_keep_the_rules_of_their_own_branch():
    """m4-all recorded version 4 (society, no new weather); clan-conflict recorded
    version 5 (new weather, no society). Version 6 runs both."""
    from civilization.village.world_events import hard_weather, society_rules

    assert [society_rules(v) for v in (3, 4, 5, 6)] == [False, True, False, True]
    assert [hard_weather(v) for v in (3, 4, 5, 6)] == [False, False, True, True]
