"""Save and load the complete village as one JSON file per save (spec §13, §14).

A save holds the public world (map, citizens, inventories, needs, activities, offers,
messages, environmental events), the full event log, private memories and relationships,
and each policy's own state, so a restored mock run continues exactly as the original.
Model calls still in flight are not saved: those citizens resume idle.
"""

import json
import os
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
        "answers": list(engine.answers),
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
    engine.answers = list(data.get("answers", []))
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
    stat = tmp.stat()  # renaming keeps the file's identity, and nothing else can change it
    tmp.replace(path)  # never leave a half-written save behind
    _write_meta(path, _summary(path.stem, state), stat)
    return path


def read_save(directory: Path, name: str) -> dict:
    path = Path(directory) / f"{check_name(name)}.json"
    if not path.is_file():
        raise FileNotFoundError(f"no save named {name!r}")
    return json.loads(path.read_text())


# A small summary beside each save, so listing never parses saves of several megabytes.
# It records the identity (inode, size and modification time) of the exact file it was
# made from and is trusted only while all three still match and its fields are valid.
# Otherwise (older saves, comparison branches, files copied by hand, a save replaced while
# it was being listed) the save is read once and the summary is rewritten. Losing the
# folder only costs one slow listing.
META_DIR = ".meta"
SUMMARY_FIELDS = {"name", "tick", "day", "ticks_per_day", "saved_at", "policy_mode"}


def _is_count(value: object) -> bool:
    return type(value) is int and value >= 0


def _summary(name: str, data: dict) -> dict:
    """Raises ValueError for a save whose figures can't be summarised."""
    village = data["village"]
    tick = village["tick"]
    tpd = village.get("rules", {}).get("ticks_per_day", 40)
    if not _is_count(tick) or not _is_count(tpd) or tpd == 0:
        raise ValueError(f"save {name!r} has an invalid tick or day length")
    saved_at, policy_mode = data.get("saved_at") or "", data.get("policy_mode") or ""
    if not isinstance(saved_at, str) or not isinstance(policy_mode, str):
        raise ValueError(f"save {name!r} has invalid details")
    return {
        "name": name,
        "tick": tick,
        "day": tick // tpd,
        "ticks_per_day": tpd,
        "saved_at": saved_at,
        "policy_mode": policy_mode,
    }


def _valid_summary(name: str, summary: object) -> bool:
    if not isinstance(summary, dict) or set(summary) != SUMMARY_FIELDS:
        return False
    tick, tpd = summary["tick"], summary["ticks_per_day"]
    return (
        summary["name"] == name
        and _is_count(tick)
        and _is_count(tpd)
        and tpd > 0
        and summary["day"] == tick // tpd
        and isinstance(summary["saved_at"], str)
        and isinstance(summary["policy_mode"], str)
    )


def _identity(stat: os.stat_result) -> dict:
    return {"ino": stat.st_ino, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _meta_path(save: Path) -> Path:
    return save.parent / META_DIR / save.name


def _write_meta(save: Path, summary: dict, stat: os.stat_result) -> None:
    """Best effort: a missing or failed summary only makes the next listing slower.
    `stat` must describe the file the summary was made from, not whatever is there now."""
    try:
        meta = _meta_path(save)
        meta.parent.mkdir(exist_ok=True)
        tmp = meta.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(_identity(stat) | {"summary": summary}))
        tmp.replace(meta)
    except OSError:
        pass


def _cached_summary(save: Path) -> dict | None:
    try:
        identity = _identity(save.stat())
        meta = json.loads(_meta_path(save).read_text())
        if all(meta[key] == value for key, value in identity.items()):
            if _valid_summary(save.stem, meta["summary"]):
                return meta["summary"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _read_summary(path: Path) -> tuple[dict, os.stat_result]:
    """Summarise a save from one open file, with that same file's identity."""
    with path.open("rb") as file:
        stat = os.fstat(file.fileno())
        data = json.loads(file.read())
    return _summary(path.stem, data), stat


def list_saves(directory: Path) -> list[dict]:
    saves = []
    for path in sorted(Path(directory).glob("*.json")):
        if not SAVE_NAME.fullmatch(path.stem):
            continue
        summary = _cached_summary(path)
        if summary is None:
            try:
                summary, stat = _read_summary(path)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue  # an unreadable or malformed file isn't offered for loading
            _write_meta(path, summary, stat)
        saves.append(summary)
    return saves
