"""An agent's memory stream: a time-ordered list of first-person notes.

Memories belong to the mind, not the world. The engine only reports events;
each mind turns the events it perceived into memories in its own words.
"""

from typing import Literal

from pydantic import BaseModel

from civilization.events import Event

MemoryKind = Literal["observation", "reflection", "plan"]


class MemoryEntry(BaseModel):
    tick: int
    text: str
    importance: int  # 1 (trivial) .. 10 (life-changing)
    kind: MemoryKind = "observation"


class MemoryStream:
    def __init__(self, capacity: int = 1000) -> None:
        self.capacity = capacity
        self.entries: list[MemoryEntry] = []

    def add(self, entry: MemoryEntry) -> None:
        self.entries.append(entry)
        if len(self.entries) > self.capacity:
            # Forget the least important of the oldest half, not just the oldest.
            half = self.entries[: len(self.entries) // 2]
            victim = min(half, key=lambda e: (e.importance, e.tick))
            self.entries.remove(victim)

    def recent(self, n: int, before_tick: int | None = None) -> list[MemoryEntry]:
        pool = [e for e in self.entries if before_tick is None or e.tick < before_tick]
        return pool[-n:]


def describe_event(event: Event, me: str) -> str:
    """Phrase an event from `me`'s point of view."""
    if event.kind == "status":
        if event.agent_id == me:
            return "I am " + event.detail.removeprefix("is ")
        return f"{event.agent_id} {event.detail}"
    if event.agent_id == me:
        if not event.success:
            return f"I tried to {event.action} but failed: {event.detail}"
        return f"I did: {event.action} ({event.detail})"
    if event.target == me and event.action.startswith("say"):
        return f"{event.agent_id} said to me: {event.detail}"
    if event.target == me:
        outcome = event.detail if event.success else f"failed: {event.detail}"
        return f"{event.agent_id} did to me: {event.action} ({outcome})"
    if event.action.startswith("say"):
        return f"I overheard {event.agent_id} {event.action}: {event.detail}"
    outcome = event.detail if event.success else f"failed: {event.detail}"
    return f"I saw {event.agent_id} {event.action} ({outcome})"


SOCIAL_ECONOMY = ("give", "offer", "accept", "decline")


def importance_of(event: Event, me: str) -> int:
    """A cheap rule-based importance score (no LLM call needed)."""
    involves_me = me in (event.agent_id, event.target)
    if event.kind == "status":
        if "expired" in event.detail:
            return 3 if involves_me else 1
        return 8 if event.agent_id == me else 5
    if event.action.startswith(SOCIAL_ECONOMY):
        if event.target == me and event.action.startswith("give") and event.success:
            return 8
        return 7 if involves_me else 3
    if event.action.startswith("say"):
        return 6 if event.target == me else 3
    if event.agent_id == me and not event.success:
        return 4
    return 2 if involves_me else 1


def memories_from_events(events: list[Event], me: str) -> list[MemoryEntry]:
    return [
        MemoryEntry(tick=e.tick, text=describe_event(e, me), importance=importance_of(e, me))
        for e in events
    ]
