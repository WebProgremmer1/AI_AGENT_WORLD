"""Daily reflection: turning a day's memories into a few beliefs (spec §9, step 6).

The mock version is deterministic and uses only the citizen's own memories: the barter
ratios it actually got, and how a drought or harvest changed its own work. Every belief
cites the memories it came from and is stored as an inference, not a fact.
"""

from collections import defaultdict

from civilization.village.memory import BeliefDraft, MemoryRecord, ReflectionContext
from civilization.village.model import Items

MAX_BELIEFS = 3


def _sides(m: MemoryRecord, prefix: str) -> dict[str, int]:
    return {k[len(prefix) :]: int(v) for k, v in m.details.items() if k.startswith(prefix)}


def _unit(item: str) -> str:
    return "tool" if item == "tools" else item


def mock_reflect(ctx: ReflectionContext) -> list[BeliefDraft]:
    drafts: list[BeliefDraft] = []
    pairs: dict[tuple[str, str], list[tuple[int, int, str]]] = defaultdict(list)
    for m in ctx.memories:
        if m.details.get("event_type") != "trade_accepted":
            continue
        gave, got = _sides(m, "gave_"), _sides(m, "got_")
        if len(gave) == 1 and len(got) == 1:
            (g, gn), (t, tn) = next(iter(gave.items())), next(iter(got.items()))
            pairs[(g, t)].append((gn, tn, m.memory_id))
    for (g, t), rows in sorted(pairs.items()):
        gave_n, got_n = sum(r[0] for r in rows), sum(r[1] for r in rows)
        gave, got = Items(**{g: gave_n}).describe(), Items(**{t: got_n}).describe()
        drafts.append(
            BeliefDraft(
                content=f"I traded {gave} for {got} recently: "
                f"about {gave_n / got_n:.1f} {_unit(g)} per {_unit(t)}.",
                source_memory_ids=[r[2] for r in rows],
            )
        )
    farm_work = [
        m
        for m in ctx.memories
        if m.details.get("event_type") == "work_completed" and "food" in m.details
    ]
    for env in ctx.memories:
        kind = env.details.get("env_type")
        if env.details.get("event_type") != "environment_started" or kind not in (
            "drought",
            "harvest",
        ):
            continue
        during = [w for w in farm_work if w.created_tick >= env.created_tick][:5]
        if not during:
            continue
        amounts = [int(w.details["food"]) for w in during]
        drafts.append(
            BeliefDraft(
                content=f"During the {kind} my farm work yielded {min(amounts)} to "
                f"{max(amounts)} food each time.",
                source_memory_ids=[env.memory_id] + [w.memory_id for w in during],
            )
        )
    return drafts[:MAX_BELIEFS]
