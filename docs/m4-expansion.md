# Milestone 4 · Agreements, comparisons and larger villages

Run `uv run civilization village --village ten_citizens` or use `twenty_citizens`.
Both maps are 22 × 15. The smaller villages retain their original scripted economy.
The expanded files enable these rules in TOML.

* A citizen may offer future goods for an optional advance. Only the named recipient
  can accept or decline from the next tick. Any advance requires proximity and available
  goods. A promise with no advance can be accepted remotely. Delivery requires proximity,
  full stock and a separate action. No goods are reserved. The deadline includes the
  final turn of that tick. An unaccepted offer expires without penalty. A missed accepted
  promise costs 12 trust toward the debtor. A kept one earns 3. The ledger links each
  outcome to the event that changed trust. An advance stays with the debtor after default.
* Scripted workers short on food can request two meals against future output.
  After sustained hunger, workers without open agreements can train at a food workplace.
  Training occupies 16 ticks before the job changes. Foragers gather food at the forest.
  Lumberjacks start with an allowance of three wood per citizen per day, charged on completion.
  Regrowth is six in the ten-person village and ten in the twenty-person village.
* In Experiments, save, choose a source and select an event. Choose a fresh prefix,
  set the comparison duration and click Compare from save. The two independent scripted
  continuations use the same starting tick and duration. The event is added only to the
  second continuation. Existing events persist in both. Neither changes the live world.
  The resulting -base and -event saves include the full world, run settings, decisions
  and outcomes. They can be loaded individually. Counts cover the interval. Stocks
  and aggregate trust show final levels. A model save switches to scripted decisions
  for both branches. No paid calls are made by comparisons.
* The trust network shows scores in each direction around one selected person.
  Select a name to refocus. The inspector has event-level history.

Verification used scripted policies and fake model tests only. The 12-day three-person
ledger remains pinned to its original digest. Browser checks covered a 20-person village,
switching trust focus and a three-day comparison from day five.

## The expanded experiment catalog

| Experiment | Mechanical effect |
| --- | --- |
| Winter | Food yields use a 0.75 multiplier. Work costs five more energy and daily meals cost one extra food unless the village has winter shelter. |
| Storm | The workshop closes until the event ends or a resident at the door spends one stone or two wood to repair it. A worker caught mid-job keeps the input materials. |
| Quarry | A permanent reachable site opens. Gathering one stone there costs ten energy. Stone can be gifted, traded, promised or used for repairs. |
| Improved tools | A one-time discovery raises the tool bonus by one. Tool life stays the same. |
| New farmer | A new resident joins a home with a food-producing job, supplies and a fresh policy. |
| Wealthy or high-risk merchant | A trader joins with ample goods or low reserves and a risk-taking profile. Neither arrives with fabricated trust scores. No particular outcome is guaranteed. |

The event delay is measured from the selected save for comparisons and from the displayed
tick for the live run. Start after one tick applies the event at the next tick. Ordinary
production checks the active conditions when the work finishes. A storm closes a facility,
leaving its door accessible for repairs. Finishing the storm restores access automatically.
Discoveries and arrivals persist. A village accepts up to 30 people including newcomers.

## Shared decisions

The larger maps enable a public pantry and forest votes. Residents at the market can leave
food. At the daily meal the engine covers each shortfall from the pantry when enough food
is available, in rotating turn order. Once three distinct donors have contributed at least
six food in total, agents see a sharing custom based on the contribution ledger. This is
a simple initial form of culture. It carries no forced generosity or reputation bonus.

Every fourth day residents may vote once for a wood allowance between one and five.
If more than half participate, the lower median sets the next daily limit. Without a
majority turnout the old limit stands. The vote closes before the first harvest at dawn.
The initial allowance of three can therefore change. The experimenter cannot vote.

A builder works at the workshop, consuming two wood and one tool to insulate the village.
A merchant exchanges existing goods. Neither service produces free inventory. Both jobs
are available through training on the larger maps. The twenty-person file starts with both.

## Evidence and playback

The inspector's Decisions tab connects each reported explanation to its observation tick,
result and event ID. A goal change records how the citizen described the prior goal.
The chronicle uses actual ledger entries. Linked trade notes travel through the regular
bounded message channel. The graph only displays nonzero trust scores.

Run `uv run civilization village-replay trial-event` to check a comparison using the
recorded actions. Keep the source save and the original comparison result unchanged.
Replay checks the world, decisions, event log, memory and relationship histories. It
does not contact a model or change the live server. Full ledgers grow with run length.
