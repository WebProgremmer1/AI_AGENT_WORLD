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

    @property
    def exhausted(self) -> bool:
        return self.max_calls is not None and self.calls >= self.max_calls
