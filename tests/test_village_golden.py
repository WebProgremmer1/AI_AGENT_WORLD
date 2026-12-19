"""The three-citizen village is frozen: later refactors must not change its mock run."""

import hashlib

import pytest
from village_helpers import golden_digest

from civilization.village.engine import default_engine
from civilization.village.metrics import village_metrics
from civilization.village.model import BUNDLED_VILLAGES, load_village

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


def test_bundled_names_and_paths_load():
    assert set(load_village("three_citizens").citizens) == {"emma", "arthur", "oliver"}
    assert "three_citizens" in BUNDLED_VILLAGES and "default_village" in BUNDLED_VILLAGES
    with pytest.raises(FileNotFoundError, match="nowhere"):
        load_village("nowhere")


def test_three_citizen_mock_run_is_unchanged():
    engine = default_engine(load_village("three_citizens"))
    engine.run(12 * 40)
    m = village_metrics(engine)
    assert m["offers_by_status"] == GOLDEN_OFFERS
    assert {c.id: c.inventory for c in engine.village.citizens.values()} == GOLDEN_INVENTORIES
    assert hashlib.sha256(repr(golden_digest(engine)).encode()).hexdigest() == GOLDEN_SHA
