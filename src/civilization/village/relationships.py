"""Directional relationships: how one citizen sees another (spec §8).

Scores change only from resolved events, under a few transparent rules, and only for the
people involved. Every change records its reason and source event, and an event can never
change the same score twice. Lawful refusals, counters, expiries and withdrawals change
nothing: turning down a barter offer is not a betrayal.
"""

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from civilization.village.events import Event
from civilization.village.model import Items, Village

if TYPE_CHECKING:
    from civilization.village.memory import MemoryBook

Dimension = Literal["trust", "affinity", "respect"]
LIMIT = 100
FAIR = 0.6  # fairness at which a former member blames the leader, not the one who left


def blames_leader(memory: "MemoryBook | None", village: Village, member: str, leaver: str) -> bool:
    """A fair-minded member who remembers a ruling against the leaver blames the leader,
    not the leaver (their own traits and memories; nothing stored in the event)."""
    if memory is None or village.citizens[member].traits.fairness < FAIR:
        return False
    return any(
        m.details.get("event_type") == "ruling_announced" and m.details.get("suspect") == leaver
        for m in memory.of(member)
    )


class RelationshipChange(BaseModel):
    event_id: int
    tick: int
    dimension: Dimension
    delta: int
    reason: str


class Relationship(BaseModel):
    trust: int = 0
    affinity: int = 0
    respect: int = 0
    history: list[RelationshipChange] = []


def label(rel: Relationship) -> str:
    """A display label derived from the scores. Behaviour never depends on it."""
    if rel.affinity >= 20 and rel.trust >= 5:
        return "friend"
    if rel.trust >= 10:
        return "trusted partner"
    if rel.affinity <= -20:
        return "rival"
    if rel.trust <= -10:
        return "distrustful"
    if rel.trust or rel.affinity or rel.respect or rel.history:
        return "acquaintance"
    return "stranger"


# Survival events (docs/survival.md): (who feels it, toward whom, dimension, change, reason).
# Each reaches only the two villagers the event names: nobody else's opinion changes.
SURVIVAL_REACTIONS: dict[str, tuple[tuple[str, str, Dimension, int, str], ...]] = {
    "shelter_given": (
        ("target", "actor", "affinity", 8, "{actor} took me in out of the cold"),
        ("target", "actor", "trust", 3, "{actor} took me in out of the cold"),
    ),
    "shelter_refused": (
        ("target", "actor", "affinity", -4, "{actor} would not take me in from the cold"),
    ),
    "stash_found": (("actor", "target", "trust", -8, "I found food {target} had hidden"),),
    "treated": (
        ("target", "actor", "affinity", 8, "{actor} treated my fever"),
        ("target", "actor", "trust", 4, "{actor} treated my fever"),
    ),
    "cared_for": (("target", "actor", "affinity", 6, "{actor} looked after me while I was sick"),),
    "ration_objected": (("actor", "target", "affinity", -3, "{target} cut our rations"),),
    "store_shared": (("target", "actor", "trust", 3, "{actor} handed food to our store"),),
}


class RelationshipBook(BaseModel):
    edges: dict[str, Relationship] = {}  # "source->target"
    processed: set[str] = set()  # "event_id:source->target:dimension"

    def get(self, source: str, target: str) -> Relationship:
        return self.edges.get(f"{source}->{target}", Relationship())

    def toward(self, source: str) -> dict[str, Relationship]:
        prefix = f"{source}->"
        return {k[len(prefix) :]: r for k, r in self.edges.items() if k.startswith(prefix)}

    def apply_event(
        self, event: Event, village: Village, memory: "MemoryBook | None" = None
    ) -> list[tuple[str, str, RelationshipChange]]:
        """Apply the rules for one logged event. Returns the changes actually made. The
        memory book, when given, lets a reaction depend on what each villager remembers."""
        r = village.rules
        planned: list[tuple[str, str, Dimension, int, str]] = []
        if event.type in {"contact_greeted", "contact_threatened"} and event.actor and event.target:
            delta = 4 if event.type == "contact_greeted" else -18
            planned.append((event.target, event.actor, "trust", delta, event.message))
        elif (
            event.type == "clan_investigation"
            and event.data.get("finding") == "contradicted"
            and event.actor
            and event.target
            and event.actor != event.target
        ):
            planned.append(
                (
                    event.actor,
                    event.target,
                    "trust",
                    -8,
                    "The evidence contradicted this citizen's accusation",
                )
            )
        elif event.type == "gift_given" and event.actor and event.target:
            what = Items(**{k: v for k, v in event.data.items() if k in Items.model_fields})
            giver = village.citizens[event.actor].name
            planned.append(
                (
                    event.target,
                    event.actor,
                    "affinity",
                    r.gift_affinity,
                    f"{giver} gave me {what.describe()} as a gift",
                )
            )
        elif event.type == "help_given" and event.actor and event.target:
            helper = village.citizens[event.actor].name
            reason = f"{helper} gave me food when I asked"
            planned.append((event.target, event.actor, "affinity", r.gift_affinity, reason))
            planned.append((event.target, event.actor, "trust", 2, reason))
        elif event.type == "help_refused" and event.actor and event.target:
            helper = village.citizens[event.actor].name
            reason = f"{helper} would not help when I asked"
            planned.append((event.target, event.actor, "affinity", -2, reason))
        elif event.type == "trade_accepted" and event.actor and event.target:
            offer = village.offers.get(str(event.data.get("offer_id", "")))
            if offer is not None:
                accepter, proposer = event.actor, event.target
                # Older saves have per-dimension keys only. A processed trust
                # entry already covers the whole exchange, including zero respect.
                if f"{event.id}:{accepter}->{proposer}:trust" in self.processed:
                    return []
                for me, them, they_gave in (
                    (accepter, proposer, offer.gives),
                    (proposer, accepter, offer.requests),
                ):
                    name = village.citizens[them].name
                    planned.append(
                        (me, them, "trust", r.trade_trust, f"{name} completed a trade with me")
                    )
                    role = offer.occupations.get(them, village.citizens[them].occupation)
                    product = village.jobs[role].product
                    if product and getattr(they_gave, product) > 0:
                        planned.append(
                            (
                                me,
                                them,
                                "respect",
                                r.own_product_respect,
                                f"{name} traded me {product} they produced",
                            )
                        )
        elif event.type == "denied" and event.actor and event.target:
            if event.data.get("trusted_witness"):
                name = village.citizens[event.actor].name
                reason = f"{name} denied what a witness I trust saw"
                planned.append((event.target, event.actor, "trust", -5, reason))
        elif event.type == "ruling_announced" and event.actor and event.target:
            delta = {"bar": -3, "expel": -3, "forgive": 3}.get(str(event.data.get("ruling")), 0)
            if delta:
                leader = village.citizens[event.actor].name
                verb = "forgave me" if delta > 0 else "punished me"
                planned.append((event.target, event.actor, "trust", delta, f"{leader} {verb}"))
        elif event.type == "changed_sides" and event.actor:
            leaver = village.citizens[event.actor]
            old = str(event.data.get("old_leader", ""))
            for m in str(event.data.get("former", "")).split(","):
                if m not in village.citizens:
                    continue
                if m != old and blames_leader(memory, village, m, leaver.id):
                    if old in village.citizens:
                        reason = f"{village.citizens[old].name}'s ruling drove {leaver.name} out"
                        planned.append((m, old, "trust", -3, reason))
                    continue
                loyalty = village.citizens[m].traits.loyalty
                reason = f"{leaver.name} left our group"
                if round(6 * loyalty):
                    planned.append((m, leaver.id, "trust", -round(6 * loyalty), reason))
                if round(4 * loyalty):
                    planned.append((m, leaver.id, "affinity", -round(4 * loyalty), reason))
        elif event.type in ("contract_kept", "contract_broken") and event.actor and event.target:
            contract = village.contracts.get(str(event.data.get("contract_id")))
            if contract and contract.outcome_event == event.id:
                kept = event.type == "contract_kept"
                delta = r.trade_trust if kept else r.broken_promise_trust
                name = village.citizens[event.actor].name
                reason = f"{name} {'kept' if kept else 'broke'} agreement {contract.id}"
                planned.append((event.target, event.actor, "trust", delta, reason))
        if event.actor and event.target and event.actor in village.citizens:
            for who, other, dim, delta, text in SURVIVAL_REACTIONS.get(event.type, ()):
                names = {
                    "actor": village.citizens[event.actor].name,
                    "target": village.citizens[event.target].name,
                }
                source = event.actor if who == "actor" else event.target
                target = event.target if other == "target" else event.actor
                planned.append((source, target, dim, delta, text.format(**names)))
        changes = []
        for source, target, dim, delta, reason in planned:
            key = f"{event.id}:{source}->{target}:{dim}"
            if key in self.processed:
                continue
            self.processed.add(key)
            rel = self.edges.setdefault(f"{source}->{target}", Relationship())
            old = getattr(rel, dim)
            new = max(-LIMIT, min(LIMIT, old + delta))
            setattr(rel, dim, new)
            change = RelationshipChange(
                event_id=event.id, tick=event.tick, dimension=dim, delta=new - old, reason=reason
            )
            rel.history.append(change)
            changes.append((source, target, change))
        return changes
