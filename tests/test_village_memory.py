"""Spec milestone 3: private memory with sources, bounded retrieval and reflection (spec §9)."""

from test_village import Scripted, engine_with, place
from test_village_relationships import GIFT, traded
from test_village_social import events_of, side_by_side

from civilization.llm.budget import CallBudget
from civilization.llm.fake import FakeLLMClient, tool_response
from civilization.village.actions import Decision, ProposeTrade, SendMessage, Work
from civilization.village.events import Event
from civilization.village.factory import build_village
from civilization.village.llm_policy import VillageLLMPolicy
from civilization.village.memory import BeliefDraft, ReflectionContext
from civilization.village.model import Items
from civilization.village.prompts import turn_prompt
from civilization.village.reflection import mock_reflect


def citing(e, cid, event_id):
    return [m for m in e.memory.of(cid) if event_id in m.source_event_ids]


def gifted():
    e = engine_with(emma=Scripted(GIFT))
    side_by_side(e)
    e.step()
    return e, events_of(e, "gift_given")[0]


def test_gift_creates_memories_for_both_sides_citing_the_event():
    e, gift = gifted()
    (arthur_mem,) = citing(e, "arthur", gift.id)
    (emma_mem,) = citing(e, "emma", gift.id)
    assert arthur_mem.content == "Emma gave me 2 food as a gift."
    assert emma_mem.content == "I gave Arthur 2 food as a gift."
    assert arthur_mem.provenance == "personally_observed"
    assert set(arthur_mem.participants) == {"emma", "arthur"}
    assert "food" in arthur_mem.tags and "gift" in arthur_mem.tags
    assert arthur_mem.kind == "episodic"


def test_unrelated_citizen_gets_no_memory():
    e, gift = gifted()
    assert citing(e, "oliver", gift.id) == []


def test_message_becomes_reported_statement():
    e = engine_with(emma=Scripted(SendMessage(recipient_id="arthur", text="The farm is dry.")))
    e.run(2)
    heard = [m for m in e.memory.of("arthur") if m.provenance == "reported_statement"]
    assert heard[0].content == 'Emma told me: "The farm is dry."'
    assert heard[0].confidence < 1


def test_working_window_and_caps_are_bounded():
    e = engine_with()
    for i in range(1, 2001):
        kind = "went_hungry" if i % 2 else "work_completed"
        e.memory.record_event(
            Event(id=10_000 + i, tick=i, type=kind, actor="emma", message="x", data={"food": 1}),
            e.village,
        )
    assert len(e.memory.working["emma"]) == 8
    assert len(e.memory.episodic["emma"]) <= 200
    assert len(e.memory.of("emma")) <= 8 + 200
    recall = e.memory.retrieve("emma", people={"arthur"}, tags={"food"}, now=2000)
    assert len(recall.episodic) <= 5
    assert len(recall.beliefs) <= 3
    assert len(recall.working) == 8


def test_later_decision_recalls_earlier_interaction():
    arthur = Scripted()
    e = engine_with(emma=Scripted(GIFT), arthur=arthur)
    side_by_side(e)
    e.step()
    place(e, "arthur", "forest")  # a day of work pushes the gift out of his recent window
    arthur.queue += [Decision(action=Work())] * 9
    e.run(2 * e.village.rules.ticks_per_day)
    offer = ProposeTrade(recipient_id="arthur", gives=Items(food=1), requests=Items(wood=2))
    e.village.citizens["emma"].inventory["food"] = 5  # she ate hers in the meantime
    e.policies["emma"].queue.append(Decision(action=offer))
    e.run(3)
    shown = [obs for obs in arthur.seen if obs.offers_for_me][0]
    remembered = [m.content for m in shown.recall.episodic]
    assert "Emma gave me 2 food as a gift." in remembered
    assert "Emma gave me 2 food as a gift." not in [m.content for m in shown.recall.working]
    assert "What you remember" in turn_prompt(shown)
    assert "Emma gave me 2 food as a gift." in turn_prompt(shown)


def test_two_citizens_remember_the_same_trade_differently():
    e = traded()
    trade = events_of(e, "trade_accepted")[0]
    (emma_mem,) = citing(e, "emma", trade.id)
    (arthur_mem,) = citing(e, "arthur", trade.id)
    assert emma_mem.content != arthur_mem.content
    assert emma_mem.content == "I traded 2 food to Arthur for 1 wood."
    assert arthur_mem.content == "I traded 1 wood to Emma for 2 food."


def test_mock_reflection_cites_real_memories():
    e = traded()
    ctx = ReflectionContext(citizen_id="emma", name="Emma", day=0, memories=e.memory.of("emma"))
    drafts = mock_reflect(ctx)
    assert drafts
    own = {m.memory_id for m in e.memory.of("emma")}
    assert all(set(d.source_memory_ids) <= own and d.source_memory_ids for d in drafts)
    (belief, *_) = e.memory.add_beliefs("emma", drafts, now=e.village.tick)
    assert belief.kind == "semantic"
    assert belief.provenance == "inference"
    assert "wood" in belief.content and "food" in belief.content


def test_mock_village_forms_beliefs_at_the_day_boundary():
    engine, _ = build_village("mock", "three_citizens")
    engine.run(3 * engine.village.rules.ticks_per_day)
    beliefs = [m for cid in engine.village.citizens for m in engine.memory.of(cid)]
    assert any(m.kind == "semantic" for m in beliefs)
    assert events_of(engine, "reflected")


def test_add_beliefs_drops_unknown_citations():
    e, gift = gifted()
    (mine,) = citing(e, "arthur", gift.id)
    (emmas,) = citing(e, "emma", gift.id)
    drafts = [
        BeliefDraft(content="Emma is generous.", source_memory_ids=[mine.memory_id]),
        BeliefDraft(content="Made up.", source_memory_ids=["mem-999"]),
        BeliefDraft(content="Someone else's.", source_memory_ids=[emmas.memory_id]),
        BeliefDraft(content="Uncited.", source_memory_ids=[]),
    ]
    stored = e.memory.add_beliefs("arthur", drafts, now=1)
    assert [b.content for b in stored] == ["Emma is generous."]


def test_llm_reflection_returns_cited_beliefs_within_budget():
    e, gift = gifted()
    (mine,) = citing(e, "arthur", gift.id)
    client = FakeLLMClient(
        [
            tool_response(
                "record_beliefs",
                beliefs=[
                    {"content": "Emma helps people.", "source_memory_ids": [mine.memory_id]},
                    {"content": "Invented.", "source_memory_ids": ["mem-999"]},
                ],
            )
        ]
    )
    budget = CallBudget(5)
    policy = VillageLLMPolicy(client, budget)
    ctx = ReflectionContext(
        citizen_id="arthur", name="Arthur", day=0, memories=e.memory.of("arthur")
    )
    drafts = policy.reflect(ctx)
    assert budget.calls == 1
    assert len(drafts) == 2
    stored = e.memory.add_beliefs("arthur", drafts, now=1)
    assert [b.content for b in stored] == ["Emma helps people."]
    assert mine.memory_id in client.requests[0]["messages"][0].content


def test_llm_reflection_failure_returns_nothing():
    policy = VillageLLMPolicy(FakeLLMClient([tool_response("move_to", destination_id="farm")]))
    ctx = ReflectionContext(citizen_id="arthur", name="Arthur", day=0, memories=[])
    assert policy.reflect(ctx) == []


def test_replayed_event_creates_no_duplicate_memory():
    e, gift = gifted()
    count = len(e.memory.of("arthur"))
    assert e.memory.record_event(gift, e.village) == []
    assert len(e.memory.of("arthur")) == count


def test_mock_belief_wording_uses_singular_units():
    from civilization.village.memory import MemoryRecord

    trade = MemoryRecord(
        memory_id="mem-1",
        agent_id="emma",
        kind="episodic",
        content="I traded 3 food to Oliver for 1 tool.",
        created_tick=5,
        salience=0.7,
        provenance="personally_observed",
        details={"event_type": "trade_accepted", "gave_food": 3, "got_tools": 1},
    )
    ctx = ReflectionContext(citizen_id="emma", name="Emma", day=0, memories=[trade])
    (belief,) = mock_reflect(ctx)
    assert belief.content == "I traded 3 food for 1 tool recently: about 3.0 food per tool."
