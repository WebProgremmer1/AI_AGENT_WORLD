# Milestone 4 · Agreements, comparisons and larger villages

Run `uv run civilization village --village ten_citizens` or use `twenty_citizens`.
Both maps are 22 × 15. The three-person village retains its original scripted economy.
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
| Storm | The workshop closes until the event ends or a resident at the door spends one stone or two wood to repair it. A worker caught mid-job keeps the input materials. The fields flood: every food job yields 30% and costs 70% more energy (rounded up). |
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
recorded actions.
New comparisons store a compressed parent in `saves/.parents`. Keep this directory
with your saves when moving them. Overwriting the source no longer changes playback.
Older comparisons still need their original named source. Keep the branch result itself
unchanged and save further play under a new name.
Each new comparison records the simulation rules version it ran under, and replay uses
those rules. Version 1 (the published Milestone 4) always rounded food output down.
Version 2 carried the dropped fraction in thousandths and had storms close only the
workshop. Version 3 carries it exactly and adds flooded fields. Comparisons made before
the version was recorded are recognised from their saves. `tests/fixtures/replays` keeps
recordings from versions 1 and 2 that must keep replaying.
Replay checks the world, decisions, event log, memory and relationship histories. It
does not contact a model or change the live server. Full ledgers grow with run length.


## Playtest changes

For the five-, ten- and twenty-person villages, a toolmaker with no tools can trade
one spare food for one wood, keeping a meal in reserve. Food producers request tools
only if the job benefits. Citizens withdraw offers they cannot supply. In larger settlements
a refusal delays another request to that partner, with an extra day for optional tools.
Trade notes specify goods, place and deadline. In the five-person village residents confirm
meetings from home to avoid missing work. In larger villages they can also confirm on site.

A lender with negative trust declines another advance. A promise requiring no advance is
still possible. The exchange records each person's occupation so later training cannot
change the respect earned by a trade.

After two days when everyone ate, former specialists with at least five food and low hunger
can train back one at a time. Missing roles take priority once drought ends. During storms,
cutters can resume supplying wood, and volunteers can repair a workshop without a builder.
Forest ballots consider remaining stock, regrowth, demand and damage. The feed shows why
each resident voted.

While a drought, winter, harvest or storm changes food output, each worker keeps the
exact fraction that rounding would drop and adds it to their next work. Stacked events
multiply, and the fraction is never rounded, so five stacked severe droughts still add up
to the right total over thousands of works. A forager in a severe drought
(2 x 0.3 = 0.6 per work) therefore finds 3 food every 5 sessions instead of none, so the
advertised percentage holds on average.

Use either severe drought preset to compare a seven-day shock starting immediately or
after five days. The comparison displays observed ticks and offers a longer run when the
full interval fits within twelve days. The food estimate assumes equal sharing at current
daily rations. Unequal distribution can still cause missed meals.

Run `uv run pytest -q` to repeat regression tests. The canvas test uses Node when available.

## Crime, groups and changing sides

Rules version 4 (`RULES_VERSION = 4`). New games in every village run these rules;
everything below is gated by `engine.rules_version >= 4`.

### Rules

- **Groups.** Each village file seeds groups (`[[groups]]`): a leader, members and a
  food store at the leader's home. Members may draw one ration a day and deposit spare
  food. Barred members may not draw; expelled ones leave the group.
- **Help.** A hungry villager with no food can ask someone for help. The asked
  villager chooses: give from the group store (leaders), give their own food, or refuse.
  An unanswered request counts as refused at the end of the next day.
- **Theft.** A hungry villager with no food at a store they may not draw from is asked,
  at most once a day, whether to take a meal's worth, ask the store's leader, or leave.
  The theft is a hidden event (`food_stolen`): the player sees it, villagers do not.
- **Justice.** A witness who saw the act may tell the leader, stay silent or confront
  the thief. A leader with a suspect (a report, their own sight, or someone whose
  request they refused within two days) accuses; the accused admits or denies (going by
  their own memory: a villager who did not take the food denies it); the leader rules (forgive, repay, bar for three days, expel, no action). A leader never
  rules on themselves: that complaint is logged as `complaint_unheard`. The ruling is
  announced to everyone (`ruling_announced`).
- **Changing sides.** A harsh ruling (bar, expel, repay), or a request for help to
  another group's leader, can lead that leader to invite the villager (with a gift of
  food or without). The invitee accepts or declines. Joining is public
  (`changed_sides`); a repayment owed to the old leader survives the move, and is paid
  to that leader directly if the group's store no longer exists. A leader of a group
  with other members is never invited, and nobody is asked to join again within three
  days of changing sides.

### Dilemmas

A dilemma is posed by the engine at the moments above only (never per tick), with 2–4
options built from what the villager knows. Scripted villagers pick with a weighted
draw from `sha256(citizen:tick:kind)`, so runs repeat exactly; every valid option keeps
a nonzero chance. LLM villagers answer with one small tool call; an invalid answer, or
one that arrives after the options became impossible, falls back or expires
(`dilemma_expired`). Every answer is stored in `engine.answers`, saved, and checked by
replay alongside the decisions.

Kinds: `help`, `theft`, `report`, `response`, `ruling`, `recruit`, `join`.

### Who knows what

- The thief remembers the theft. Within one tile a villager **saw the act** (knows who);
  two or three tiles away, **saw someone near the store** (no identity); further away,
  or inside another building, nothing. The leader **discovers** missing food on the
  next visit to the store.
- Reports arrive as messages and are kept as reported statements, not facts.
- Rulings and side switches are public claims: everyone learns what was decided, not
  whether the theft happened.
- LLM villagers are told their group (name, leader, store, ration, whether they are
  barred), their open help requests, who refused them lately and the help limits. Their
  observation shows a narrow view of their group, without the leader's case notes.
- `/api/events` includes hidden events with `hidden: true`: the theft (`food_stolen`) and
  the engine's dilemma bookkeeping (`dilemma_posed`, `dilemma_answered`,
  `dilemma_expired`, `dilemma_failed`). `/api/groups` shows each group's last ten events
  (also flagged `hidden`), and `/api/citizens/{id}` each villager's own knowledge.

### Version 4 and older recordings

The version 3 reference ledger (`GOLDEN_SHA`) still runs with `rules_version = 3` and is
unchanged. A second ledger, `GOLDEN_SHA_V4`, freezes the three-villager 480-tick run
under version 4. Comparisons record their rules version; older recordings replay under
the rules they were made with, and the version 4 fields are stripped before comparing.
An older live save loads under version 4 with default traits and no groups: its
villagers gain help-asking (and the help, recruit and join choices that follow from
it), but there are no stores to draw from, deposit in or steal from.

### Scripted weights

The scripted weights are those written in Tasks 4–7 (constants and option weights in
`groups.py`, `justice.py` and `sides.py`); **no weight was changed in Task 9**. The story
needed scarcity, not different weights. In ordinary runs food is plentiful and no
theft happens; under scarcity the existing weights produce the whole chain.

The story test (`tests/test_village_story.py`) uses the five-villager village: two
overlapping severe droughts and winter from tick 1 for ten days, run for twelve days;
Oliver (lowest honesty, no group) starts with no food at hunger `hungry_at`; Emma's Table
starts with 3 food in its store and Sophie's Hearth with 16. Help is scarce (one request
a day, never to someone who refused within two days), so the stores are what is left to
take from. The current chain: Arthur refuses Oliver and Oliver takes food from Emma's
Table unseen (tick 7); Emma notices it missing (tick 27) but has no suspect; she invites
Oliver to her group and he joins (tick 46). Later he takes food from Sophie's Hearth
(tick 257); Henry sees it and stays silent. Sophie invites him and he changes sides
(tick 330). He steals from Sophie's Hearth again (tick 460); Emma sees it and tells
Sophie, who accuses him on the report; he denies; she orders him to repay (tick 463);
Emma invites him back with a gift and he changes sides to Emma's Table (tick 470). In
the twelve days: 18 help requests, 11 refusals, 3 thefts, 1 ruling, 1 denial, no
admission, 3 side changes.
