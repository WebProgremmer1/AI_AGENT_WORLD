"""Append-only record of what actually happened."""

from pydantic import BaseModel

# Events that happen in the world but that nobody sees merely by watching the log: the
# actor remembers them, and others learn of them only by witnessing or discovering.
HIDDEN_EVENT_TYPES = {"food_stolen"}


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
