"""Observe scripted decisions without changing them, or meter actual model calls."""

from dataclasses import dataclass
from time import perf_counter

from civilization.config import load_settings
from civilization.village.actions import Decision
from civilization.village.factory import build_village
from civilization.village.memory import BeliefDraft, ReflectionContext
from civilization.village.metrics import village_metrics
from civilization.village.observation import Observation
from civilization.village.orchestrator import routine_decision, triggers
from civilization.village.policy import Policy


class CallCounter:
    def __init__(self, inner: Policy, max_calls_per_day: int = 20) -> None:
        self.inner = inner
        self.limit = max_calls_per_day
        self.raw_calls = self.capped_calls = self.reflections = self.decisions = self.today = 0
        self.prev: Observation | None = None
        self.last: Decision | None = None

    def decide(self, obs: Observation) -> Decision:
        self.decisions += 1
        if not self.prev or obs.day != self.prev.day:
            self.today = 0
        if triggers(self.prev, self.last, obs) or routine_decision(self.last, obs) is None:
            self.raw_calls += 1
            self.today += 1
            self.capped_calls += int(self.today <= self.limit)
        self.prev = obs
        self.last = self.inner.decide(obs)
        return self.last

    def reflect(self, ctx: ReflectionContext) -> list[BeliefDraft]:
        self.reflections += 1
        return self.inner.reflect(ctx)

    def state(self) -> dict:
        return self.inner.state()

    def load_state(self, data: dict) -> None:
        self.inner.load_state(data)


@dataclass
class ScalingRow:
    village: str
    citizens: int
    days: int
    ticks: int
    policy: str
    decisions: int
    llm_calls: int
    llm_calls_capped: int
    reflections: int
    mean_tick_ms: float
    max_tick_ms: float
    offers: dict[str, int]
    gifts: int
    hungry_days: int
    forest: int
    inventories: dict[str, dict[str, int]]


def run_scaling(
    village: str, days: int, policy: str = "mock", *, remaining: int | None = None
) -> ScalingRow:
    if days < 1:
        raise ValueError("days must be positive")
    engine, budget = build_village(policy, village, background_decisions=False)
    limit = load_settings().calls_per_citizen_day
    if budget and remaining is not None:
        budget.max_calls = remaining
    counters = {cid: CallCounter(p, limit) for cid, p in engine.policies.items()}
    engine.policies.update(counters)
    v = engine.village
    times = []
    try:
        for _ in range(days * v.rules.ticks_per_day):
            if budget and budget.exhausted:
                break
            start = perf_counter()
            engine.step()
            times.append((perf_counter() - start) * 1000)
        m = village_metrics(engine)
        reflections = sum(p.reflections for p in counters.values())
        raw = sum(p.raw_calls for p in counters.values()) + reflections
        capped = sum(p.capped_calls for p in counters.values()) + reflections
        return ScalingRow(
            village,
            len(v.citizens),
            v.day,
            v.tick,
            policy,
            sum(p.decisions for p in counters.values()),
            budget.calls if budget else raw,
            budget.calls if budget else capped,
            reflections,
            sum(times) / max(1, len(times)),
            max(times, default=0),
            m["offers_by_status"],
            len(m["gifts"]),
            sum(m["hungry_days"].values()),
            v.woodlot_stock,
            m["stocks"],
        )
    finally:
        engine.close()


def format_report(rows: list[ScalingRow]) -> str:
    lines = [
        "Mock calls are estimates including reflections. LLM calls are actual.",
        "village policy citizens days ticks decisions calls capped reflections mean_ms max_ms "
        "accepted rejected countered expired gifts hungry_days forest",
    ]
    for r in rows:
        counts = " ".join(
            str(r.offers[k]) for k in ("accepted", "rejected", "countered", "expired")
        )
        lines.append(
            f"{r.village} {r.policy} {r.citizens} {r.days} {r.ticks} {r.decisions} "
            f"{r.llm_calls} {r.llm_calls_capped} {r.reflections} {r.mean_tick_ms:.3f} "
            f"{r.max_tick_ms:.3f} {counts} {r.gifts} {r.hungry_days} {r.forest}"
        )
    for r in rows:
        lines.append(f"{r.village} inventories: {r.inventories}")
    return "\n".join(lines)


def run_report(names: list[str], days: int, policy: str) -> str:
    left = load_settings().max_llm_calls if policy == "llm" else None
    rows = []
    for name in names:
        if left is not None and left <= 0:
            break
        row = run_scaling(name.strip(), days, policy, remaining=left)
        rows.append(row)
        if left is not None:
            left -= row.llm_calls
    return format_report(rows) + ("\nShared call budget exhausted." if left == 0 else "")
