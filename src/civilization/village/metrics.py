"""Economic and social metrics, computed from the ledger (spec §12).

Everything here is derived from recorded state: the offers, the event log and the
relationship history. No universal "wealth" number: each resource is shown separately.
"""

from collections import Counter, defaultdict, deque
from typing import TYPE_CHECKING, get_args
from weakref import WeakKeyDictionary

from civilization.village.model import ITEMS, RESOURCES, Contract, OfferStatus

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine
    from civilization.village.events import Event

RECENT_CHANGES = 50
# The page fetches metrics on every tick, so finished agreements are capped: a long run
# would otherwise resend thousands of them several times a second. Open ones are always sent.
RECENT_AGREEMENTS = 50
OPEN_AGREEMENTS = ("pending", "active")


CHRONICLE_LENGTH = 25
CHRONICLE_TYPES = {
    "trade_accepted",
    "contract_kept",
    "contract_broken",
    "environment_started",
    "arrived_in_village",
    "workshop_repaired",
    "trained",
    "ballot_result",
    "sharing_custom",
    "shelter_built",
    "gift_given",
}


class EventTally:
    """Running totals over the append-only event log, so each metrics request reads only
    the events added since the last one instead of the whole history."""

    def __init__(self) -> None:
        self.log: list[Event] | None = None
        self.seen = 0
        self.gifts: list[dict] = []
        self.hungry: Counter[str] = Counter()
        self.pantry_meals = 0
        self.chronicle: deque[dict] = deque(maxlen=CHRONICLE_LENGTH)

    def update(self, events: "list[Event]") -> "EventTally":
        # A loaded save replaces the log, so start again from a different or shorter one.
        if events is not self.log or len(events) < self.seen:
            self.__init__()
            self.log = events
        for e in events[self.seen :]:
            if e.type == "gift_given":
                self.gifts.append(
                    {
                        "giver": e.actor,
                        "receiver": e.target,
                        "items": {k: n for k, n in e.data.items() if k in RESOURCES},
                        "tick": e.tick,
                        "event_id": e.id,
                    }
                )
            elif e.type == "went_hungry":
                self.hungry[e.actor] += 1
            elif e.type == "pantry_meal":
                self.pantry_meals += 1
            if e.type in CHRONICLE_TYPES:
                self.chronicle.append({"tick": e.tick, "id": e.id, "text": e.message})
        self.seen = len(events)
        return self


_tallies: "WeakKeyDictionary[VillageEngine, EventTally]" = WeakKeyDictionary()


def event_tally(engine: "VillageEngine") -> EventTally:
    return _tallies.setdefault(engine, EventTally()).update(engine.events)


def agreement_ledger(contracts: dict[str, Contract]) -> list[dict]:
    """Every open agreement plus the newest finished ones, in creation order."""
    finished = [k.id for k in contracts.values() if k.status not in OPEN_AGREEMENTS]
    recent = set(finished[-RECENT_AGREEMENTS:])
    return [
        k.model_dump() for k in contracts.values() if k.status in OPEN_AGREEMENTS or k.id in recent
    ]


def village_metrics(engine: "VillageEngine") -> dict:
    v = engine.village
    by_status = {status: 0 for status in get_args(OfferStatus)}
    for offer in v.offers.values():
        by_status[offer.status] += 1
    agreement_counts = {
        status: 0 for status in get_args(Contract.model_fields["status"].annotation)
    }
    for contract in v.contracts.values():
        agreement_counts[contract.status] += 1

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

    tally = event_tally(engine)
    hungry = {cid: tally.hungry[cid] for cid in sorted(v.citizens)}

    by_job = {}
    for cid, c in v.citizens.items():
        row = by_job.setdefault(c.occupation, dict.fromkeys((*ITEMS, "citizens", "hungry_days"), 0))
        row["citizens"] += 1
        row["hungry_days"] += hungry[cid]
        for item, n in c.inventory.items():
            row[item] = row.get(item, 0) + n

    changes = []
    for key, rel in engine.relationships.edges.items():
        source, target = key.split("->")
        for ch in rel.history:
            changes.append({"source": source, "target": target, **ch.model_dump()})
    changes.sort(key=lambda c: (c["tick"], c["event_id"]))

    return {
        "by_job": by_job,
        "proposed": len(v.offers),
        "chronicle": list(tally.chronicle),
        "network": [
            {
                "source": key.split("->")[0],
                "target": key.split("->")[1],
                "trust": rel.trust,
                "affinity": rel.affinity,
                "respect": rel.respect,
            }
            for key, rel in sorted(engine.relationships.edges.items())
        ],
        "agreements": agreement_ledger(v.contracts),
        "agreements_total": len(v.contracts),
        "agreements_by_status": agreement_counts,
        "offers_by_status": by_status,
        "exchanges": exchanges,
        "gifts": list(tally.gifts),
        "pantry_meals": tally.pantry_meals,
        "hungry_days": hungry,
        "stocks": {cid: dict(c.inventory) for cid, c in sorted(v.citizens.items())},
        "totals": {
            item: sum(c.count(item) for c in v.citizens.values())
            for item in RESOURCES
            if item in ITEMS
            or "quarry" in v.buildings
            or any(c.count(item) for c in v.citizens.values())
        },
        "woodlot_stock": v.woodlot_stock,
        "relationship_changes": changes[-RECENT_CHANGES:],
    }
