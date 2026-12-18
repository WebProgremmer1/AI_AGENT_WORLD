"""Retrieval, the recall tool, daily reflection and planning."""

from conftest import FixedMind, make_world

from civilization.actions import Say
from civilization.engine import Simulation
from civilization.llm.fake import FakeLLMClient, tool_response
from civilization.llm.types import LLMResponse, ToolResultsMessage
from civilization.llm_mind import LLMMind
from civilization.memory import MemoryEntry, keywords, relevance, retrieve


def mem(tick, text, importance=3):
    return MemoryEntry(tick=tick, text=text, importance=importance)


def test_keywords_drop_stopwords_and_punctuation():
    assert keywords("Bram said: I have the WOOD!") == {"bram", "said", "have", "wood"}


def test_relevance_is_share_of_query_words_found():
    assert relevance("wood bram", "Bram offered me wood") == 1.0
    assert relevance("wood bram", "Cleo has water") == 0.0


def test_retrieve_balances_relevance_recency_and_importance():
    entries = [
        mem(0, "Bram has lots of wood", importance=3),
        mem(1, "I ate food", importance=2),
        mem(2, "It rained", importance=1),
        mem(3, "Cleo shouted at me", importance=9),
    ]
    found = retrieve(entries, "who has wood", now=4, k=2)
    assert [m.text for m in found] == ["Bram has lots of wood", "Cleo shouted at me"]


def test_retrieve_returns_chronological_order():
    entries = [mem(5, "wood b"), mem(1, "wood a")]
    assert [m.tick for m in retrieve(entries, "wood", now=6)] == [1, 5]


def scripted_llm(log):
    """A fake that plans/reflects when asked (no tools) and otherwise waits."""

    def respond(system, messages, tools):
        prompt = messages[0].content
        if tools is None:
            kind = "reflection" if "Reflect on your day" in prompt else "plan"
            log.append(kind)
            text = (
                "Bram is friendly\nFood is scarce"
                if kind == "reflection"
                else "1. Gather food\n2. Talk to Bram"
            )
            return LLMResponse(text=text)
        log.append("decision")
        return tool_response("wait", thought="")

    return respond


def test_plans_each_morning_and_reflects_each_evening(agent_factory):
    log = []
    world = make_world(agent_factory())
    world.ticks_per_day = 3
    mind = LLMMind(FakeLLMClient(scripted_llm(log)))
    Simulation(world, {"ada": mind}).run(7)
    assert log == [
        "plan", "decision", "decision", "decision",
        "reflection", "plan", "decision", "decision", "decision",
        "reflection", "plan", "decision",
    ]  # fmt: skip
    assert mind.plan == "Gather food\nTalk to Bram"
    reflections = [e for e in mind.memory.entries if e.kind == "reflection"]
    assert [r.text for r in reflections][:2] == ["Bram is friendly", "Food is scarce"]
    assert all(r.importance == 8 for r in reflections)


def test_plan_and_reflections_reach_the_turn_prompt(agent_factory):
    log = []
    client = FakeLLMClient(scripted_llm(log))
    world = make_world(agent_factory())
    world.ticks_per_day = 2
    Simulation(world, {"ada": LLMMind(client)}).run(3)
    last_decision = [r for r in client.requests if r["tools"]][-1]["messages"][0].content
    assert "Your plan for today:\n- Gather food" in last_decision
    assert ", insight] Bram is friendly" in last_decision
    plan_request = [r for r in client.requests if r["tools"] is None][-1]["messages"][0].content
    assert "Bram is friendly" in plan_request  # reflections inform the next plan


def test_reflection_sees_the_days_events(agent_factory):
    log = []
    client = FakeLLMClient(scripted_llm(log))
    world = make_world(agent_factory("ada"), agent_factory("bram"))
    world.ticks_per_day = 2
    bram = FixedMind(Say(to="ada", message="I have spare wood"))
    Simulation(world, {"ada": LLMMind(client), "bram": bram}).run(3)
    reflection = next(
        r for r in client.requests if "Reflect on your day" in r["messages"][0].content
    )
    assert "I have spare wood" in reflection["messages"][0].content


def test_recall_tool_answers_then_agent_acts(agent_factory):
    client = FakeLLMClient(
        [
            tool_response("recall", call_id="r1", query="wood"),
            tool_response("rest", thought="remembered"),
        ]
    )
    mind = LLMMind(client, reflect_and_plan=False)
    mind.memory.add(mem(0, "Bram has lots of wood", importance=5))
    sim = Simulation(make_world(agent_factory()), {"ada": mind})
    action = mind.decide(sim.observe("ada"))
    assert action.kind == "rest"
    tool_results = client.requests[1]["messages"][-1]
    assert isinstance(tool_results, ToolResultsMessage)
    assert "Bram has lots of wood" in tool_results.results[0].content
    assert not tool_results.results[0].is_error
