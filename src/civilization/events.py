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
    location: str = ""  # where it happened (for a move: where the agent arrived)
    target: str = ""  # the other agent involved, if any

    def perceived_by(self, agent_id: str, location: str) -> bool:
        """Did an agent standing at `location` notice this event?"""
        return agent_id in (self.agent_id, self.target) or self.location == location
