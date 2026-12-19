"""Shared helpers for village tests (plain module; pytest puts tests/ on sys.path)."""


def golden_digest(engine) -> list[tuple]:
    """One tuple per event: what happened, to whom, and its recorded deltas."""
    return [
        (e.tick, e.type, e.actor, e.target, e.success, tuple(sorted(e.data.items())))
        for e in engine.events
    ]
