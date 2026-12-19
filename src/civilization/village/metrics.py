"""Economic and social metrics, computed from the ledger (spec §12).

Everything here is derived from recorded state: the offers, the event log and the
relationship history. No universal "wealth" number: each resource is shown separately.
"""

from collections import defaultdict
from typing import TYPE_CHECKING, get_args

from civilization.village.model import ITEMS, OfferStatus

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

RECENT_CHANGES = 50


def village_metrics(engine: "VillageEngine") -> dict:
    v = engine.village
    by_status = {status: 0 for status in get_args(OfferStatus)}
    for offer in v.offers.values():
        by_status[offer.status] += 1

    # Completed exchanges grouped by resource pair (single-item sides only), named in
    # alphabetical order so both directions of the same pair are counted together.
    pairs: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    mixed = 0
    for offer in v.offers.values():
        if offer.status != "accepted":
            continue
        a, b = offer.gives.nonzero(), offer.requests.nonzero()
        if len(a) != 1 or len(b) != 1 or a.keys() == b.keys():
            mixed += 1
            continue
        (ia, na), (ib, nb) = next(iter(a.items())), next(iter(b.items()))
        first, second = sorted((ia, ib))
        row = pairs[(first, second)]
        row[ia] += na
        row[ib] += nb
        row["count"] += 1
    exchanges = [
        {
            "pair": f"{first}/{second}",
            first: row[first],
            second: row[second],
            "ratio": round(row[second] / row[first], 2),
            "unit": f"{second} per {first}",
            "count": row["count"],
        }
        for (first, second), row in sorted(pairs.items())
    ]
    if mixed:
        exchanges.append({"pair": "mixed", "count": mixed})

    gifts = [
        {
            "giver": e.actor,
            "receiver": e.target,
            "items": {k: n for k, n in e.data.items() if k in ITEMS},
            "tick": e.tick,
            "event_id": e.id,
        }
        for e in engine.events
        if e.type == "gift_given"
    ]
    hungry = {cid: 0 for cid in sorted(v.citizens)}
    for e in engine.events:
        if e.type == "went_hungry" and e.actor in hungry:
            hungry[e.actor] += 1

    changes = []
    for key, rel in engine.relationships.edges.items():
        source, target = key.split("->")
        for ch in rel.history:
            changes.append({"source": source, "target": target, **ch.model_dump()})
    changes.sort(key=lambda c: (c["tick"], c["event_id"]))

    return {
        "offers_by_status": by_status,
        "exchanges": exchanges,
        "gifts": gifts,
        "hungry_days": hungry,
        "stocks": {cid: dict(c.inventory) for cid, c in sorted(v.citizens.items())},
        "totals": {item: sum(c.count(item) for c in v.citizens.values()) for item in ITEMS},
        "woodlot_stock": v.woodlot_stock,
        "relationship_changes": changes[-RECENT_CHANGES:],
    }
