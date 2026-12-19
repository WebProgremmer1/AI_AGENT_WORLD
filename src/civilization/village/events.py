"""Append-only record of what actually happened."""

from pydantic import BaseModel

# Events that happen in the world but that nobody sees merely by watching the log: the
# actor remembers them, and others learn of them only by witnessing or discovering.
# Things only the observer knows: a theft, food hidden at home, a fever still incubating.
HIDDEN_EVENT_TYPES = {"food_stolen", "stash_hidden", "infected"}
# The engine's own bookkeeping of choices put to villagers: in the feed, but not something
# that happened in the village, so the page shows it as hidden too.
DILEMMA_EVENT_TYPES = {"dilemma_posed", "dilemma_answered", "dilemma_expired", "dilemma_failed"}


def hidden_in_feed(event_type: str) -> bool:
    """Whether the player-facing feed flags this event `hidden: true`."""
    return event_type in HIDDEN_EVENT_TYPES or event_type in DILEMMA_EVENT_TYPES


class Event(BaseModel):
    id: int
    tick: int
    type: str
    actor: str | None = None  # citizen id, or None for village-wide events
    target: str | None = None  # the other citizen involved, if any
    success: bool = True
    message: str
    summary: str = ""  # the citizen's stated reason, for decisions
    data: dict[str, int | str] = {}
