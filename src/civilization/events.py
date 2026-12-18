"""Events: the record of everything that happened in the simulation."""

from typing import Literal

from pydantic import BaseModel


class Event(BaseModel):
    tick: int
    agent_id: str
    kind: Literal["action", "status"]
    action: str = ""  # e.g. "gather food"; empty for status events
    success: bool = True
    detail: str = ""  # outcome, or the rejection reason
    thought: str = ""  # the mind's stated reasoning, if any
