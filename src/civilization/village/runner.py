"""The authoritative simulation clock: play, pause, single-step and speed (spec §13).

A background thread advances the engine while playing. A lock makes every tick and every
read atomic, so the UI never sees half a tick and a step can't run twice at once.
"""

import threading
from collections.abc import Callable

from civilization.village.engine import VillageEngine
from civilization.village.events import Event
from civilization.village.model import Village

MIN_SPEED = 0.5  # ticks per second
MAX_SPEED = 20.0


class VillageRunner:
    def __init__(
        self, engine_factory: Callable[[Village | None], VillageEngine], speed: float = 4.0
    ) -> None:
        self.engine_factory = engine_factory
        self.engine = engine_factory(None)
        self.speed = speed
        self.playing = False
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def play(self) -> None:
        self.playing = True
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def pause(self) -> None:
        with self.lock:
            self.playing = False

    def step(self, ticks: int = 1) -> list[Event]:
        with self.lock:
            if self.playing:
                raise RuntimeError("pause the simulation before stepping")
            return self.engine.run(ticks)

    def set_speed(self, ticks_per_second: float) -> None:
        if not MIN_SPEED <= ticks_per_second <= MAX_SPEED:
            raise ValueError(f"speed must be between {MIN_SPEED} and {MAX_SPEED} ticks/second")
        self.speed = ticks_per_second

    def reset(self) -> None:
        self.pause()
        with self.lock:
            self.engine.close()
            self.engine = self.engine_factory(None)

    def load(self, data: dict) -> None:
        """Pause and replace the engine with one restored from a save. Raises ValueError."""
        from civilization.village.saves import restore_engine

        with self.lock:
            # Built from the save's own village, so an older save with fewer citizens fits.
            fresh = self.engine_factory(Village.model_validate(data["village"]))
            try:
                restore_engine(fresh, data)
            except Exception:
                fresh.close()
                raise
            self.engine.close()
            self.playing = False
            self.engine = fresh

    def close(self) -> None:
        self.playing = False
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self.engine.close()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self.playing:
                with self.lock:
                    if self.playing:
                        self.engine.step()
                self._stop.wait(1 / self.speed)
            else:
                self._stop.wait(0.05)
