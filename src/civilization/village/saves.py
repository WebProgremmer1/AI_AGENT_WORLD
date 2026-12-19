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
    state = engine_state(engine)
    tmp.write_text(json.dumps(state))
    tmp.replace(path)  # never leave a half-written save behind
    _write_meta(path, _summary(path.stem, state))
    return path


def read_save(directory: Path, name: str) -> dict:
    path = Path(directory) / f"{check_name(name)}.json"
    if not path.is_file():
        raise FileNotFoundError(f"no save named {name!r}")
    return json.loads(path.read_text())


# A small summary beside each save, so listing never parses saves of several megabytes.
# It records the save's size and modification time and is trusted only while both still
# match. Otherwise (older saves, comparison branches, files copied by hand) the save is
# read once and the summary is rewritten. Losing the folder only costs one slow listing.
META_DIR = ".meta"


def _summary(name: str, data: dict) -> dict:
    village = data["village"]
    tpd = village.get("rules", {}).get("ticks_per_day", 40)
    return {
        "name": name,
        "tick": village["tick"],
        "day": village["tick"] // tpd,
        "ticks_per_day": tpd,
        "saved_at": data.get("saved_at", ""),
        "policy_mode": data.get("policy_mode", ""),
    }


def _meta_path(save: Path) -> Path:
    return save.parent / META_DIR / save.name


def _write_meta(save: Path, summary: dict) -> None:
    """Best effort: a missing or failed summary only makes the next listing slower."""
    try:
        stat = save.stat()
        meta = _meta_path(save)
        meta.parent.mkdir(exist_ok=True)
        tmp = meta.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "summary": summary})
        )
        tmp.replace(meta)
    except OSError:
        pass


def _cached_summary(save: Path) -> dict | None:
    try:
        stat = save.stat()
        meta = json.loads(_meta_path(save).read_text())
        if meta["size"] == stat.st_size and meta["mtime_ns"] == stat.st_mtime_ns:
            return meta["summary"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def list_saves(directory: Path) -> list[dict]:
    saves = []
    for path in sorted(Path(directory).glob("*.json")):
        if not SAVE_NAME.fullmatch(path.stem):
            continue
        summary = _cached_summary(path)
        if summary is None:
            try:
                summary = _summary(path.stem, json.loads(path.read_text()))
            except (OSError, ValueError, KeyError, TypeError):
                continue  # an unreadable file isn't offered for loading
            _write_meta(path, summary)
        saves.append(summary)
    return saves
