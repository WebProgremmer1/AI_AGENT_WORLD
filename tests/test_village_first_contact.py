from civilization.village.actions import ContactResponse, MoveTo, SendMessage
from civilization.village.engine import default_engine
from civilization.village.first_contact import EAST, PASS, WEST, build
from civilization.village.model import load_village
from civilization.village.saves import engine_state, restore_engine


def test_villages_produce_independently_before_opening():
    engine = default_engine(build(200, 17, 4, 8, 31))
    v = engine.village
    world = v.first_contact
    west = next(c for c in v.citizens.values() if world.residents[c.id] == WEST)
    east = next(c for c in v.citizens.values() if world.residents[c.id] == EAST)
    assert engine._path(west, east.tile) is None
    assert engine.validate(west, MoveTo(destination_id=PASS))
    assert engine.validate(west, SendMessage(recipient_id=east.id, text="Hello"))
    assert "hill_farm" not in engine.observe(west.id).places
    assert east.id not in {p.id for p in engine.observe(west.id).citizens}
    assert engine.observe(west.id).community["pantry"] == 17
    assert engine.observe(east.id).community["pantry"] == 4
    engine.run(80)
    assert world.first_meeting is None
    assert not world.opened
    assert all(world.territory(c.x) in (None, world.residents[c.id]) for c in v.citizens.values())
    assert any(
        e.type == "work_completed" and world.residents[e.actor] == WEST for e in engine.events
    )
    assert any(
        e.type == "work_completed" and world.residents[e.actor] == EAST for e in engine.events
    )


def test_opening_does_not_reveal_other_settlement_or_start_a_war():
    engine = default_engine(build(1, 10, 1, 5, 20))
    v = engine.village
    engine.step()
    assert v.first_contact.opened
    assert v.walkable(v.first_contact.passage)
    assert v.first_contact.first_meeting is None
    assert engine.snapshot()["first_contact"]["at_war"] is False
    assert all(
        "hill_farm" not in engine.observe(cid).places
        for cid, side in v.first_contact.residents.items()
        if side == WEST
    )
    assert any(e.type == "pass_opened" for e in engine.events)


def test_contact_trade_memories_and_save_reload():
    engine = default_engine(load_village("first_contact"))
    world = engine.village.first_contact
    engine.run(480)
    contact = next(e for e in engine.events if e.type == "first_contact")
    assert contact.tick > world.open_tick
    assert world.first_meeting == contact.tick
    assert world.residents[contact.actor] != world.residents[contact.target]
    assert any(
        e.type == "trade_accepted" and world.residents[e.actor] != world.residents[e.target]
        for e in engine.events
    )
    assert any(
        contact.id in m.source_event_ids
        for m in engine.memory.records.values()
        if m.agent_id == contact.actor
    )
    assert not engine.village.politics.dispute.war
    copy = default_engine(load_village("first_contact"))
    restore_engine(copy, engine_state(engine))
    assert copy.village.first_contact == world
    assert copy.snapshot()["first_contact"] == engine.snapshot()["first_contact"]


def test_local_encounters_change_trust_and_only_neighbours_hear_warnings():
    engine = default_engine(build(1, 14, 5, 10, 30))
    v = engine.village
    world = v.first_contact
    engine.step()
    west = [cid for cid, site in world.residents.items() if site == WEST]
    east = next(cid for cid, site in world.residents.items() if site == EAST)
    x, y = world.passage
    v.citizens[west[0]].x, v.citizens[west[0]].y = x - 1, y
    v.citizens[west[1]].x, v.citizens[west[1]].y = x - 2, y
    v.citizens[east].x, v.citizens[east].y = x + 1, y
    from civilization.village.first_contact import advance

    advance(engine)
    dispute = v.politics.dispute
    greet = ContactResponse(choice="greet", visitor=east)
    assert engine.validate(v.citizens[west[0]], greet) is None
    engine._apply(v.citizens[west[0]], greet, "")
    assert dispute.tension == 8
    assert engine.relationships.get(east, west[0]).trust == 4
    assert engine.validate(v.citizens[west[0]], greet)
    threat = ContactResponse(choice="threaten", visitor=west[0])
    engine._apply(v.citizens[east], threat, "")
    assert dispute.tension == 20
    assert engine.relationships.get(west[0], east).trust == -18
    warning = ContactResponse(choice="warn", visitor=east)
    assert engine.validate(v.citizens[west[0]], warning) is None
    engine._apply(v.citizens[west[0]], warning, "")
    assert east in world.warnings[west[1]]
    assert east not in world.warnings.get(west[-1], [])


def test_pass_can_stay_open_without_meetings():
    engine = default_engine(build(10, 10, 1, 5, 20))
    for citizen in engine.village.citizens.values():
        citizen.traits.curiosity = 0
    engine.run(280)
    assert engine.village.first_contact.opened
    assert engine.village.first_contact.first_meeting is None
    assert engine.village.politics.dispute is None


def test_hostility_can_escalate_to_war_and_then_peace():
    from civilization.village import conflict, first_contact

    engine = default_engine(build(1, 8, 3, 8, 30))
    engine.step()
    v = engine.village
    world = v.first_contact
    west = next(cid for cid, group in world.residents.items() if group == WEST)
    east = next(cid for cid, group in world.residents.items() if group == EAST)
    x, y = world.passage
    v.citizens[west].x, v.citizens[west].y = x - 1, y
    v.citizens[east].x, v.citizens[east].y = x + 1, y
    first_contact.advance(engine)
    dispute = v.politics.dispute

    def act(action, clan):
        conflict.order(engine, conflict.ClanOrder(action=action, clan=clan))

    act("demand", WEST)
    act("reject", EAST)
    assert "declare" not in conflict.diplomacy_options(engine, west)
    response = ContactResponse(choice="threaten", visitor=west)
    assert engine.validate(v.citizens[east], response) is None
    engine._apply(v.citizens[east], response, "")
    assert "declare" in conflict.diplomacy_options(engine, west)
    act("declare", WEST)
    for cid in (west, east):
        v.citizens[cid].x, v.citizens[cid].y = v.buildings[dispute.location].door
    assert "contest" in conflict.diplomacy_options(engine, west)
    act("contest", WEST)
    assert dispute.controller
    act("peace", EAST)
    act("accept", WEST)
    assert not dispute.war
    assert dispute.agreements[-1]["fulfilled"]


def test_budgeted_model_only_gets_contact_tool_for_known_visitors():
    from civilization.llm.budget import CallBudget
    from civilization.llm.fake import FakeLLMClient, tool_response
    from civilization.village.first_contact import advance
    from civilization.village.llm_policy import VillageLLMPolicy

    engine = default_engine(build(1, 8, 4, 12, 22))
    engine.step()
    v = engine.village
    world = v.first_contact
    west = next(cid for cid, group in world.residents.items() if group == WEST)
    east = next(cid for cid, group in world.residents.items() if group == EAST)
    client = FakeLLMClient(
        [
            tool_response("wait", duration=1),
            tool_response("contact_response", choice="greet", visitor=east),
        ]
    )
    budget = CallBudget(2)
    policy = VillageLLMPolicy(client, budget)
    policy.decide(engine.observe(west))
    assert "contact_response" not in {tool.name for tool in client.requests[0]["tools"]}
    x, y = world.passage
    v.citizens[west].x, v.citizens[west].y = x - 1, y
    v.citizens[east].x, v.citizens[east].y = x + 1, y
    advance(engine)
    decision = policy.decide(engine.observe(west))
    assert "contact_response" in {tool.name for tool in client.requests[1]["tools"]}
    assert isinstance(decision.action, ContactResponse)
    assert engine.validate(v.citizens[west], decision.action) is None
    assert budget.calls == 2
