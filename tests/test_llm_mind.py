"""LLMMind's tool loop, driven by a scripted fake LLM (no network)."""

import pytest
from conftest import FixedMind, make_world

from civilization.actions import Gather, Move, Rest
from civilization.engine import Simulation
from civilization.llm.budget import CallBudget
from civilization.llm.fake import FakeLLMClient, tool_response
from civilization.llm.types import LLMError, LLMResponse, ToolCall, ToolResultsMessage, Usage
from civilization.llm_mind import NO_TOOL_NUDGE, LLMMind


def quiet_mind(*args, **kwargs):
    """An LLMMind without daily reflection/planning, to test one decision at a time."""
    return LLMMind(*args, reflect_and_plan=False, **kwargs)


def observe(agent_factory, **agent_kwargs):
    world = make_world(agent_factory(**agent_kwargs))
    return Simulation(world, {"ada": FixedMind()}).observe("ada")


def test_tool_call_becomes_action(agent_factory):
    client = FakeLLMClient([tool_response("move", to="field", thought="food is there")])
    action = quiet_mind(client).decide(observe(agent_factory))
    assert action == Move(to="field", thought="food is there")


def test_prompts_carry_identity_and_situation(agent_factory):
    client = FakeLLMClient([tool_response("rest", thought="")])
    obs = observe(agent_factory, personality="grumpy baker", goal="open a bakery")
    quiet_mind(client).decide(obs)
    request = client.requests[0]
    assert "grumpy baker" in request["system"]
    assert "open a bakery" in request["system"]
    assert "You are at the yard" in request["messages"][0].content
    assert {t.name for t in request["tools"]} >= {"move", "gather", "rest"}


def test_text_without_tool_call_gets_nudged(agent_factory):
    client = FakeLLMClient(
        [LLMResponse(text="Hmm, let me think."), tool_response("rest", thought="")]
    )
    mind = quiet_mind(client)
    assert mind.decide(observe(agent_factory)) == Rest()
    second_request = client.requests[1]["messages"]
    assert second_request[-1].content == NO_TOOL_NUDGE


def test_invalid_arguments_are_reported_back_then_retried(agent_factory):
    client = FakeLLMClient(
        [
            tool_response("gather", thought="oops"),  # missing "item"
            tool_response("gather", item="food", thought="fixed"),
        ]
    )
    assert quiet_mind(client).decide(observe(agent_factory)) == Gather(item="food", thought="fixed")
    feedback = client.requests[1]["messages"][-1]
    assert isinstance(feedback, ToolResultsMessage)
    assert feedback.results[0].is_error
    assert "item" in feedback.results[0].content


def test_unknown_tool_is_reported_as_error(agent_factory):
    client = FakeLLMClient(
        [tool_response("teleport", to="moon"), tool_response("wait", thought="fine")]
    )
    assert quiet_mind(client).decide(observe(agent_factory)).kind == "wait"
    assert client.requests[1]["messages"][-1].results[0].is_error


def test_gives_up_after_max_steps(agent_factory):
    client = FakeLLMClient([LLMResponse(text="...")] * 3)
    mind = quiet_mind(client, max_steps=3)
    assert mind.decide(observe(agent_factory)).kind == "wait"
    assert mind.traces[-1].error == "no valid action after retries"
    assert len(client.requests) == 3


def test_refusal_means_wait(agent_factory):
    client = FakeLLMClient([LLMResponse(stop_reason="refusal")])
    assert quiet_mind(client).decide(observe(agent_factory)).kind == "wait"


def test_budget_stops_calls_and_tracks_usage(agent_factory):
    usage = Usage(input_tokens=100, output_tokens=10)
    response = tool_response("rest", thought="")
    response.usage = usage
    client = FakeLLMClient([response])
    budget = CallBudget(max_calls=1)
    mind = quiet_mind(client, budget)
    assert mind.decide(observe(agent_factory)) == Rest()
    assert budget.usage.input_tokens == 100
    assert mind.decide(observe(agent_factory)).kind == "wait"  # budget spent
    assert len(client.requests) == 1


def test_transient_error_means_wait_but_fatal_error_raises(agent_factory):
    def flaky(system, messages, tools):
        raise LLMError("timeout")

    def broken(system, messages, tools):
        raise LLMError("bad key", fatal=True)

    assert quiet_mind(FakeLLMClient(flaky)).decide(observe(agent_factory)).kind == "wait"
    with pytest.raises(LLMError):
        quiet_mind(FakeLLMClient(broken)).decide(observe(agent_factory))


def test_first_valid_action_wins_when_several_are_called(agent_factory):
    response = LLMResponse(
        tool_calls=[
            ToolCall(id="a", name="rest", arguments={"thought": ""}),
            ToolCall(id="b", name="move", arguments={"to": "field", "thought": ""}),
        ],
        stop_reason="tool_use",
    )
    assert quiet_mind(FakeLLMClient([response])).decide(observe(agent_factory)) == Rest()


def test_thoughts_and_rejections_flow_through_the_engine(agent_factory):
    client = FakeLLMClient(
        [
            tool_response("move", to="moon", thought="adventure!"),
            tool_response("wait", thought="ok then"),
        ]
    )
    sim = Simulation(make_world(agent_factory()), {"ada": quiet_mind(client)})
    [first] = [e for e in sim.step() if e.kind == "action"]
    assert first.thought == "adventure!"
    assert not first.success
    sim.step()
    second_prompt = client.requests[1]["messages"][0].content
    assert "REJECTED" in second_prompt
    assert "not adjacent" in second_prompt
