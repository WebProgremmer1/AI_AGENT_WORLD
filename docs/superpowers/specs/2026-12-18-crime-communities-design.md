# Crime, communities and changing sides: first slice

Date: 2026-12-18. Source request: `~/Desktop/Civilization_Crime_Politics_Features.txt`
(the full feature list: crime, witnesses, groups, politics, economic influence,
corruption, justice, interface, selective LLM use).

## Intent

The project owner wants villagers who steal, keep or break their word, belong to
groups, judge each other and change sides. Each villager acts from their own traits,
needs and what they personally know. Nothing is scripted. The goal is emergent stories
the owner can watch and understand, in keeping with the project's learning aim (multi-agent
behaviour from first principles). Ordinary code owns the rules. The LLM is used only
for consequential choices, with a rule-based fallback.

This document covers the **first vertical slice** the request itself proposes:
food theft, witnesses, a group's response, and a rival group's invitation that can lead
the villager to change sides. Later phases (politics, economic influence, corruption,
interface) are outlined at the end and get their own designs.

## Decisions already made by the owner

1. **On in every village.** New games in all bundled villages run with crime and groups.
2. **New rules version, old games locked to their rules.** This becomes rules version 4
   (`world_events.RULES_VERSION`). The three-citizen golden ledger
   (`tests/test_village_golden.py`) and the v1/v2 replay fixtures keep replaying under the
   rules they were made with. A second golden ledger is added for version 4. The existing
   digest is never regenerated.
3. **The game poses dilemmas.** The engine notices a consequential moment and offers one
   villager 2–4 valid options built only from what that villager knows. Scripted
   villagers answer with a trait-weighted rule. LLM villagers answer with one small
   model call. Every answer is recorded so replay stays exact.

## Approaches considered

**Keeping old games intact.**
- *Chosen: rules version 4.* New behaviour is gated by `engine.rules_version >= 4`, the
  way version 3 gated the storm. Clean and explicit. Trade-off: the old golden ledger
  now guards version 3 only, so a version 4 golden is needed.
- *Rejected: make the features rare enough never to occur in the golden run.* Fragile:
  any tuning could break the ledger, and it pushes the features toward invisibility.

**How villagers make consequential choices.**
- *Chosen: engine-posed dilemmas.* One call per real moment, a closed list of valid
  options, knowledge-filtered context, recorded answers.
- *Rejected: theft and joining as ordinary actions.* Every LLM turn becomes a possible
  crime decision, which costs more and makes it harder to keep villagers from using
  knowledge they don't have.

## Goals

- A hungry villager with no legitimate way to eat can steal food, and other villagers
  find out only through what they witness, discover or are told.
- A group can respond to a complaint with a visible consequence.
- A rival group can invite a villager, and accepting has social consequences.
- Every consequential choice comes from that villager's traits, needs and knowledge.
- Works in the free scripted mode (no API key) and in LLM mode.
- Saves and replays stay exact. Older saves load.

## Non-goals (this slice)

- Theft of wood or tools, deliberate fraud in agreements, lying beyond denial.
- Founding or dissolving groups during play, elections, leadership challenges.
- Political and economic influence, bribes, corruption.
- Interface changes in `static/` (Astra's files). This slice adds API data only.

## Anti-goals

- **No omniscience.** A villager never reacts to an event they did not witness, discover
  or hear about. The event log is the truth; memories are what each person knows.
- **No fixed script.** The example story in the request is one possible outcome.
- **No automatic villainy.** Traits weight choices, never decide them. An honest villager
  may steal when starving; a greedy one may not.
- **No LLM call per tick.** Dilemmas fire only at the defined moments.
- **Never change the existing golden digest.**

## Constraints

- Project rules (`CLAUDE.md`): type hints, small modules, tests for new behaviour, mocked
  LLM calls in tests, validate LLM output before acting, no agent framework, ask before
  major architectural changes. This design is that ask.
- `WORKTREES.md`: backend only; API fields are additive; Astra owns `static/`.
- Replay compares the full saved village, events, decisions, memory and relationships.
  New saved fields must be stripped when replaying recordings older than version 4
  (as `food_remainder` is for versions below 3, in `branches.replay`).

## What exists and gets reused

| Request item | Existing system | Change |
| --- | --- | --- |
| Traits | `model.Traits`: generosity, sociability, ambition, risk_tolerance, curiosity | Add greed, honesty, loyalty, fairness. Courage = existing `risk_tolerance`. |
| Limited knowledge | `memory.MemoryBook`: private memories of events a citizen took part in; hearsay kept as reported | Add witness and discovery memories with an evidence strength. |
| Trust, reputation | `relationships.RelationshipBook`: directed trust/affinity/respect, every change with reason and event id | New rules for theft, rulings and switching sides. |
| Agreements | `contracts.py`, `Contract` with kept/broken | Unchanged in this slice. |
| Shared food | `Village.pantry` (public, at the market) | Unchanged. Groups get their own store. |
| Decisions | `RoutinePolicy` (scripted), `LLMPolicy` (one tool call per decision), `engine.decisions` recorded for replay | New dilemma path beside them. |

## The design

### Traits

`Traits` gains `greed`, `honesty`, `loyalty`, `fairness` (0–1). Defaults of 0.5 let older
saves and village files load. Every bundled village file gets hand-chosen values that
fit each villager's written personality.

### Groups

New `Group` model in `Village.groups: dict[str, Group]`:
`id, name, purpose, founder, leader, members, store_food, store_door (building id),
ration_per_day, barred (members denied store access), history (event ids)`.
Each citizen gets `group: str | None` and `drawn_today: int`.

Groups are seeded from the village files (new `[[groups]]` tables). The store sits at
the leader's home. A member may draw up to `ration_per_day` (default 1) from the store
per day with a new `DrawRation` action, and may deposit with `Deposit`. The scripted
policy deposits spare food beyond a few days' meals, scaled by generosity, and draws a
ration when hungry and out of food.

Seeding (builder proposes names; owner can rename):
- three villagers: Emma and Arthur in one group; Oliver a one-person group with his own
  store at his home, so a rival invitation is possible even in the smallest village.
  *(Designer's call: without a second group nobody can invite, and the side-switch could
  never happen in the reference village.)*
- five, ten, twenty: two groups each, roughly balanced, with a few independents.

### Asking for help

*(Designer's call, filling a gap the reviewer found: the theft, ruling and recruit rules
all depend on a refused request for help, which nothing records today.)*

A new `AskForHelp(to, food)` action sends a structured request to one villager (the
scripted policy asks its own group's leader first, then a friend). The asked villager
gets the **help dilemma**: give a ration from the group store (leaders only, store not
empty), give some of their own food, or refuse. Generosity, their own food reserve,
affinity and trust weigh in. A request not answered by the end of the next day counts
as refused. Both outcomes are logged (`help_given`, `help_refused`) and remembered by the
two people involved. The asker's memory of a refusal is what later makes theft and
accepting an invitation more likely, and the refuser's memory is the motive a leader
can use to suspect someone.

### Theft

When a citizen stands at a group store's door and is not allowed to draw more (not a
member, barred, or already drew today's ration), and they are hungry (`hunger >=
hungry_at`) with no food, the engine poses the **theft dilemma**, at most once per
citizen per day:
- take N food from the store (N = what one meal needs, bounded by the store);
- leave and ask the group's leader for help (a message);
- leave.

The scripted policy weighs: hunger, honesty (strongly against), greed, risk tolerance,
whether someone is in sight, and trust toward the group. The scripted policy also gets
a reason to go to a store: when hungry, out of food, unable to trade and the pantry is
empty, it walks to the nearest group store.

A theft is logged as a hidden event (`food_stolen`, actor = thief, target = group) that
only the actor remembers directly.

### Witnesses and discovery

Proximity is computed by code at the moment of the theft:
- within 1 tile with a clear line: **saw the act** (knows who and what);
- 2–3 tiles: **saw someone near the store** (no identity);
- the store's group leader, on next visiting the store: **discovered missing food** (the
  exact amount, no identity).

Each becomes a private memory with `evidence: "saw_act" | "saw_near" | "discovered"`.
Witness memories are written through `MemoryBook` like other memories, tagged with the
hidden event id, so the truth and each person's knowledge stay separate.

### Telling and complaining

- A witness who **saw the act** gets the **report dilemma** at their next decision: tell the
  group leader, say nothing, or confront the thief. Loyalty and affinity toward the thief
  weigh against telling; fairness and trust in the group weigh for it.
- A report is delivered as a message and stored by the leader as a reported statement
  (not a fact), naming the source.
- The leader, once they know of missing food, gets the **ruling dilemma** when they have
  a suspect: either a report naming someone, or a member they know asked for help and was
  refused in the last two days (motive they can know). Options: forgive; demand
  repayment of the amount; bar from the store for a few days; expel from the group;
  take no action (insufficient evidence). Strong evidence makes punishment likelier;
  suspicion alone favours a warning or no action. Fairness and the leader's trust in
  the suspect weigh in.
- The accused gets the **response dilemma**: admit, deny. Denial is a lie only if they
  did it. Honesty weighs against lying. A denial against a report from a trusted witness
  lowers the leader's trust in the accused further.

A ruling is a public announcement (`ruling_announced`): everyone in the village learns
what the group decided and about whom, as a reported claim, not the truth of the theft.
Consequences apply by code: repayment becomes a `Contract` from the thief to the
group's leader, delivered into the store (agreements stay between two villagers, so the
existing trust rules still work; a broken repayment lowers the leader's own trust in the
debtor), barring sets `barred`, expulsion clears membership. *(Designer's call.)*

### Invitations and changing sides

The leader of another group may get the **recruit dilemma** after learning (from a ruling
announcement or a request for help) that a villager outside their group, or treated
harshly by theirs, is struggling. Options: invite with a gift of food, invite without,
do nothing. Generosity and ambition weigh in.

The invited villager gets the **join dilemma**: accept, decline. Loyalty and trust in the
current group weigh against; hunger, the harshness of the ruling, trust in the inviter
and the gift weigh for.

Accepting moves membership and logs `changed_sides`, announced publicly like a ruling
("Leo left Farm Lane and joined the Millers"): everyone learns that it happened, but
not why. *(Designer's call: joining a group is public in a village this size, and if only
nearby witnesses learned, the main consequence would rarely happen.)* Relationship rules: former group
members who learn of it lose trust and affinity toward the villager, scaled by their own
loyalty; members who thought the ruling unfair (fairness high, and they know of it)
lose less, or lose trust in their own leader instead. The new group's members gain
nothing automatically.

### Dilemmas: the shared mechanism

`dilemmas.py` (new):
- `Dilemma(kind, citizen, tick, options: list[Option], context: list[str])` where
  context is built only from the citizen's memories and observation.
- Posed by engine rules at the end of the citizen's turn. Answered before the citizen's
  next decision.
- `RoutinePolicy.answer(dilemma)` → option id (trait-weighted). The code has no
  randomness today; answers come from a hash of (citizen, tick, kind) so runs repeat
  exactly without saving a random state.
- `LLMPolicy.answer(dilemma)` → one tool call whose only argument is the option id and a
  one-line reason. Invalid, unavailable or over budget → the scripted answer, logged as
  a fallback.
- Every answer is appended to `engine.decisions` as `{"tick", "citizen", "dilemma": kind,
  "answer", "reason", "fallback"}`. Replay's recorded policy returns the recorded
  answer and checks the order, as it does for decisions.

### Rules version and old saves

- `RULES_VERSION = 4`. Everything above runs only when `engine.rules_version >= 4`.
- Version 3 and older: groups loaded from village files exist but are inert; no
  dilemma is ever posed. The existing golden test pins `rules_version = 3`, so its
  digest stays exactly as it is.
- A new golden test records the three-villager run under version 4. The scenario test
  that must show theft, report, ruling and a side switch runs on a seeded scarcity
  setup (a long severe drought); the golden simply freezes whatever the ordinary
  three-villager run does.
- Replay strips `groups`, the citizen's `group` and `drawn_today`, and the four new
  traits from recordings older than version 4 (as `branches.replay` strips
  `food_remainder`).
- An older live save loads under version 4 with default traits, no groups (the save
  has none), and continues.

### What the player can see (API only in this slice)

- `/api/citizens/{id}` adds traits, group and role, and the villager's own recent
  knowledge of thefts and rulings.
- New `/api/groups`: name, purpose, leader, members, store, barred, recent history.
- The player sees the truth, as in the request's example log ("Leo stole two berries
  from Maya's storage. Noah saw someone leaving but could not identify them."). The
  event feed includes hidden events with a new `hidden: true` field, so the page can
  style them as "only you know this". *(Designer's call: the reviewer noticed the draft
  said this two ways. An extra field keeps the API change additive.)*
- What villagers know is shown per villager: `/api/citizens/{id}` lists that villager's
  own memories of thefts, help, rulings and side switches, with evidence strength.

Astra gets a note in `WORKTREES.md` with the new fields.

## Testing

- Unit tests per dilemma: options offered only when valid; scripted answers move with
  traits as intended; LLM answers validated, invalid → fallback (mocked client).
- Knowledge tests: a villager out of range never gains a memory of a theft; a ruling
  reaches everyone as a reported claim.
- Scenario test: a seeded three-villager scarcity run where theft, a report, a ruling
  and a side switch occur, with the event log checked for the expected story beats
  (any order the rules allow).
- Golden: the existing digest unchanged under version 3; a new version 4 digest.
- Replay: a version 4 comparison with a theft replays exactly; v1/v2 fixtures still pass.

## Later phases (separate designs)

2. Resource theft and agreements broken for a reason (unavailable, pressured).
3. Founding, joining and leaving groups during play.
4. Political influence (proposals, leader choice through the existing ballot mechanism)
   and economic influence (gifts and terms for support).
5. Corruption: a leader taking from the store, bribes, discovery and challenges.
6. Interface in `static/` with Astra: profiles, group pages, truth vs belief view.
7. Wider LLM use for the dilemmas above, with budgets per day.

## Left to the builder

- Exact weights in the scripted answers (tune so that in the twenty-villager scarcity
  scenario thefts happen but stay rare, and both forgiving and punishing rulings occur).
- Group names and seeding per village (owner can rename).
- Durations: barring days, repayment deadline.
- Message wording.
