"""Private memory for village citizens (spec §9).

Each citizen remembers the logged events they took part in, in their own words, with the
event IDs as sources. What other people said is kept as a reported statement, never as a
fact, and beliefs formed by reflection are labelled as inferences citing the memories they
came from. Everything is bounded: a working window of recent memories, a capped long-term
store ranked by salience, and a capped set of beliefs. The full event log stays separate.
"""

import math
from typing import Literal

from pydantic import BaseModel

from civilization.village.events import Event
from civilization.village.model import RESOURCES, Items, Village

WORKING_SIZE = 8
EPISODIC_CAP = 200
BELIEF_CAP = 20
EPISODIC_MIN_SALIENCE = 0.5
RECALL_EPISODIC = 5
RECALL_BELIEFS = 3

SALIENCE: dict[str, float] = {
    "first_contact": 0.95,
    "contact_met": 0.78,
    "contact_greeted": 0.7,
    "contact_threatened": 0.9,
    "contact_warning": 0.73,
    "landmark_discovered": 0.65,
    "pass_opened": 0.82,
    "contract_kept": 0.8,
    "contract_broken": 0.95,
    "contract_active": 0.8,
    "trained": 0.7,
    "gift_given": 0.85,
    "shelter_given": 0.85,
    "shelter_refused": 0.8,
    "stash_found": 0.9,
    "treated": 0.85,
    "cared_for": 0.8,
    "fell_ill": 0.75,
    "ration_policy": 0.7,
    "ration_objected": 0.6,
    "trade_accepted": 0.7,
    "trade_rejected": 0.55,
    "trade_countered": 0.55,
    "trade_proposed": 0.4,
    "trade_cancelled": 0.4,
    "trade_expired": 0.5,
    "went_hungry": 0.8,
    "help_requested": 0.6,
    "help_given": 0.85,
    "help_refused": 0.85,
    "food_stolen": 0.9,
    "accused": 0.9,
    "admitted": 0.85,
    "denied": 0.85,
    "ruling_announced": 0.9,
    "complaint_unheard": 0.8,
    "environment_started": 0.9,
    "environment_ended": 0.9,
    "message_delivered": 0.6,
    "message_sent": 0.4,
    "rejected": 0.5,
    "work_failed": 0.5,
    "decision_failed": 0.3,
    "tool_broke": 0.4,
    "work_completed": 0.2,
    "daily_meal": 0.1,
}
# Events nobody needs to remember: movement, waiting, bookkeeping.
NOT_REMEMBERED = {
    "food_missing_noticed",  # the leader's discovery is a witness memory
    "infected",  # nobody, the villager included, knows a fever is incubating
    "house_heated",  # routine, every cold morning
    "chill",
    "preserve_started",
    "repair_started",
    "insulate_started",
    "dilemma_posed",
    "dilemma_answered",
    "dilemma_expired",
    "dilemma_failed",
    "wait_started",
    "move_started",
    "arrived",
    "rested",
    "rest_started",
    "work_started",
    "new_day",
    "regrowth",
    "goal_changed",
    "reflected",
    "environment_scheduled",
    "decision_discarded",
}
PUBLIC = {
    "pass_opened",
    "environment_started",
    "environment_ended",
    "ballot_result",
    "shelter_built",
    "workshop_repaired",
    "sharing_custom",
    "ruling_announced",  # a claim everyone hears; the theft itself stays hidden
    "changed_sides",  # everyone learns that it happened, not why
    "season_warning",  # the weather and the coming winter are plain to all
    "season",
}
JUSTICE = {"accused", "admitted", "denied", "ruling_announced", "complaint_unheard"}

Kind = Literal["working", "episodic", "semantic"]
Provenance = Literal["personally_observed", "reported_statement", "inference"]


class MemoryRecord(BaseModel):
    memory_id: str
    agent_id: str
    kind: Kind
    content: str
    source_event_ids: list[int] = []
    source_memory_ids: list[str] = []
    created_tick: int
    participants: list[str] = []
    tags: list[str] = []
    salience: float
    provenance: Provenance
    confidence: float = 1.0
    details: dict[str, int | str] = {}  # structured facts for reflection (e.g. gave_wood)


class Recall(BaseModel):
    working: list[MemoryRecord] = []
    episodic: list[MemoryRecord] = []
    beliefs: list[MemoryRecord] = []


class BeliefDraft(BaseModel):
    content: str
    source_memory_ids: list[str]


class ReflectionContext(BaseModel):
    citizen_id: str
    name: str
    day: int
    memories: list[MemoryRecord]
    personality: str = ""


class MemoryBook(BaseModel):
    records: dict[str, MemoryRecord] = {}
    working: dict[str, list[str]] = {}
    episodic: dict[str, list[str]] = {}
    semantic: dict[str, list[str]] = {}
    next_id: int = 1
    last_event_id: int = 0  # events are logged in order, so this marks what's processed

    # --- reading ------------------------------------------------------------------

    def of(self, cid: str) -> list[MemoryRecord]:
        """All of one citizen's memories, newest first."""
        mine = [m for m in self.records.values() if m.agent_id == cid]
        return sorted(mine, key=lambda m: (m.created_tick, _num(m.memory_id)), reverse=True)

    def retrieve(
        self, cid: str, people: set[str], tags: set[str], now: int, ticks_per_day: int = 40
    ) -> Recall:
        """The working window plus the most useful long-term memories and beliefs (bounded)."""
        working = [self.records[i] for i in self.working.get(cid, [])]
        in_window = set(self.working.get(cid, []))

        def score(m: MemoryRecord) -> float:
            recency = math.exp(-(now - m.created_tick) / (2 * ticks_per_day))
            return (
                m.salience
                + (0.5 if people & set(m.participants) else 0.0)
                + 0.2 * len(tags & set(m.tags))
                + 0.3 * recency
            )

        episodic = [self.records[i] for i in self.episodic.get(cid, []) if i not in in_window]
        beliefs = [self.records[i] for i in self.semantic.get(cid, [])]
        top = sorted(episodic, key=score, reverse=True)[:RECALL_EPISODIC]
        return Recall(
            working=working,
            episodic=sorted(top, key=lambda m: m.created_tick),
            beliefs=sorted(beliefs, key=score, reverse=True)[:RECALL_BELIEFS],
        )

    # --- writing ------------------------------------------------------------------

    def record_event(self, event: Event, village: Village) -> list[MemoryRecord]:
        """Turn one logged event into memories for the citizens who experienced it."""
        if event.id <= self.last_event_id:
            return []
        self.last_event_id = event.id
        if event.type in NOT_REMEMBERED:
            return []
        if event.type in PUBLIC:
            who = sorted(village.citizens)
        else:
            who = [c for c in (event.actor, event.target) if c in village.citizens]
        made = []
        for cid in dict.fromkeys(who):
            described = _describe(event, cid, village)
            if described is None:
                continue
            content, provenance, details = described
            salience = SALIENCE.get(event.type, 0.3)
            made.append(
                self._add(
                    MemoryRecord(
                        memory_id="",
                        agent_id=cid,
                        kind="episodic" if salience >= EPISODIC_MIN_SALIENCE else "working",
                        content=content,
                        source_event_ids=[event.id],
                        created_tick=event.tick,
                        participants=[c for c in (event.actor, event.target) if c],
                        tags=_tags(event, details),
                        salience=salience,
                        provenance=provenance,
                        confidence=0.7 if provenance == "reported_statement" else 1.0,
                        details=details,
                    )
                )
            )
        return made

    def record_witness(
        self,
        cid: str,
        event: Event,
        evidence: Literal["saw_act", "saw_near", "discovered"],
        content: str,
        village: Village,
    ) -> MemoryRecord:
        """What one villager knows of a hidden event they saw or found out about. Only a
        witness who saw the act learns who did it; the event log stays the truth."""
        if cid not in village.citizens:
            raise ValueError(f"there is no citizen {cid!r}")
        details: dict[str, int | str] = {
            "evidence": evidence,
            "group": event.data.get("group", ""),
            "food": event.data.get("food", 0),
        }
        if evidence == "saw_act" and event.actor:
            details["thief"] = event.actor
        return self._add(
            MemoryRecord(
                memory_id="",
                agent_id=cid,
                kind="episodic",
                content=content,
                source_event_ids=[event.id],
                created_tick=village.tick,
                participants=[event.actor] if "thief" in details and event.actor else [],
                tags=["food", "theft"],
                salience=0.9,
                provenance="personally_observed",
                details=details,
            )
        )

    def add_beliefs(self, cid: str, drafts: list[BeliefDraft], now: int) -> list[MemoryRecord]:
        """Store beliefs that cite only this citizen's own memories; drop the rest."""
        stored = []
        for draft in drafts:
            sources = [self.records.get(i) for i in draft.source_memory_ids]
            if not sources or any(s is None or s.agent_id != cid for s in sources):
                continue
            cited = [s for s in sources if s is not None]
            record = MemoryRecord(
                memory_id="",
                agent_id=cid,
                kind="semantic",
                content=draft.content.strip()[:280],
                source_event_ids=sorted({e for s in cited for e in s.source_event_ids}),
                source_memory_ids=[s.memory_id for s in cited],
                created_tick=now,
                participants=sorted({p for s in cited for p in s.participants}),
                tags=sorted({t for s in cited for t in s.tags}),
                salience=0.7,
                provenance="inference",
                confidence=0.6,
            )
            stored.append(self._add(record))
        return stored

    def _add(self, record: MemoryRecord) -> MemoryRecord:
        record.memory_id = f"mem-{self.next_id}"
        self.next_id += 1
        cid, mid = record.agent_id, record.memory_id
        self.records[mid] = record
        if record.kind == "semantic":
            beliefs = self.semantic.setdefault(cid, [])
            beliefs.append(mid)
            while len(beliefs) > BELIEF_CAP:
                self._forget(beliefs.pop(0))
            return record
        window = self.working.setdefault(cid, [])
        window.append(mid)
        if record.kind == "episodic":
            store = self.episodic.setdefault(cid, [])
            store.append(mid)
            if len(store) > EPISODIC_CAP:
                weakest = min(
                    store, key=lambda i: (self.records[i].salience, self.records[i].created_tick)
                )
                store.remove(weakest)
                if weakest not in window:
                    self._forget(weakest)
        while len(window) > WORKING_SIZE:
            old = window.pop(0)
            if old not in self.episodic.get(cid, []):
                self._forget(old)
        return record

    def _forget(self, mid: str) -> None:
        self.records.pop(mid, None)


def _num(memory_id: str) -> int:
    return int(memory_id.split("-")[-1]) if memory_id.split("-")[-1].isdigit() else 0


def _items_of(data: dict[str, int | str]) -> Items:
    return Items(**{k: int(v) for k, v in data.items() if k in RESOURCES})


def _first_person(message: str, name: str) -> str:
    if message.startswith(f"{name}'s "):
        return "My " + message[len(name) + 3 :]
    if message.startswith(f"{name} "):
        return "I " + message[len(name) + 1 :]
    return message


def _describe(
    event: Event, cid: str, village: Village
) -> tuple[str, Provenance, dict[str, int | str]] | None:
    """What this citizen remembers about the event, in their own words."""
    me = village.citizens[cid]
    actor = event.actor
    other_id = event.target if cid == actor else actor
    other = village.citizens[other_id].name if other_id in village.citizens else "someone"
    details: dict[str, int | str] = {"event_type": event.type}
    offer = village.offers.get(str(event.data.get("offer_id", "")))
    kind = event.type

    if kind == "gift_given":
        what = _items_of(event.data).describe()
        details.update({k: v for k, v in event.data.items() if k in RESOURCES})
        if cid == actor:
            return f"I gave {other} {what} as a gift.", "personally_observed", details
        return f"{other} gave me {what} as a gift.", "personally_observed", details
    if kind == "trade_accepted" and offer is not None:
        # the accepter (actor) gave offer.requests and got offer.gives
        gave, got = (offer.requests, offer.gives) if cid == actor else (offer.gives, offer.requests)
        details.update({f"gave_{k}": v for k, v in gave.nonzero().items()})
        details.update({f"got_{k}": v for k, v in got.nonzero().items()})
        text = f"I traded {gave.describe()} to {other} for {got.describe()}."
        return text, "personally_observed", details
    if kind == "contact_warning":
        provenance = "personally_observed" if cid == actor else "reported_statement"
        return event.message, provenance, details
    if kind == "message_delivered":
        if cid != actor:
            return None  # the sender remembers sending it
        msg_id = event.data.get("message_id")
        msg = next((m for m in village.messages if m.id == msg_id), None)
        if msg is None:
            return None
        if msg.report:  # a witness's account of a theft: who said it, about whom
            details["theft_event"] = msg.report["event"]
            details["group"] = msg.report["group"]
            details["food"] = msg.report["food"]
            if msg.report["kind"] == "report":
                details.update(evidence="reported", source=msg.sender, thief=msg.report["thief"])
            else:
                details["confronted_by"] = msg.sender
        return f'{other} told me: "{msg.text}"', "reported_statement", details
    if kind == "message_sent":
        if cid != actor:
            return None  # the recipient remembers it once it's delivered
        msg_id = event.data.get("message_id")
        msg = next((m for m in village.messages if m.id == msg_id), None)
        text = msg.text if msg is not None else ""
        return f'I told {other}: "{text}"', "personally_observed", details
    if kind in ("trade_proposed", "trade_countered") and offer is not None:
        terms = f"{offer.gives.describe()} for {offer.requests.describe()} ({offer.id})"
        verb = "offered" if kind == "trade_proposed" else "countered with"
        if cid == actor:
            return f"I {verb} {other}: {terms}.", "personally_observed", details
        return f"{other} {verb} me: {terms}.", "personally_observed", details
    if kind == "trade_rejected" and offer is not None:
        if cid == actor:
            return f"I turned down {other}'s offer {offer.id}.", "personally_observed", details
        return f"{other} turned down my offer {offer.id}.", "personally_observed", details
    if kind == "trade_cancelled" and offer is not None:
        if cid == actor:
            return f"I withdrew my offer {offer.id} to {other}.", "personally_observed", details
        return f"{other} withdrew offer {offer.id}.", "personally_observed", details
    if kind == "trade_expired" and offer is not None:
        if cid == actor:
            text = f"My offer {offer.id} to {other} expired unanswered."
        else:
            text = f"{other}'s offer {offer.id} to me expired before I answered."
        return text, "personally_observed", details
    if kind in ("help_requested", "help_given", "help_refused"):
        food = int(event.data.get("food", 0))
        details["food"] = food
        if kind == "help_requested":
            if cid == actor:
                return f"I asked {other} for {food} food.", "personally_observed", details
            return f"{other} asked me for {food} food.", "personally_observed", details
        if kind == "help_given":
            if cid == actor:
                return f"I gave {other} {food} food when asked.", "personally_observed", details
            return f"{other} gave me {food} food when I asked.", "personally_observed", details
        if event.data.get("timeout"):
            details["timeout"] = 1
            text = (
                f"I never answered {other}'s request for help."
                if cid == actor
                else f"{other} never answered my request for help."
            )
            return text, "personally_observed", details
        if cid == actor:
            return f"I refused to help {other}.", "personally_observed", details
        return f"{other} refused to help me.", "personally_observed", details
    if kind in JUSTICE:
        details.update({k: v for k, v in event.data.items() if k in ("group", "ruling")})
        if kind == "ruling_announced":  # announced to everyone: a claim, not the truth
            details.update(leader=actor or "", suspect=event.target or "")
            return event.message, "reported_statement", details
    if kind in PUBLIC:
        env_id = event.data.get("env_id")
        env = next((e for e in village.environment if e.id == env_id), None)
        if env is not None:
            details["env_type"] = env.type
        return event.message, "personally_observed", details
    if kind == "work_completed":
        details.update({k: v for k, v in event.data.items() if k in RESOURCES})
    if cid == actor:
        return _first_person(event.message, me.name), "personally_observed", details
    return event.message, "personally_observed", details


def _tags(event: Event, details: dict[str, int | str]) -> list[str]:
    tags: set[str] = set()
    for key in list(event.data) + list(details):
        for item in RESOURCES:
            if key == item or key.endswith(f"_{item}"):
                tags.add(item)
    kind = event.type
    if kind.startswith("trade_"):
        tags.add("trade")
    elif kind == "gift_given":
        tags.add("gift")
    elif kind.startswith("help_"):
        tags.add("help")
    elif kind == "food_stolen":
        tags.add("theft")
    elif kind.startswith("message_"):
        tags.add("message")
    elif kind in ("went_hungry", "daily_meal", "consumed"):
        tags |= {"hunger", "food"}
    elif kind.startswith("work_") or kind.startswith("tool_"):
        tags.add("work")
    if kind in JUSTICE or "theft_event" in details:
        tags.add("theft")
    if kind == "ruling_announced":
        tags.add("ruling")
    if "env_type" in details:
        tags.add(str(details["env_type"]))
    return sorted(tags)
