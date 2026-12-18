"""Generate a larger town with 10-20 residents.

Residents get random personality traits, goals and starting places. There is
no storyline: who becomes friends, rivals, traders or hoarders is left to
the simulation.

             homes ─── orchard
               │          │
  fields ── farm ── square ── forest ── grove
                     │
                    well ── lake
"""

import random

from civilization.heuristic_mind import HeuristicMind
from civilization.minds import Mind
from civilization.world import AgentState, Location, ResourceNode, World

NAMES = [
    "Ada", "Bram", "Cleo", "Dov", "Esme", "Finn", "Greta", "Hugo", "Ines", "Jory",
    "Kira", "Lev", "Mira", "Nils", "Oona", "Pavel", "Quinn", "Rosa", "Silas", "Tova",
]  # fmt: skip

TRAITS = [
    "generous", "greedy", "shy", "talkative", "honest", "cunning", "lazy", "diligent",
    "suspicious", "trusting", "cheerful", "grumpy", "patient", "impulsive", "proud",
    "humble", "curious", "cautious", "competitive", "kind",
]  # fmt: skip

GOALS = [
    "accumulate the largest stockpile of goods in town",
    "make as many friends as possible",
    "become the town's main food supplier",
    "never go hungry and help others avoid hunger",
    "become the best trader in town",
    "control the supply of wood",
    "control the supply of water",
    "be respected and trusted by everyone",
    "live a quiet, comfortable life with little work",
    "learn who can be trusted and who cannot",
]

# Where each resource can be gathered.
WORKPLACES = {
    "food": ["farm", "fields", "orchard"],
    "water": ["well", "lake"],
    "wood": ["forest", "grove"],
}


def town_locations() -> dict[str, Location]:
    def node(amount: int, regen: int) -> ResourceNode:
        return ResourceNode(amount=amount, max_amount=amount, regen_per_tick=regen)

    locations = [
        Location(name="square", neighbors=["farm", "homes", "forest", "well"]),
        Location(name="homes", neighbors=["square", "orchard"]),
        Location(name="farm", neighbors=["square", "fields"], resources={"food": node(4, 1)}),
        Location(name="fields", neighbors=["farm"], resources={"food": node(3, 1)}),
        Location(name="orchard", neighbors=["homes"], resources={"food": node(2, 1)}),
        Location(name="well", neighbors=["square", "lake"], resources={"water": node(6, 2)}),
        Location(name="lake", neighbors=["well"], resources={"water": node(10, 3)}),
        Location(name="forest", neighbors=["square", "grove"], resources={"wood": node(4, 1)}),
        Location(name="grove", neighbors=["forest"], resources={"wood": node(4, 1)}),
    ]
    return {loc.name: loc for loc in locations}


def generate_town(n_agents: int = 12, seed: int = 0, climate: bool = True) -> World:
    if not 2 <= n_agents <= len(NAMES):
        raise ValueError(f"n_agents must be between 2 and {len(NAMES)}")
    rng = random.Random(seed)
    locations = town_locations()
    agents = {}
    for name in rng.sample(NAMES, n_agents):
        traits = ", ".join(rng.sample(TRAITS, 3))
        item = rng.choice(sorted(WORKPLACES))
        agents[name.lower()] = AgentState(
            id=name.lower(),
            name=name,
            location=rng.choice(sorted(locations)),
            personality=traits,
            goal=rng.choice(GOALS),
            inventory={item: rng.randint(1, 3)},
        )
    return World(locations=locations, agents=agents, climate_enabled=climate)


def scripted_minds(world: World, seed: int = 0) -> dict[str, Mind]:
    """Rule-based social minds for the generated town, each with a random workplace."""
    rng = random.Random(f"minds-{seed}")
    places = sorted(p for spots in WORKPLACES.values() for p in spots)
    return {
        aid: HeuristicMind(work_location=rng.choice(places), seed=rng.randrange(2**32))
        for aid in sorted(world.agents)
    }
