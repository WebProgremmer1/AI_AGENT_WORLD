"""Breadth-first search on the tile grid: the shortest walkable path, 4-way moves."""

from collections import deque
from collections.abc import Callable

from civilization.village.model import Tile

STEPS: tuple[Tile, ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))  # fixed order keeps paths stable


def find_path(start: Tile, goal: Tile, walkable: Callable[[Tile], bool]) -> list[Tile] | None:
    """Tiles to step through after `start`, ending at `goal`.

    Returns [] if already there and None if the goal can't be reached.
    """
    if start == goal:
        return []
    came_from: dict[Tile, Tile] = {start: start}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for dx, dy in STEPS:
            nxt = (current[0] + dx, current[1] + dy)
            if nxt in came_from or not walkable(nxt):
                continue
            came_from[nxt] = current
            if nxt == goal:
                path = [nxt]
                while came_from[path[-1]] != start:
                    path.append(came_from[path[-1]])
                return path[::-1]
            queue.append(nxt)
    return None
