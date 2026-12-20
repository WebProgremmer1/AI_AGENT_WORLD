


# AI_AGENT_WORLD

AI Agent World is a 3D village simulator. Watch villagers build homes, grow food,
trade, prepare for winter, and decide how to respond when they meet another
settlement. Each villager has their own goals, supplies, relationships, and memories.

## Gameplay

### Winter

https://github.com/user-attachments/assets/9fa8c2ce-1463-46e3-9cd6-8c8d9390b3b9

### Villager relationships

![Relationship map showing a villager's friendships and feuds](docs/media/relationship.png)

### Hurricane

![A hurricane hitting Riverside and Hill](docs/media/storm.png)

## Quick start

On macOS, double-click `Village.command`. It starts the two-village founding scenario
with 20 villagers in free scripted mode. You can also run it from the terminal:

```sh
uv sync
uv run civilization village --village first_contact_frontier
```

Open the [village dashboard](http://127.0.0.1:8000) and press **Play**. Use **Step**
to advance one tick at a time, or select a villager to see what they’re doing and why.



<img width="844" height="1016" alt="winter" src="https://github.com/user-attachments/assets/70afbbb5-acb4-4ca6-9533-7d90ec4cf8e1" />

## Main features

### Build and grow two villages

Riverside and Hill start on empty ground. Villagers have some food and tools but
**zero wood**. They gather wood from their local forests and spend it to build homes,
farms, markets, and workshops. Construction takes game time, and **Survey site** lets
you expand into new land.

Fields start bare. Farmers sow seeds, the crops visibly grow on the 3D map, and the
villagers harvest them when they’re ready. Each settlement has its own residents,
pantry, and forest stock.

### First contact

A closed mountain pass initially keeps the villages apart. When it opens, villagers
still have to travel and discover each other. They can greet, observe, leave, threaten,
or warn their neighbours. Those choices affect trust and tension. The villages can
trade, stay apart, or enter a dispute. The **First-contact chronicle** records how
the encounter unfolds.

### Work, trade, and visitors

Villagers work at different jobs, carry their own supplies, share food, give gifts,
and make promises to deliver goods later. A trade goes through only when both sides
agree and have the goods. A **wealthy merchant** arrives at a finished market wearing
gold with animated coins. If there’s no finished market, the merchant waits.

### Weather and disasters

| Event | What happens |
| --- | --- |
| **Rainstorm** | Rain lasts two game days by default and cuts field output to 30%. Repairing the workshop lets villagers use it while the rain continues. |
| **Lightning** | A strike can start a short-lived fire. Lightning and fire can temporarily injure nearby villagers. |
| **Drought and winter weather** | Fields can stop producing food, and growing crops can be lost. Villagers can still eat stored food. |
| **Hurricane** | Strong wind, sideways rain, and flying debris appear on the map. The event clears forest stock and stops farming and forest regrowth until it ends. |

### Clans, rumors, and conflict

Villagers can ask their clan for food, steal when desperate, report what they saw, or
change sides. Leaders can investigate accusations and decide how to respond.
Villagers act on what they witnessed or heard, so a rumor can affect relationships
even if it’s wrong.

Disputes can escalate into demands, votes, and war over resource sites.
Confrontations can cause injuries and temporarily shift control of a site. Clans
can also negotiate compensation, a ceasefire, or peace.

### Winter survival and illness

The `first_contact_winter` and `winter` scenarios add seasons, heating, food spoilage,
rationing, and illness. Villagers can stock firewood, insulate homes, ask neighbours
for shelter, and preserve food. Illness spreads through contact, and healers can
provide medicine and care. The **Winter & health** panel shows temperatures,
household readiness, food reserves, and illness.

### Follow the story or run an experiment

Rotate or zoom the 3D map, follow a villager, inspect their decisions and memories,
or filter the event feed. Use **Make something happen** to schedule a hurricane,
merchant arrival, or other event. You can save and reload a village, or compare two
scripted runs from the same save to see how an event changed the outcome.

## How villagers decide

- **Scripted mode** is free and runs locally. Villagers use game rules and act on
  their own needs, resources, and information.
- **Claude mode** uses an Anthropic API key to ask Claude for decisions at
  meaningful moments. The game checks each action before applying it. Villagers
  keep working, gathering, and building through routine rules after the API call
  cap is reached.
