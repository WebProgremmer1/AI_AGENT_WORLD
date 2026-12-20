"""Jobs are data in the village file, not code (spec M4)."""

import json

import pytest
from village_helpers import golden_digest

from civilization.village.actions import Decision, Work
from civilization.village.engine import default_engine
from civilization.village.model import Job, Rules, default_jobs, load_village
from civilization.village.prompts import job_line
from civilization.village.saves import engine_state, restore_engine

JOBS_TOML = """
[jobs.farmer]
workplace = "farm"
product = "food"
amount = 3
tool_helps = true

[jobs.lumberjack]
workplace = "forest"
product = "wood"
amount = 3
tool_helps = true
draws_from_forest = true

[jobs.toolmaker]
workplace = "workshop"
product = "tools"
amount = 1
hunger_halves = false
inputs = { wood = 2 }

[jobs.forager]
workplace = "forest"
product = "food"
amount = 2
"""


def village_file(tmp_path, jobs: str = JOBS_TOML, replace: tuple[str, str] | None = None):
    from importlib import resources

    text = resources.files("civilization.village").joinpath("three_citizens.toml").read_text()
    if replace:
        text = text.replace(*replace, 1)
    path = tmp_path / "village.toml"
    path.write_text(text + jobs)
    return path


def test_default_jobs_come_from_the_rules():
    v = load_village("three_citizens")
    assert v.jobs["farmer"] == Job(workplace="farm", product="food", amount=3, tool_helps=True)
    assert v.jobs["toolmaker"].inputs == {"wood": 2} and not v.jobs["toolmaker"].hunger_halves
    assert v.jobs["lumberjack"].draws_from_forest


def test_a_new_job_from_the_file_works(tmp_path):
    path = village_file(tmp_path, replace=('occupation = "toolmaker"', 'occupation = "forager"'))
    v = load_village(path)
    e = default_engine(v)
    oliver = v.citizens["oliver"]
    door = v.buildings["forest"].door
    oliver.x, oliver.y = door
    stock = v.woodlot_stock
    e._apply_decision(oliver, Decision(action=Work(), summary="test"))
    assert oliver.activity.type == "working"
    food = oliver.count("food")
    for _ in range(v.rules.work_ticks):
        e.step()
    done = [x for x in e.events if x.type == "work_completed" and x.actor == "oliver"]
    assert done and done[0].data == {"food": 2}
    assert oliver.count("food") >= food + 2 - 1  # a daily meal may not have come yet
    assert v.woodlot_stock >= stock - 3  # only the lumberjack takes wood


@pytest.mark.parametrize(
    "replace, jobs, message",
    [
        (('occupation = "toolmaker"', 'occupation = "wizard"'), JOBS_TOML, "wizard"),
        (None, JOBS_TOML.replace('workplace = "farm"', 'workplace = "castle"'), "castle"),
        (None, JOBS_TOML.replace('product = "food"', 'product = "gold"', 1), "gold"),
        (None, JOBS_TOML.replace("wood = 2", "gold = 2"), "gold"),
    ],
)
def test_bad_job_config_fails_at_load(tmp_path, replace, jobs, message):
    path = village_file(tmp_path, jobs, replace)
    with pytest.raises(ValueError, match=message):
        load_village(path)


def test_old_save_without_jobs_loads_and_continues():
    e = default_engine(load_village("three_citizens"))
    e.run(100)
    state = json.loads(json.dumps(engine_state(e)))  # as a save file does: a deep copy
    del state["village"]["jobs"]
    fresh = default_engine(load_village("three_citizens"))
    restore_engine(fresh, state)
    e.run(100)
    fresh.run(100)
    assert golden_digest(fresh) == golden_digest(e)


def test_job_line_describes_the_job():
    rules = Rules()
    jobs = default_jobs(rules)
    assert "+3 food" in job_line(jobs["farmer"], "Farm", rules)
    assert "with a tool" in job_line(jobs["farmer"], "Farm", rules)
    assert "wood left in the forest" in job_line(jobs["lumberjack"], "Forest", rules)
    assert "2 wood into 1 tool" in job_line(jobs["toolmaker"], "Workshop", rules)


def test_observations_carry_the_jobs():
    e = default_engine(load_village("three_citizens"))
    assert e.observe("emma").jobs == e.village.jobs
