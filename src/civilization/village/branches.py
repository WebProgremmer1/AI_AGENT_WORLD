"""Two independent scripted continuations of the same saved tick."""

import gzip
import hashlib
import json
import os
import re
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, Field

from civilization.village.engine import VillageEngine, default_engine
from civilization.village.metrics import village_metrics
from civilization.village.model import Village
from civilization.village.saves import check_name, engine_state, read_save, restore_engine
from civilization.village.world_events import PERMANENT, RULES_VERSION, EventRequest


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
        "pantry_meals": sum(e.type == "pantry_meal" for e in events),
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
    # Share one immutable, compressed parent across both runs and repeated forks.
    payload = json.dumps(source).encode()
    key = hashlib.sha256(payload).hexdigest()
    parents = directory / ".parents"
    parents.mkdir(exist_ok=True)
    results = []
    with TemporaryDirectory(dir=directory) as temp:
        for name, event in zip(names, (None, treatment), strict=True):
            engine = default_engine(v.model_copy(deep=True))
            restore_engine(engine, deepcopy(source))
            engine.branch = {
                "source": request.source,
                "snapshot": key,
                "saved_at": source.get("saved_at"),
                "source_policy": source.get("policy_mode"),
                "policy": "mock",
                "start": start,
                "end": start + ticks,
                "event": event.model_dump() if event else None,
                "decision_start": len(engine.decisions),
                "answer_start": len(engine.answers),
                "source_model": source.get("model"),
                "rules_version": engine.rules_version,
            }
            since = len(engine.events)
            if event:
                scheduled = engine.schedule_event(event)
            engine.run(ticks)
            results.append({"name": name, "figures": summary(engine, since)})
            (Path(temp) / name).write_text(json.dumps(engine_state(engine)))
        parent = Path(temp) / "parent"
        parent.write_bytes(gzip.compress(payload, compresslevel=3))
        try:
            os.link(parent, parents / key)
        except FileExistsError:
            pass
        os.link(Path(temp) / names[0], paths[0])
        try:
            os.link(Path(temp) / names[1], paths[1])
        except OSError:
            if paths[0].samefile(Path(temp) / names[0]):
                paths[0].unlink()
            raise
    duration = treatment.duration_days * v.rules.ticks_per_day
    available = start + ticks + 1 - scheduled.start_tick
    exposure = (
        None
        if treatment.type in PERMANENT
        else {
            "observed": min(available, scheduled.end_tick - scheduled.start_tick),
            "requested": duration,
            "required_days": (scheduled.start_tick - start + duration - 2) // v.rules.ticks_per_day
            + 1,
            "truncated": available < min(duration, scheduled.end_tick - scheduled.start_tick),
        }
    )
    return {"start": start, "end": start + ticks, "runs": results, "exposure": exposure}


def recorded_rules_version(branch: dict, source: dict) -> int:
    """The rules a comparison ran under. Version 3 onward records it. Before that, a
    version 2 save gives every citizen a food_carry, and a version 1 save gives none."""
    if "rules_version" in branch:
        version = branch["rules_version"]
        if not isinstance(version, int) or not 1 <= version <= RULES_VERSION:
            raise ValueError(f"unknown simulation rules version {version!r}")
        return version
    citizens = source["village"]["citizens"].values()
    return 2 if any("food_carry" in c for c in citizens) else 1


def strip_newer_fields(actual: dict, version: int) -> None:
    """Drop fields added by rules versions after `version`; the recording lacks them."""
    village = actual["village"]
    if version < 4:
        for key in ("groups", "dilemmas", "help_requests", "next_dilemma_id", "next_help_id"):
            village.pop(key, None)
        for message in village.get("messages", []):
            message.pop("report", None)
        for contract in village.get("contracts", {}).values():
            contract.pop("store", None)
    for citizen in village["citizens"].values():
        if version < 4:
            for key in ("group", "drawn_today", "theft_day"):
                citizen.pop(key, None)
            for trait in ("greed", "honesty", "loyalty", "fairness"):
                citizen["traits"].pop(trait, None)
        if version < 3:
            citizen.pop("food_remainder", None)
        if version < 2:
            citizen.pop("food_carry", None)


def replay(directory: Path, name: str) -> dict:
    """Replay recorded actions in isolation. No calls, new choices or save writes."""
    from collections import deque

    from civilization.village.actions import Decision
    from civilization.village.dilemmas import Dilemma
    from civilization.village.observation import Observation
    from civilization.village.policy import RoutinePolicy

    saved = read_save(directory, name)
    branch = saved.get("branch")
    if not branch or branch["end"] != saved["village"]["tick"]:
        raise ValueError("select an original comparison result")
    key = branch.get("snapshot")
    if key is None:  # legacy comparisons still reference the named source
        source = read_save(directory, branch["source"])
    else:
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("invalid parent snapshot id")
        payload = gzip.decompress((directory / ".parents" / key).read_bytes())
        if hashlib.sha256(payload).hexdigest() != key:
            raise ValueError("damaged parent snapshot")
        source = json.loads(payload)
    if source.get("saved_at") != branch["saved_at"] or source["village"]["tick"] != branch["start"]:
        raise ValueError("the source save has changed")
    actions = deque(saved["decisions"][branch["decision_start"] :])
    # Comparisons from before dilemmas recorded no answers.
    answer_start = branch.get("answer_start")
    answers = deque([] if answer_start is None else saved["answers"][answer_start:])

    class RecordedPolicy(RoutinePolicy):
        def decide(self, obs: Observation) -> Decision:
            if not actions:
                raise ValueError("recording ended early")
            row = actions.popleft()
            if (row["tick"], row["citizen"]) != (obs.tick, obs.me.id):
                raise ValueError(f"decision order changed at tick {obs.tick}")
            return Decision.model_validate(row["decision"])

        def answer(self, d: Dilemma) -> tuple[str, str]:
            if not answers:
                raise ValueError("recording ended early")
            row = answers.popleft()
            if (row["tick"], row["citizen"], row["dilemma_id"]) != (
                engine.village.tick,
                d.citizen,
                d.id,
            ):
                raise ValueError(f"answer order changed at tick {engine.village.tick}")
            return row["answer"], row["reason"]

    engine = default_engine(Village.model_validate(source["village"]))
    restore_engine(engine, source)
    engine.new_policy = RecordedPolicy
    engine.rules_version = version = recorded_rules_version(branch, source)
    engine.policies = {cid: RecordedPolicy() for cid in engine.village.citizens}
    if branch["event"]:
        engine.schedule_event(EventRequest.model_validate(branch["event"]))
    engine.run(branch["end"] - branch["start"])
    actual = engine_state(engine)
    # Pre-snapshot branches did not record these fields. Compare exactly
    # the schema they recorded without excluding any modern replay fields.
    if key is None and "fed_days" not in saved["village"]:
        actual["village"].pop("fed_days")
        for citizen in actual["village"]["citizens"].values():
            citizen.pop("return_job")
        for offer in actual["village"]["offers"].values():
            offer.pop("occupations")
    strip_newer_fields(actual, version)
    fields = ("village", "events", "decisions", "memory")
    if "answers" in saved:
        fields += ("answers",)
    for field in fields:
        if saved[field] != actual[field]:
            raise ValueError(f"recorded {field} did not match the replay")
    if actions or answers or actual["relationships"]["edges"] != saved["relationships"]["edges"]:
        raise ValueError("unconsumed actions or relationship mismatch")
    return {"tick": engine.village.tick, "events": len(engine.events)}
