"""Shared test helpers: a tiny world and minds with predictable behaviour."""

import pytest

from civilization.actions import Action, Wait
from civilization.observation import Observation
from civilization.world import AgentState, Location, ResourceNode, World


class FixedMind:
    """Plays a fixed list of actions, then waits. Records what it observed."""

    def __init__(self, *actions: Action):
        self.actions = list(actions)
        self.observations: list[Observation] = []

    def decide(self, observation: Observation) -> Action:
        self.observations.append(observation)
        action = self.actions.pop(0) if self.actions else None
        return action if action is not None else Wait()


def make_world(*agents: AgentState, food: int = 1, food_regen: int = 0) -> World:
    """Two connected locations: 'yard' (empty) and 'field' (has food)."""
    return World(
        locations={
            "yard": Location(name="yard", neighbors=["field"]),
            "field": Location(
                name="field",
                neighbors=["yard"],
                resources={
                    "food": ResourceNode(amount=food, max_amount=5, regen_per_tick=food_regen)
                },
            ),
        },
        agents={a.id: a for a in agents},
    )


@pytest.fixture
def agent_factory():
    def build(agent_id: str = "ada", location: str = "yard", **kwargs) -> AgentState:
        return AgentState(id=agent_id, name=agent_id.title(), location=location, **kwargs)

    return build
