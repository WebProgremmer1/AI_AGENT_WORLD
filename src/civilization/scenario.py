"""The default town and its first three residents.

house ── well
  │       │
market ── farm
  │
forest
"""

from civilization.minds import Mind, ScriptedMind
from civilization.world import AgentState, Location, ResourceNode, World


def default_world() -> World:
    locations = [
        Location(name="house", neighbors=["well", "market"]),
        Location(
            name="well",
            neighbors=["house", "farm"],
            resources={"water": ResourceNode(amount=20, max_amount=20, regen_per_tick=5)},
        ),
        Location(
            name="farm",
            neighbors=["well", "market"],
            resources={"food": ResourceNode(amount=6, max_amount=6, regen_per_tick=1)},
        ),
        Location(name="market", neighbors=["house", "farm", "forest"]),
        Location(
            name="forest",
            neighbors=["market"],
            resources={"wood": ResourceNode(amount=5, max_amount=5, regen_per_tick=1)},
        ),
    ]
    agents = [
        AgentState(
            id="ada",
            name="Ada",
            location="house",
            inventory={"food": 2},
            personality="practical, hard-working, a little stubborn",
            goal="become the most reliable food supplier in town",
        ),
        AgentState(
            id="bram",
            name="Bram",
            location="market",
            personality="sociable, curious, impulsive",
            goal="know everyone and be well liked",
        ),
        AgentState(
            id="cleo",
            name="Cleo",
            location="well",
            inventory={"water": 1},
            personality="careful, thrifty, quietly ambitious",
            goal="build up a comfortable stockpile",
        ),
    ]
    return World(
        locations={loc.name: loc for loc in locations},
        agents={agent.id: agent for agent in agents},
    )


def default_minds() -> dict[str, Mind]:
    return {
        "ada": ScriptedMind(work_location="farm"),  # farmer
        "bram": ScriptedMind(work_location="forest"),  # woodcutter
        "cleo": ScriptedMind(work_location="well"),  # water carrier
    }
