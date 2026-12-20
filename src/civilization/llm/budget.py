"""A shared, thread-safe cap on LLM calls plus a running token tally."""

import threading

from civilization.llm.types import Usage


class CallBudget:
    def __init__(self, max_calls: int | None = None) -> None:
        self.max_calls = max_calls
        self.calls = 0
        self.usage = Usage()
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        """Reserve one call. Returns False once the budget is spent."""
        with self._lock:
            if self.max_calls is not None and self.calls >= self.max_calls:
                return False
            self.calls += 1
            return True

    def record(self, usage: Usage) -> None:
        with self._lock:
            self.usage = self.usage + usage

    def state(self) -> dict:
        return {"calls": self.calls, "usage": self.usage.model_dump()}

    def load_state(self, data: dict) -> None:
        with self._lock:
            self.calls = int(data.get("calls", 0))
            if "usage" in data:
                self.usage = Usage.model_validate(data["usage"])

    @property
    def exhausted(self) -> bool:
        return self.max_calls is not None and self.calls >= self.max_calls
