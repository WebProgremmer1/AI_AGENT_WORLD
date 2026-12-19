"""Save and load the complete village as one JSON file per save (spec §13, §14).

A save holds the public world (map, citizens, inventories, needs, activities, offers,
messages, environmental events), the full event log, private memories and relationships,
and each policy's own state, so a restored mock run continues exactly as the original.
Model calls still in flight are not saved: those citizens resume idle.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from civilization.village.events import Event
from civilization.village.memory import MemoryBook
from civilization.village.model import Village
from civilization.village.relationships import RelationshipBook

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

SAVE_VERSION = 1
SAVE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def check_name(name: str) -> str:
    if not SAVE_NAME.fullmatch(name):
        raise ValueError(
            f"a save name is 1-40 letters, digits, dashes or underscores (got {name!r})"
        )
    return name


def engine_state(engine: "VillageEngine") -> dict:
    return {
        "version": SAVE_VERSION,
        "saved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": engine.model,
        "decisions": list(engine.decisions),
        "branch": engine.branch,
        "policy_mode": engine.policy_mode,
        "village": engine.village.model_dump(mode="json"),
        "events": [e.model_dump(mode="json") for e in engine.events],
        "next_event_id": engine._next_id,
        "relationships": engine.relationships.model_dump(mode="json"),
        "memory": engine.memory.model_dump(mode="json"),
        "policies": {
            cid: p.state() if hasattr(p, "state") else None
            for cid, p in sorted(engine.policies.items())
        },
        "budget": engine.budget.state() if engine.budget is not None else None,
    }


def restore_engine(engine: "VillageEngine", data: dict) -> None:
    """Replace the engine's whole state with a save. Raises ValueError if it doesn't fit."""
    if data.get("version") != SAVE_VERSION:
        raise ValueError(f"unsupported save version {data.get('version')!r}")
    village = Village.model_validate(data["village"])
    if set(village.citizens) != set(engine.policies):
        raise ValueError(
            f"the save's citizens {sorted(village.citizens)} don't match this village's "
            f"{sorted(engine.policies)}"
        )
    for c in village.citizens.values():
        if c.activity.type == "thinking":  # its model call wasn't saved
            c.activity.type = "idle"
    engine.discard_pending()
    engine.decisions = list(data.get("decisions", []))
    engine.last_observation.clear()
    engine.branch = data.get("branch")
    engine.village = village
    engine._walls = village.walls()
    engine.events = [Event.model_validate(e) for e in data["events"]]
    engine._next_id = int(data["next_event_id"])
    engine.relationships = RelationshipBook.model_validate(data["relationships"])
    engine.memory = MemoryBook.model_validate(data["memory"])
    if data.get("policy_mode") == engine.policy_mode:
        for cid, state in (data.get("policies") or {}).items():
            policy = engine.policies.get(cid)
            if state is not None and hasattr(policy, "load_state"):
                policy.load_state(state)
        if data.get("budget") is not None and engine.budget is not None:
            engine.budget.load_state(data["budget"])


def write_save(engine: "VillageEngine", directory: Path, name: str) -> Path:
    path = Path(directory) / f"{check_name(name)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(engine_state(engine)))
    tmp.replace(path)  # never leave a half-written save behind
    return path


def read_save(directory: Path, name: str) -> dict:
    path = Path(directory) / f"{check_name(name)}.json"
    if not path.is_file():
        raise FileNotFoundError(f"no save named {name!r}")
    return json.loads(path.read_text())


def list_saves(directory: Path) -> list[dict]:
    saves = []
    for path in sorted(Path(directory).glob("*.json")):
        if not SAVE_NAME.fullmatch(path.stem):
            continue
        try:
            data = json.loads(path.read_text())
            village = data["village"]
            tpd = village.get("rules", {}).get("ticks_per_day", 40)
            saves.append(
                {
                    "name": path.stem,
                    "tick": village["tick"],
                    "day": village["tick"] // tpd,
                    "ticks_per_day": tpd,
                    "saved_at": data.get("saved_at", ""),
                    "policy_mode": data.get("policy_mode", ""),
                }
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue  # an unreadable file isn't offered for loading
    return saves
