"""Talking and perception."""

import pytest
from conftest import FixedMind, make_world

from civilization.actions import Move, Say, Wait
from civilization.engine import Simulation


def town(agent_factory, **locations):
    agents = [agent_factory(aid, location=loc) for aid, loc in locations.items()]
    return make_world(*agents)


@pytest.mark.parametrize(
    ("say", "reason"),
    [
        (Say(to="ada", message="hi"), "cannot talk to yourself"),
        (Say(to="zed", message="hi"), "there is nobody called 'zed'"),
        (Say(to="cleo", message="hi"), "cleo is not here"),
        (Say(to="bram", message="   "), "said nothing"),
        (Say(to="bram", message="x" * 281), "message longer than 280 characters"),
    ],
)
def test_invalid_speech_is_rejected(agent_factory, say, reason):
    world = town(agent_factory, ada="yard", bram="yard", cleo="field")
    minds = {"ada": FixedMind(say), "bram": FixedMind(), "cleo": FixedMind()}
    [event] = [e for e in Simulation(world, minds).step() if e.agent_id == "ada"]
    assert not event.success
    assert event.detail == reason


def test_speech_resolves_before_listener_walks_away(agent_factory):
    world = town(agent_factory, ada="yard", bram="yard")
    minds = {"ada": FixedMind(Say(to="bram", message="wait!")), "bram": FixedMind(Move(to="field"))}
    events = Simulation(world, minds).step()
    said = next(e for e in events if e.agent_id == "ada")
    assert said.success
    assert said.detail == '"wait!"'
    assert said.target == "bram"


def test_who_perceives_what(agent_factory):
    world = town(agent_factory, ada="yard", bram="yard", cleo="yard", dan="field")
    minds = {
        "ada": FixedMind(Say(to="bram", message="secret")),
        "bram": FixedMind(),
        "cleo": FixedMind(),
        "dan": FixedMind(Move(to="yard")),
    }
    sim = Simulation(world, minds)
    sim.run(2)
    seen = {aid: [e.action for e in m.observations[1].recent_events] for aid, m in minds.items()}
    assert "say to bram" in seen["bram"]  # the listener
    assert "say to bram" in seen["cleo"]  # a bystander overhears
    assert "say to bram" in seen["dan"]  # dan arrived in the yard, so it is local now
    assert "move to yard" in seen["ada"]  # arrivals are noticed at the destination


def test_events_elsewhere_are_not_perceived(agent_factory):
    world = town(agent_factory, ada="yard", bram="yard", cleo="field")
    minds = {
        "ada": FixedMind(Say(to="bram", message="hello")),
        "bram": FixedMind(),
        "cleo": FixedMind(Wait()),
    }
    sim = Simulation(world, minds)
    sim.run(2)
    assert not any(e.agent_id == "ada" for e in minds["cleo"].observations[1].recent_events)
