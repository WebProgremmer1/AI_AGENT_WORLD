import pytest
from pydantic import ValidationError

from civilization.world import AgentState, Location, World, clamp_need, shortest_path


def two_rooms(**agents: AgentState) -> World:
    return World(
        locations={
            "a": Location(name="a", neighbors=["b"]),
            "b": Location(name="b", neighbors=["a"]),
        },
        agents=agents,
    )


def test_valid_world_builds():
    world = two_rooms(x=AgentState(id="x", name="X", location="a"))
    assert world.day == 0
    assert world.town_map() == {"a": ["b"], "b": ["a"]}


def test_rejects_unknown_neighbor():
    with pytest.raises(ValidationError, match="unknown location"):
        World(locations={"a": Location(name="a", neighbors=["nowhere"])}, agents={})


def test_rejects_one_way_path():
    with pytest.raises(ValidationError, match="one-way"):
        World(
            locations={
                "a": Location(name="a", neighbors=["b"]),
                "b": Location(name="b", neighbors=[]),
            },
            agents={},
        )


def test_rejects_agent_at_unknown_location():
    with pytest.raises(ValidationError, match="unknown location"):
        two_rooms(x=AgentState(id="x", name="X", location="mars"))


def test_rejects_mismatched_agent_key():
    with pytest.raises(ValidationError, match="key"):
        two_rooms(y=AgentState(id="x", name="X", location="a"))


def test_clamp_need():
    assert clamp_need(-5) == 0
    assert clamp_need(150) == 100
    assert clamp_need(42) == 42


def test_shortest_path():
    town = {"house": ["market"], "market": ["farm", "house"], "farm": ["market"]}
    assert shortest_path(town, "house", "farm") == ["market", "farm"]
    assert shortest_path(town, "farm", "farm") == []


def test_shortest_path_unreachable():
    assert shortest_path({"a": [], "b": []}, "a", "b") == []
