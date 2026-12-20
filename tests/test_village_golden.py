"""The three-citizen village is frozen: later refactors must not change its mock run."""

import hashlib
import tomllib
from importlib import resources

import pytest
from village_helpers import golden_digest

from civilization.village.engine import default_engine
from civilization.village.metrics import village_metrics
from civilization.village.model import BUNDLED_VILLAGES, Traits, load_village

# Recorded once, on the engine before the M4 refactor (12 days of the mock policy).
GOLDEN_OFFERS = {
    "pending": 1,
    "accepted": 19,
    "rejected": 3,
    "countered": 0,
    "cancelled": 0,
    "expired": 3,
}
GOLDEN_INVENTORIES = {
    "emma": {"food": 114, "wood": 12, "tools": 0},
    "arthur": {"food": 3, "wood": 20, "tools": 3},
    "oliver": {"food": 12, "wood": 0, "tools": 2},
}
GOLDEN_SHA = "b3c736307c8726debfcdfae41e04afd834433584106de64581095e3d2691d4f5"
# Recorded once, from the first version 4 run (groups, stores, help, theft, rulings).
GOLDEN_SHA_V4 = "3beedd86c0737bda859bacb7de54e3bd34da34c94db49c9603fd4b7435c0d58b"


def test_bundled_names_and_paths_load():
    assert set(load_village("three_citizens").citizens) == {"emma", "arthur", "oliver"}
    assert "three_citizens" in BUNDLED_VILLAGES and "default_village" in BUNDLED_VILLAGES
    with pytest.raises(FileNotFoundError, match="nowhere"):
        load_village("nowhere")


def test_three_citizen_mock_run_is_unchanged():
    engine = default_engine(load_village("three_citizens"))
    engine.rules_version = 3  # the golden ledger guards the version 3 rules
    engine.run(12 * 40)
    m = village_metrics(engine)
    assert m["offers_by_status"] == GOLDEN_OFFERS
    assert {c.id: c.inventory for c in engine.village.citizens.values()} == GOLDEN_INVENTORIES
    assert hashlib.sha256(repr(golden_digest(engine)).encode()).hexdigest() == GOLDEN_SHA


def test_three_citizen_v4_run_is_frozen():
    engine = default_engine(load_village("three_citizens"))
    engine.rules_version = 4  # the second ledger guards the current rules
    engine.run(12 * 40)
    assert hashlib.sha256(repr(golden_digest(engine)).encode()).hexdigest() == GOLDEN_SHA_V4


def test_new_traits_default_for_old_saves():
    traits = Traits(
        generosity=0.5, sociability=0.5, ambition=0.5, risk_tolerance=0.5, curiosity=0.5
    )
    assert (traits.greed, traits.honesty, traits.loyalty, traits.fairness) == (0.5,) * 4


def test_bundled_villagers_have_all_traits():
    keys = {
        "generosity", "sociability", "ambition", "risk_tolerance", "curiosity",
        "greed", "honesty", "loyalty", "fairness",
    }  # fmt: skip
    for name in BUNDLED_VILLAGES:
        path = resources.files("civilization.village") / f"{name}.toml"
        data = tomllib.loads(path.read_text())
        assert data["citizens"], name
        for citizen in data["citizens"]:
            assert set(citizen["traits"]) == keys, (name, citizen["name"])
