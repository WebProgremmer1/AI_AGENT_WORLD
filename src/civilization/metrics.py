"""Numbers that describe what emerged in a run.

Nothing here steers the simulation; it only measures it, so runs with
different minds (scripted vs LLM) or settings can be compared.
"""

from collections import Counter

from pydantic import BaseModel

from civilization.events import Event
from civilization.world import World


class RunMetrics(BaseModel):
    ticks: int
    actions: dict[str, int]  # action kind -> successful count
    rejected: int
    trades: int
    trading_pairs: int
    gifts: int
    messages: int
    starvation_events: int
    wealth_gini: float  # 0 = everyone holds the same, 1 = one agent holds everything
    mean_relationship: float
    strongest_bonds: list[tuple[str, str, int]]
    worst_relations: list[tuple[str, str, int]]


def gini(values: list[int]) -> float:
    if not values or sum(values) == 0:
        return 0.0
    ordered = sorted(values)
    n = len(ordered)
    weighted = sum((i + 1) * v for i, v in enumerate(ordered))
    return round((2 * weighted) / (n * sum(ordered)) - (n + 1) / n, 3)


def compute_metrics(world: World, events: list[Event]) -> RunMetrics:
    done = [e for e in events if e.kind == "action" and e.success]
    kinds = Counter(e.action.split(" ")[0] for e in done)
    trades = [e for e in done if e.action.startswith("accept")]
    pairs = {frozenset((e.agent_id, e.target)) for e in trades}
    wealth = [sum(a.inventory.values()) for a in world.agents.values()]
    feelings = [
        (a.id, other, rel.score)
        for a in world.agents.values()
        for other, rel in a.relationships.items()
    ]
    by_score = sorted(feelings, key=lambda f: f[2])
    return RunMetrics(
        ticks=world.tick,
        actions=dict(sorted(kinds.items())),
        rejected=sum(1 for e in events if e.kind == "action" and not e.success),
        trades=len(trades),
        trading_pairs=len(pairs),
        gifts=kinds.get("give", 0),
        messages=kinds.get("say", 0),
        starvation_events=sum(1 for e in events if e.detail == "is starving"),
        wealth_gini=gini(wealth),
        mean_relationship=round(sum(f[2] for f in feelings) / len(feelings), 2) if feelings else 0,
        strongest_bonds=by_score[::-1][:3],
        worst_relations=[f for f in by_score[:3] if f[2] < 0],
    )


def format_metrics(m: RunMetrics) -> list[str]:
    lines = [
        f"=== emergence report after {m.ticks} ticks ===",
        "actions: " + ", ".join(f"{k} {v}" for k, v in m.actions.items()),
        f"rejected actions: {m.rejected}",
        f"trades: {m.trades} between {m.trading_pairs} pairs; gifts: {m.gifts}; "
        f"messages: {m.messages}",
        f"starvation events: {m.starvation_events}; wealth inequality (Gini): {m.wealth_gini}",
        f"mean relationship score: {m.mean_relationship}",
    ]
    if m.strongest_bonds:
        lines.append(
            "strongest bonds: " + ", ".join(f"{a}->{b} {s}" for a, b, s in m.strongest_bonds)
        )
    if m.worst_relations:
        lines.append(
            "worst relations: " + ", ".join(f"{a}->{b} {s}" for a, b, s in m.worst_relations)
        )
    return lines
