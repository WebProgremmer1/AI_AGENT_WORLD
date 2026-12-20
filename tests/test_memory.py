from conftest import FixedMind, make_world

from civilization.actions import Say
from civilization.engine import Simulation
from civilization.events import Event
from civilization.llm.fake import FakeLLMClient, tool_response
from civilization.llm_mind import LLMMind
from civilization.memory import (
    MemoryEntry,
    MemoryStream,
    describe_event,
    importance_of,
    memories_from_events,
)


def quiet_mind(*args, **kwargs):
    return LLMMind(*args, reflect_and_plan=False, **kwargs)


def ev(**kwargs):
    return Event(tick=1, kind="action", **kwargs)


def test_describe_event_from_each_point_of_view():
    said = ev(agent_id="bram", action="say to ada", detail='"hi"', target="ada")
    assert describe_event(said, "ada") == 'bram said to me: "hi"'
    assert describe_event(said, "cleo") == 'I overheard bram say to ada: "hi"'
    assert describe_event(said, "bram") == 'I did: say to ada ("hi")'
    failed = ev(agent_id="ada", action="gather food", success=False, detail="no food left")
    assert describe_event(failed, "ada") == "I tried to gather food but failed: no food left"


def test_status_is_first_person():
    starving = Event(tick=1, agent_id="ada", kind="status", detail="is starving")
    assert describe_event(starving, "ada") == "I am starving"
    assert describe_event(starving, "bram") == "ada is starving"


def test_importance_ranks_social_and_survival_events_higher():
    said_to_me = ev(agent_id="bram", action="say to ada", target="ada")
    routine = ev(agent_id="bram", action="gather food")
    starving = Event(tick=1, agent_id="ada", kind="status", detail="is starving")
    assert importance_of(starving, "ada") > importance_of(said_to_me, "ada")
    assert importance_of(said_to_me, "ada") > importance_of(routine, "ada")


def test_stream_forgets_unimportant_old_memories_first():
    stream = MemoryStream(capacity=3)
    stream.add(MemoryEntry(tick=0, text="big", importance=9))
    stream.add(MemoryEntry(tick=1, text="small", importance=1))
    stream.add(MemoryEntry(tick=2, text="mid", importance=5))
    stream.add(MemoryEntry(tick=3, text="new", importance=2))
    assert [e.text for e in stream.entries] == ["big", "mid", "new"]


def test_recent_excludes_later_ticks():
    stream = MemoryStream()
    for t in range(5):
        stream.add(MemoryEntry(tick=t, text=str(t), importance=1))
    assert [e.text for e in stream.recent(2, before_tick=3)] == ["1", "2"]


def test_memories_from_events():
    [memory] = memories_from_events(
        [ev(agent_id="bram", action="say to ada", detail='"yo"', target="ada")], "ada"
    )
    assert memory.importance == 6
    assert memory.text == 'bram said to me: "yo"'


def test_llm_agent_remembers_beyond_the_last_tick(agent_factory):
    world = make_world(agent_factory("ada"), agent_factory("bram"))
    client = FakeLLMClient(lambda system, messages, tools: tool_response("wait", thought=""))
    bram = FixedMind(Say(to="ada", message="meet me at the field"))
    sim = Simulation(world, {"ada": quiet_mind(client), "bram": bram})
    sim.run(3)
    tick1_prompt = client.requests[1]["messages"][0].content
    tick2_prompt = client.requests[2]["messages"][0].content
    assert "meet me at the field" in tick1_prompt.split("What happened last tick:")[1]
    assert "meet me at the field" in tick2_prompt.split("Things you remember")[1]
