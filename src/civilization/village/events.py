"""Append-only record of what actually happened."""

from pydantic import BaseModel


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
