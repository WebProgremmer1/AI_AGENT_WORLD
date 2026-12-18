# Emergence report

> Results from the **offline baseline**: rule-based `HeuristicMind` agents, no LLM.
> The same metrics apply to LLM agents (`--mind llm`); that comparison is still to be run.

## What the agents are told, and what they are not

Each `HeuristicMind` follows a few local rules shaped by three traits, which come from its
randomly generated personality words (generosity, greed, sociability):

- remember who was seen gathering or offering what, and who seemed hungry
- when hungry: craft, eat or gather; otherwise barter with a *known* food holder (preferring
  people it likes), ask the person next to it, or head to the square
- with surplus food: now and then take it to the square and offer it for recipe ingredients
- generous agents (and friends) give food to neighbours seen starving, at most once per 12 ticks
- sociable agents chat; mentioning what they hold spreads information to everyone nearby

Nothing tells agents who to trade with, what an exchange rate should be, who to befriend,
or what kind of economy to have. The patterns below come from agents applying their own
rules to what they can see, under scarcity and changing weather.

## Ten days in six towns

`uv run civilization run --agents 15 --ticks 240 --seed N` (seed 7 uses 20 agents)

| seed | agents | trades | pairs | repeat pairs | gifts | messages | starving | Gini | mean feeling | strongest bond |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 15 | 13 | 10 | 2 | 145 | 238 | 5 | 0.336 | 15.06 | quinn→ines 100 |
| 2 | 15 | 33 | 15 | 9 | 113 | 311 | 3 | 0.199 | 20.02 | pavel→nils 100 |
| 3 | 15 | 19 | 12 | 5 | 20 | 246 | 10 | 0.289 | 3.42 | cleo→silas 100 |
| 4 | 15 | 44 | 22 | 12 | 2 | 225 | 7 | 0.227 | 4.1 | esme→jory 27 |
| 5 | 15 | 24 | 15 | 7 | 87 | 258 | 3 | 0.315 | 9.79 | bram→mira 100 |
| 7 | 20 | 52 | 30 | 14 | 65 | 383 | 1 | 0.229 | 7.74 | rosa→finn 100 |

What the numbers show:

1. **Trade networks form without matchmaking.** 10 to 30 distinct pairs trade, and in every
   town some pairs trade again and again (*repeat pairs*). Each trade raises both partners'
   feelings by 5, and agents prefer partners they like, so first trades become partnerships.
2. **Different populations develop different economies.** Towns 1, 2 and 5 lean on
   **gifts** (87–145), while town 4 **barters** (44 trades, 2 gifts). The number of generous
   agents doesn't explain it: town 4 has the most (7). What matters is *who ends up holding
   food*. In towns 1, 2 and 5, the two or three generous agents who also work at food spots
   gave 46–85 gifts, 42–76% of all gifts. Town 4 has only one such agent. Town 3 has two
   but only 20 gifts, so it is not the whole story. Jobs and traits are assigned at random,
   and no rule mentions economies: the kind of economy comes from how the two combine.
3. **Friendships and grudges.** Repeated help and trade push some relationships to the 100
   cap. Declined offers and unanswered offers leave small grudges (negative scores).
4. **Inequality emerges and varies.** Wealth Gini ranges from 0.20 to 0.34. Farmers with
   spare food and greedy agents accumulate more.

## Adapting to the weather (town 2, day by day)

```
day  weather             gathered  scarce  trades  gifts  talk  starving
  0  drought                   82      58       0      1    31         0
  1  normal                   140     106       0     14    27         0
  2  storm                    113      67       0     13    38         0
  3  normal                   114      59       7     18    31         2
  4  normal                   105      51      10      5    31         0
  5  bumper_harvest           147      37       7     10    33         0
  6  normal                   138      75       0     15    31         0
  7  drought                   66      23       4      4    36         0
  8  normal                   116      66       4     17    32         0
  9  cold_snap                123      47       1     16    21         1

```

- **Learning before trading:** no trades happen on days 0–2. Agents first need to find out who
  holds food (from watching people gather and from what they say), and trading starts on day 3.
- **Scarcity tracks the weather:** on drought days crops stop growing, so gathering drops
  (82 and 66 vs ~115–145 on normal days). The bumper harvest has the most gathering and the
  fewest failed gathers.
- **Starvation stays rare** (0–2 per day) because shortages are buffered by trade and gifts.

## Reproduce and explore

```bash
uv run civilization run --agents 15 --ticks 240 --seed 2 --hide-waits   # full timeline + report
uv run civilization run --agents 15 --ticks 240 --seed 2 --db runs.sqlite
uv run civilization serve --db runs.sqlite                              # inspect via the API
uv run pytest tests/test_heuristic_mind.py                              # emergence checks
```

## Next: the LLM comparison

Run the same towns with `--mind llm` and compare the same table. Questions worth asking:
do LLM agents negotiate prices, form explicit alliances, deceive, or coordinate during
droughts in ways these fixed rules cannot? Keep runs capped with `CIV_MAX_LLM_CALLS`.
