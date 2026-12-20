# Replay fixtures

Comparisons recorded by earlier versions of the simulation rules. They must
keep replaying exactly. Never regenerate them to silence a failure.

- `v1/`: published `spec-m4-population` (31c43e9). Food output was rounded down.
- `v2/`: `m4-backend` at 10d762c. The remainder was carried in thousandths
  while weather changed yields.

Each folder holds a three-citizen source save at tick 30 and 80-tick
baseline and event runs for winter, storm and severe drought, with their
`.parents/` snapshots.
