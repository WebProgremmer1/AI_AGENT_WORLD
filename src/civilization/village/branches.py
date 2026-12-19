"""Two independent scripted continuations of the same saved tick."""

import json
import os
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, Field

from civilization.village.engine import VillageEngine, default_engine
from civilization.village.metrics import village_metrics
from civilization.village.model import Village
from civilization.village.saves import check_name, engine_state, read_save, restore_engine
from civilization.village.world_events import EventRequest


class Comparison(BaseModel):
    source: str
    prefix: str = Field(min_length=1, max_length=32)
    days: int = Field(ge=1, le=12)
    delay: int = Field(1, ge=1, le=4000)
    event: EventRequest


def summary(engine: VillageEngine, since: int) -> dict:
    events = engine.events[since:]
    metrics = village_metrics(engine)
    return {
        "food": metrics["totals"]["food"],
        "wood": metrics["totals"]["wood"],
        "tools": metrics["totals"]["tools"],
        "stone": metrics["totals"].get("stone", 0),
        "pantry": engine.village.pantry,
        "forest": engine.village.woodlot_stock,
        "trades": sum(e.type == "trade_accepted" for e in events),
        "hungry_days": sum(e.type == "went_hungry" for e in events),
        "kept": sum(e.type == "contract_kept" for e in events),
        "broken": sum(e.type == "contract_broken" for e in events),
        "job_changes": sum(e.type == "trained" for e in events),
        "trust": sum(r.trust for r in engine.relationships.edges.values()),
    }


def compare(directory: Path, request: Comparison) -> dict:
    """Never use the live runner or a model. Publish complete saves without overwriting."""
    names = [check_name(request.prefix + suffix) for suffix in ("-base", "-event")]
    source = read_save(directory, request.source)
    v = Village.model_validate(source["village"])
    start = v.tick
    ticks = request.days * v.rules.ticks_per_day
    treatment = request.event
    if treatment.start_tick is None:
        treatment = treatment.model_copy(update={"start_tick": start + request.delay})
    if treatment.start_tick > start + ticks:
        raise ValueError("event starts after the comparison ends")
    paths = [directory / f"{n}.json" for n in names]
    if any(p.exists() for p in paths):
        raise FileExistsError("choose a new prefix to keep existing saves")
    results = []
    with TemporaryDirectory(dir=directory) as temp:
        for name, event in zip(names, (None, treatment), strict=True):
            engine = default_engine(v.model_copy(deep=True))
            restore_engine(engine, deepcopy(source))
            engine.branch = {
                "source": request.source,
                "saved_at": source.get("saved_at"),
                "source_policy": source.get("policy_mode"),
                "policy": "mock",
                "start": start,
                "end": start + ticks,
                "event": event.model_dump() if event else None,
                "decision_start": len(engine.decisions),
                "source_model": source.get("model"),
            }
            since = len(engine.events)
            if event:
                engine.schedule_event(event)
            engine.run(ticks)
            results.append({"name": name, "figures": summary(engine, since)})
            (Path(temp) / name).write_text(json.dumps(engine_state(engine)))
        os.link(Path(temp) / names[0], paths[0])
        try:
            os.link(Path(temp) / names[1], paths[1])
        except OSError:
            if paths[0].samefile(Path(temp) / names[0]):
                paths[0].unlink()
            raise
    return {"start": start, "end": start + ticks, "runs": results}


def replay(directory: Path, name: str) -> dict:
    """Replay recorded actions in isolation. No calls, new choices or save writes."""
    from collections import deque

    from civilization.village.actions import Decision
    from civilization.village.observation import Observation
    from civilization.village.policy import RoutinePolicy

    saved = read_save(directory, name)
    branch = saved.get("branch")
    if not branch or branch["end"] != saved["village"]["tick"]:
        raise ValueError("select an original comparison result")
    source = read_save(directory, branch["source"])
    if source.get("saved_at") != branch["saved_at"] or source["village"]["tick"] != branch["start"]:
        raise ValueError("the source save has changed")
    actions = deque(saved["decisions"][branch["decision_start"] :])

    class RecordedPolicy(RoutinePolicy):
        def decide(self, obs: Observation) -> Decision:
            if not actions:
                raise ValueError("recording ended early")
            row = actions.popleft()
            if (row["tick"], row["citizen"]) != (obs.tick, obs.me.id):
                raise ValueError(f"decision order changed at tick {obs.tick}")
            return Decision.model_validate(row["decision"])

    engine = default_engine(Village.model_validate(source["village"]))
    restore_engine(engine, source)
    engine.new_policy = RecordedPolicy
    engine.policies = {cid: RecordedPolicy() for cid in engine.village.citizens}
    if branch["event"]:
        engine.schedule_event(EventRequest.model_validate(branch["event"]))
    engine.run(branch["end"] - branch["start"])
    actual = engine_state(engine)
    for field in ("village", "events", "decisions", "memory"):
        if saved[field] != actual[field]:
            raise ValueError(f"recorded {field} did not match the replay")
    if actions or actual["relationships"]["edges"] != saved["relationships"]["edges"]:
        raise ValueError("unconsumed actions or relationship mismatch")
    return {"tick": engine.village.tick, "events": len(engine.events)}
