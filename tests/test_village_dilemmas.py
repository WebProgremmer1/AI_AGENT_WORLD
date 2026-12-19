"""Engine-posed dilemmas: scripted and LLM answers, expiry, saves and replay.

No real dilemma kind is wired in yet, so these tests register their own handler for the
"help" kind that only logs `test_resolved`.
"""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest

from civilization.llm.budget import CallBudget
from civilization.llm.fake import FakeLLMClient, tool_response
from civilization.village import branches
from civilization.village.branches import Comparison, compare, replay
from civilization.village.dilemmas import Dilemma, Option, scripted_answer
from civilization.village.engine import default_engine
from civilization.village.llm_policy import VillageLLMPolicy
from civilization.village.memory import NOT_REMEMBERED
from civilization.village.model import load_village
from civilization.village.policy import RoutinePolicy
from civilization.village.saves import read_save, restore_engine, write_save

OPTIONS = [Option(id="a", text="Do a", weight=3), Option(id="b", text="Do b", weight=1)]


def dilemma(tick=5, options=OPTIONS, citizen="emma"):
    return Dilemma(
        id=1, kind="help", citizen=citizen, tick=tick, options=options, context=["hungry"]
    )


def register_test_kind(engine, error=None):
    """A handler for the 'help' kind that logs what was chosen; `error` makes it invalid."""
    applied = []

    def valid(d):
        return error

    def apply(d, option):
        applied.append((d.id, option))
        engine._log("test_resolved", d.citizen, f"{d.citizen} chose {option}.", option=option)

    engine.register("help", valid, apply)
    return applied


def engine3():
    return default_engine(load_village("three_citizens"))


# --- scripted answers ----------------------------------------------------------------


def test_scripted_answer_is_repeatable_and_weighted():
    assert scripted_answer(dilemma()) == scripted_answer(dilemma())
    counts = Counter(scripted_answer(dilemma(tick=t)) for t in range(200))
    assert counts["a"] > counts["b"] > 0


def test_zero_weight_option_is_never_chosen():
    options = [Option(id="a", text="a", weight=1), Option(id="never", text="n", weight=0)]
    assert {scripted_answer(dilemma(tick=t, options=options)) for t in range(200)} == {"a"}


# --- the engine flow -------------------------------------------------------------------


class CountingPolicy(RoutinePolicy):
    def __init__(self):
        super().__init__()
        self.decided_at: list[int] = []

    def decide(self, obs):
        self.decided_at.append(obs.tick)
        return super().decide(obs)


def test_engine_answers_before_next_decision_and_records_it():
    e = engine3()
    spy = CountingPolicy()
    e.policies["emma"] = spy
    applied = register_test_kind(e)
    d = e.pose("help", "emma", OPTIONS, ["Emma is hungry."], subject="arthur", amount=2)
    assert d.id == 1 and d.tick == 0 and d.subject == "arthur" and d.amount == 2
    assert e.village.dilemmas == [d] and e.village.next_dilemma_id == 2
    assert e.events[-1].type == "dilemma_posed"
    e.step()
    types = [ev.type for ev in e.events]
    assert "dilemma_answered" in types and "test_resolved" in types
    assert e.answers == [
        {
            "tick": 1,
            "citizen": "emma",
            "dilemma_id": 1,
            "kind": "help",
            "answer": applied[0][1],
            "reason": "scripted",
        }
    ]
    assert 1 not in spy.decided_at  # answering took emma's turn
    assert e.village.dilemmas == []
    e.step()
    assert 2 in spy.decided_at


def test_pose_needs_version_4_and_a_registered_kind():
    e = engine3()
    with pytest.raises(ValueError, match="handler"):
        e.pose("recruit", "emma", OPTIONS, [])  # no handler until a later task adds one
    register_test_kind(e)
    with pytest.raises(ValueError, match="option"):
        e.pose("help", "emma", OPTIONS[:1], [])
    e.rules_version = 3
    with pytest.raises(ValueError, match="version"):
        e.pose("help", "emma", OPTIONS, [])


def test_policy_without_answer_uses_scripted():
    class Bare:
        def decide(self, obs):
            return RoutinePolicy().decide(obs)

    e = engine3()
    e.policies["emma"] = Bare()
    register_test_kind(e)
    d = e.pose("help", "emma", OPTIONS, [])
    e.step()
    assert e.answers[0]["answer"] == scripted_answer(d)
    assert e.answers[0]["reason"] == "scripted"


def test_expired_dilemma_does_nothing():
    e = engine3()
    applied = register_test_kind(e, error="the store is empty")
    e.pose("help", "emma", OPTIONS, [])
    before = {c.id: dict(c.inventory) for c in e.village.citizens.values()}
    e.step()
    expired = [ev for ev in e.events if ev.type == "dilemma_expired"]
    assert len(expired) == 1 and not expired[0].success
    assert "the store is empty" in expired[0].message
    assert applied == [] and "test_resolved" not in {ev.type for ev in e.events}
    assert len(e.answers) == 1 and e.village.dilemmas == []
    assert {c.id: dict(c.inventory) for c in e.village.citizens.values()} == before


def test_dilemma_events_are_not_remembered():
    e = engine3()
    register_test_kind(e, error="gone")
    e.pose("help", "emma", OPTIONS, [])
    e.step()
    kinds = {m.details.get("event_type") for m in e.memory.records.values()}
    assert not kinds & {"dilemma_posed", "dilemma_answered", "dilemma_expired"}


def test_answers_with_an_executor():
    e = engine3()
    e.executor = ThreadPoolExecutor(max_workers=2)
    try:
        applied = register_test_kind(e)
        e.pose("help", "emma", OPTIONS, [])
        for _ in range(5):
            e.step()
            if applied:
                break
        assert applied and len(e.answers) == 1 and e.village.dilemmas == []
    finally:
        e.close()


def test_stale_executor_answer_expires():
    e = engine3()
    e.executor = ThreadPoolExecutor(max_workers=2)
    try:
        applied = register_test_kind(e)
        e.pose("help", "emma", OPTIONS, [])
        e.step()  # submitted; emma is thinking
        assert e.village.citizens["emma"].activity.type == "thinking"
        future, asked, _ = e._pending_answers["emma"]
        future.result()
        e._pending_answers["emma"] = (future, asked - 100, 1)
        e.step()
        assert applied == [] and e.events[-1].type != "test_resolved"
        assert any(ev.type == "dilemma_expired" for ev in e.events)
    finally:
        e.close()


# --- the LLM answer --------------------------------------------------------------------


def test_llm_answer_is_validated():
    client = FakeLLMClient([tool_response("choose", option="b", reason="r")])
    policy = VillageLLMPolicy(client)
    assert policy.answer(dilemma()) == ("b", "r")
    tool = client.requests[0]["tools"][0]
    assert tool.name == "choose"
    assert tool.parameters["properties"]["option"]["enum"] == ["a", "b"]

    bad = VillageLLMPolicy(FakeLLMClient([tool_response("choose", option="zzz", reason="r")]))
    option, reason = bad.answer(dilemma())
    assert option == scripted_answer(dilemma()) and reason.startswith("fallback")

    silent = FakeLLMClient([])
    broke = VillageLLMPolicy(silent, CallBudget(max_calls=0))
    option, reason = broke.answer(dilemma())
    assert option == scripted_answer(dilemma()) and reason.startswith("fallback")
    assert silent.requests == []


def test_llm_prompt_lists_options_and_context():
    client = FakeLLMClient([tool_response("choose", option="a", reason="ok")])
    VillageLLMPolicy(client).answer(dilemma())
    prompt = client.requests[0]["messages"][0].content
    assert "hungry" in prompt and "a: Do a" in prompt and "b: Do b" in prompt


# --- saves and replay ------------------------------------------------------------------


def test_answers_and_open_dilemmas_survive_a_save(tmp_path):
    e = engine3()
    register_test_kind(e)
    e.pose("help", "emma", OPTIONS, [])
    e.step()
    e.pose("help", "arthur", OPTIONS, [])
    write_save(e, tmp_path, "s")
    fresh = engine3()
    restore_engine(fresh, read_save(tmp_path, "s"))
    assert fresh.answers == e.answers
    assert fresh.village.dilemmas == e.village.dilemmas
    assert fresh.village.next_dilemma_id == 3


POSE_TICK = 35


def with_posed_dilemmas(monkeypatch):
    """Every engine compare() and replay() build poses a test dilemma at POSE_TICK."""
    real = branches.default_engine

    def factory(village=None):
        e = real(village)
        register_test_kind(e)
        step = e.step

        def posing_step():
            if e.village.tick == POSE_TICK:
                for cid in sorted(e.village.citizens):
                    e.pose("help", cid, OPTIONS, [f"{cid} must choose."])
            return step()

        e.step = posing_step
        return e

    monkeypatch.setattr(branches, "default_engine", factory)


def test_answers_save_and_replay(tmp_path, monkeypatch):
    e = engine3()
    e.run(30)
    write_save(e, tmp_path, "src")
    with_posed_dilemmas(monkeypatch)
    request = dict(source="src", prefix="d", days=1, event=dict(type="drought"))
    compare(tmp_path, Comparison.model_validate(request))
    data = read_save(tmp_path, "d-event")
    assert len(data["answers"]) == 3 and data["branch"]["answer_start"] == 0
    assert data["village"]["dilemmas"] == []
    assert replay(tmp_path, "d-event")["tick"] == 70

    path = tmp_path / "d-event.json"
    row = data["answers"][0]
    row["answer"] = "b" if row["answer"] == "a" else "a"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="did not match"):
        replay(tmp_path, "d-event")


def test_replay_checks_answer_order(tmp_path, monkeypatch):
    e = engine3()
    e.run(30)
    write_save(e, tmp_path, "src")
    with_posed_dilemmas(monkeypatch)
    request = dict(source="src", prefix="d", days=1, event=dict(type="drought"))
    compare(tmp_path, Comparison.model_validate(request))
    path = tmp_path / "d-base.json"
    data = json.loads(path.read_text())
    data["answers"][0]["dilemma_id"] = 99
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="answer order"):
        replay(tmp_path, "d-base")


def test_pose_rejects_all_zero_weights_and_unknown_fields():
    e = engine3()
    register_test_kind(e)
    zero = [Option(id="a", text="a", weight=0), Option(id="b", text="b", weight=0)]
    with pytest.raises(ValueError, match="weight"):
        e.pose("help", "emma", zero, [])
    with pytest.raises((TypeError, ValueError), match="colour"):
        e.pose("help", "emma", OPTIONS, [], colour="red")
    assert e.pose("help", "emma", OPTIONS, [], subject="noah", amount=2).amount == 2


def test_failing_executor_answer_is_logged_then_falls_back():
    class Broken(RoutinePolicy):
        def answer(self, d):
            raise RuntimeError("boom")

    e = engine3()
    e.policies["emma"] = Broken()
    e.executor = ThreadPoolExecutor(max_workers=2)
    try:
        applied = register_test_kind(e)
        e.pose("help", "emma", OPTIONS, [])
        for _ in range(5):
            e.step()
            if applied:
                break
        failed = [ev for ev in e.events if ev.type == "dilemma_failed"]
        assert applied and len(failed) == 1 and failed[0].success is False
        assert failed[0].actor == "emma"
        assert "dilemma_failed" in NOT_REMEMBERED
    finally:
        e.close()
