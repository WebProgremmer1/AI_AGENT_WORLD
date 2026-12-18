"""Store runs in SQLite: an append-only event log plus periodic world snapshots.

Events are the source of truth for "what happened"; snapshots make it cheap
to see the world at a point in time without replaying every event.
Uses only the standard library (sqlite3) and stores models as JSON.
"""

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from civilization.events import Event
from civilization.world import World

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    seed INTEGER NOT NULL,
    agents INTEGER NOT NULL,
    mind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    seq INTEGER NOT NULL,
    tick INTEGER NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);
CREATE INDEX IF NOT EXISTS events_by_tick ON events (run_id, tick);
CREATE TABLE IF NOT EXISTS snapshots (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    tick INTEGER NOT NULL,
    world TEXT NOT NULL,
    PRIMARY KEY (run_id, tick)
);
"""


class RunInfo(BaseModel):
    id: int
    created_at: str
    seed: int
    agents: int
    mind: str
    events: int
    last_tick: int | None


class RunStore:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def create_run(self, seed: int, agents: int, mind: str) -> int:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "INSERT INTO runs (created_at, seed, agents, mind) VALUES (?, ?, ?, ?)",
                (datetime.now(UTC).isoformat(timespec="seconds"), seed, agents, mind),
            )
            return int(cursor.lastrowid or 0)

    def append_events(self, run_id: int, events: list[Event]) -> None:
        with self._lock, self._conn:
            (start,) = self._conn.execute(
                "SELECT COUNT(*) FROM events WHERE run_id = ?", (run_id,)
            ).fetchone()
            self._conn.executemany(
                "INSERT INTO events (run_id, seq, tick, data) VALUES (?, ?, ?, ?)",
                [(run_id, start + i, e.tick, e.model_dump_json()) for i, e in enumerate(events)],
            )

    def save_snapshot(self, run_id: int, world: World) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO snapshots (run_id, tick, world) VALUES (?, ?, ?)",
                (run_id, world.tick, world.model_dump_json()),
            )

    def events(self, run_id: int, since_tick: int = 0) -> list[Event]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT data FROM events WHERE run_id = ? AND tick >= ? ORDER BY seq",
                (run_id, since_tick),
            ).fetchall()
        return [Event.model_validate_json(data) for (data,) in rows]

    def latest_snapshot(self, run_id: int) -> World | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT world FROM snapshots WHERE run_id = ? ORDER BY tick DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        return World.model_validate_json(row[0]) if row else None

    def runs(self) -> list[RunInfo]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT r.id, r.created_at, r.seed, r.agents, r.mind,
                          COUNT(e.seq), MAX(e.tick)
                   FROM runs r LEFT JOIN events e ON e.run_id = r.id
                   GROUP BY r.id ORDER BY r.id"""
            ).fetchall()
        keys = ["id", "created_at", "seed", "agents", "mind", "events", "last_tick"]
        return [RunInfo(**dict(zip(keys, row, strict=True))) for row in rows]


class Recorder:
    """Writes a running simulation to a store: events every tick, a snapshot each day."""

    def __init__(self, store: RunStore, run_id: int) -> None:
        self.store = store
        self.run_id = run_id

    def record(self, world: World, events: list[Event]) -> None:
        self.store.append_events(self.run_id, events)
        if world.tick % world.ticks_per_day == 0:
            self.store.save_snapshot(self.run_id, world)

    def finish(self, world: World) -> None:
        self.store.save_snapshot(self.run_id, world)
