# Survival: winter, food and illness

Three connected systems on top of the village engine: winter preparation and survival;
food spoilage, preservation, rationing and hidden supplies; illness, healers and medicine.

## What already exists (inspected 2026-12-19)

| Area | Existing | Reused as |
|---|---|---|
| Time | `VillageEngine.step()`: one tick at a time, `ticks_per_day` (40), `_day_boundary` for meals and regrowth | Seasons are a function of the day; survival hooks run per tick (cheap) and per day |
| Weather | `EnvironmentEvent`s: drought, winter (a cold snap), storm, hurricane, lightning hazards; `food_multiplier`, `exact_multiplier` | Season temperature is lowered by an active winter cold snap; winter-season farm yield joins the exact multiplier |
| Houses | `Building(kind="home")`, `Citizen.home`, 1-2 residents each; frontier construction; village-wide `sheltered` flag | A `House` record per home: condition, insulation, woodpile, guests |
| Resources | `Citizen.inventory` (food, wood, tools, stone), village `pantry`, first-contact settlement pantries, clan `Group.store_food` | `food` is fresh food. New items `preserved` and `medicine`, stored like `stone` (only when held) |
| Needs | hunger, energy; weather injuries | New `health` (0-100), `cold` (0-100), `illness` |
| Personality | `Traits` (generosity, honesty, greed, loyalty, fairness...), memory, beliefs, relationships | Weights for every new choice |
| Decisions | `RoutinePolicy` (scripted, cheap) and an LLM policy; **dilemmas**: the engine poses a choice with valid options, the policy answers (traits-weighted script, or the LLM), the engine re-validates before applying | All meaningful choices are dilemmas; routine work stays scripted |
| Leaders | Clan groups with a leader, a shared store and `ration_per_day` | Clan leaders choose the winter plan and the ration policy |
| Knowledge | Memory records per villager; relationships change from events | Hidden food and incubation are not public; discoveries are events with participants |
| UI | Dashboard tabs, villager card, feed filters, 3D map | A new "Survival" tab, header readiness line, card rows, a feed filter |
| Saves | Whole `Village` model in JSON; replays by rules version | New state lives in the village model with defaults |

## Switching it on

The systems run only when the village's rules contain a `survival` block
(`Rules.survival: SurvivalRules | None`). Older saves and the existing scenarios have none,
so they play and replay exactly as before. Bundled scenarios with it on:

- `winter`: the twenty-villager village with its two clans.
- `first_contact_winter`: the two-village scenario.

All balance numbers are in `SurvivalRules` (`survival.py`), one place.

## Design

**Seasons** (`seasons.py`). `season_days` per season, starting in summer so autumn comes
early. Each day has a temperature: the season's typical value plus a small repeatable
variation; an active winter cold snap lowers it further. Autumn starts with a warning built
from real state (firewood, damaged houses, food, medicine), repeated two days before winter.
Winter halves farm and forage output. Herbs cannot be gathered in winter.

**Wood is one resource.** Firewood is ordinary wood carried home and stacked on the house's
woodpile (`StockFirewood`). Wood spent on repairs, tools or buildings is gone from heating.

**Houses** (`shelter.py`). Condition (0-100; under 60 is damaged), insulation (0-2), a
woodpile, capacity (2, or the number of residents if larger), guests. Each morning in cold
weather a house burns the wood it needs: more when damaged, less when insulated, nothing
when it is warm outside. Indoor warmth follows from walls and fuel; status is warm, cool or
cold. Repair (2 wood, a few ticks of work; quicker with a tool) and insulate (2 wood, needs
a sound house) are real tasks that take the villager's time.

**Cold exposure** is checked every few ticks: outside or in a cold house it rises with the
cold, hunger makes it rise faster; in a warm place it falls. Chilled villagers tire faster,
very cold villagers produce less, freezing villagers lose health. It never infects anyone.

**Shelter.** A villager whose house is cold can ask a household with a warm house and room to
take them in: the host answers a dilemma (generosity, affinity, whether the guest is sick).
Capacity is checked when the answer is applied. Guests go home when their house is warm.

**Food** (`provisions.py`). Fresh food is tracked in batches (day made, amount) for every
place it can be: each villager, the village pantries, clan stores. Batches are reconciled with
the actual counts every tick (eaten food comes out of the oldest batch, new food is a new
batch), so no transfer code changed. Food older than its shelf life spoils at the day
boundary (longer in the cold). Preserving (`Preserve`) turns fresh food into `preserved`
food at home, using wood for the smoking fire and time. Meals eat fresh food first, then
preserved. Food that changes hands counts as fresh from that day (documented limitation).

**Rationing.** Each clan leader can set the clan store's policy: normal, reduced (a ration
every other day) or sick first (the sick and weak draw normally, others reduced). The leader
answers a dilemma when the store falls below a few days of food, and again when it recovers.
Draws obey the policy. When rationing begins, members with spare food choose: share it with
the store, keep it, or hide it at home. Hidden food is a separate stash only its owner knows
about; it does not count as theirs when others ask for help. A housemate or guest can
discover it (a repeatable chance each day), which becomes their memory and costs trust.

**Illness** (`illness.py`). One illness, a fever. States: incubating (hidden, not
infectious), sick (mild or serious, infectious), recovering, then immune for a while. It is
caught only through contact: sharing a house overnight with someone sick, or standing within
one tile of them (checked every few ticks, by tile). It arrives through a "sick traveler"
event from the experiment panel, or with a merchant in the cold seasons. Cold and hunger raise
the chance of catching it and of a serious case, and slow recovery; they never start it.
Serious illness costs health and stops work; mild illness makes work harder.

**Healers.** One villager per settlement (a forager, else the most generous) is the healer and
starts with one medicine. Outside winter they can prepare medicine at a forest (time only).
Treating a patient walks to them and takes time; the medicine is taken from the healer's own
inventory when treatment starts, so it cannot be spent twice. Treatment raises the chance of
recovery and halves health loss, never cures instantly. With more patients than medicine the
healer answers a dilemma on whom to treat (severity, waiting time, relationship). Without
medicine a healer or friend can give basic care: company and, if they have food, a meal.
A mildly sick villager chooses whether to stay home (fewer contacts, no work) or keep working.

**Winter plan.** At the autumn warning each clan leader chooses the clan's priority:
firewood, preserving food, or repairs. Members lean toward the plan; a member whose own
house needs something else may disagree (logged). Villagers without a clan use their own
assessment.

**Visibility.** The page is an all-seeing observer: it shows real state, labelled. Villagers
know only what they see or are told: incubation is hidden from everyone, visible illness is
known to people in the same settlement, hidden food only to its owner and anyone who
discovered it.

## Order of work

1. Config, seasons, warnings, temperature.
2. Houses, heating, firewood, repair, insulation, cold exposure, health.
3. Shelter requests.
4. Food batches, spoilage, preservation, estimates, meals.
5. Rationing, hiding, discovery.
6. Illness, contact, healer, medicine, treatment, care, isolation.
7. Routine decisions for preparation, dilemmas, winter plan.
8. API and UI.
9. Tests and scenario runs (prepared village, short village, limited medicine).

## Status (built)

- Rules: `winter.py` (seasons, warnings, houses, heating, cold, health, shelter, winter plan),
  `provisions.py` (freshness, spoilage, preserving, meals, estimates, rationing, hidden food),
  `illness.py` (fever, transmission, healers, medicine, treatment, care, isolation).
- Balance numbers: all in `SurvivalRules` (`survival.py`).
- Villages: `--village winter` (20 villagers) and `--village first_contact_winter`. Every other
  village is unchanged: no `survival` block, no new fields in its saves.
- Decisions (dilemmas, answered by the scripted policy or the LLM, revalidated before applying):
  `winter_plan`, `ration`, `stash`, `shelter`, `isolate`, `treat`. Routine chores (firewood,
  repairs, insulation, preserving, the healer's rounds) come from `RoutinePolicy._survival`; the LLM
  gets the same facts in its prompt and seven survival tools.
- Page: "Winter & health" tab, villager-card rows, "Winter & health" feed filter, and a
  "sick traveler" button (the only new control; it changes conditions only).
- Tests: `tests/test_village_survival.py`.

Known limits: one illness; medicine is a single item (no herb stock); rationing applies to clan
stores and to the public pantry for clan members, not to food villagers hold; the 3D map does not
yet draw snow, smoke or house warmth; the LLM path was not run against a real model.
