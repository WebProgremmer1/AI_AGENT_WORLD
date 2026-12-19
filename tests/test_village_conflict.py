import pytest
from fastapi.testclient import TestClient

from civilization.village import conflict
from civilization.village.actions import ClanStatement
from civilization.village.api import create_village_app
from civilization.village.engine import default_engine
from civilization.village.saves import engine_state, restore_engine


def order(engine, action, clan="Riverside", **args):
    conflict.order(engine, conflict.ClanOrder(action=action, clan=clan, **args))


def test_storm_reports_require_proximity_and_change_beliefs():
    engine = default_engine()
    order(engine, "start")
    village = engine.village
    leader = village.politics.leaders["Riverside"]
    witness = next(
        cid
        for cid, clan in village.politics.membership.items()
        if clan == "Riverside" and cid != leader
    )
    x, y = next(b for b in village.buildings.values() if b.kind == "market").door
    village.citizens[witness].x, village.citizens[witness].y = x, y
    village.citizens[leader].x, village.citizens[leader].y = x + 4, y
    village.pantry = 6

    conflict.storm_damage(engine)
    assert village.pantry == 2
    assert not engine.observe(leader).clan_knowledge["firsthand"]
    assert engine.observe(witness).clan_knowledge["firsthand"][0]["cause"] == "storm"
    false_account = ClanStatement(incident=0, statement="accuse")
    assert engine.validate(village.citizens[witness], false_account)
    assert engine.validate(village.citizens[leader], false_account) is None
    conflict.apply_statement(engine, leader, 0, "accuse")
    accusation = village.politics.claims[0]
    assert conflict.belief(engine, witness, accusation) == "disbelieves"
    order(engine, "investigate", claim=0)
    assert village.politics.findings[-1]["result"] == "inconclusive"

    conflict.apply_statement(engine, witness, 0, "testify")
    order(engine, "investigate", claim=0)
    assert village.politics.findings[-1]["result"] == "contradicted"

    copied = default_engine()
    restore_engine(copied, engine_state(engine))
    assert copied.village.politics == village.politics


def test_rejected_demand_confrontation_and_bilateral_peace():
    engine = default_engine()
    village = engine.village
    order(engine, "start")
    dispute = village.politics.dispute
    order(engine, "demand")
    with pytest.raises(ValueError, match="rejected demand"):
        order(engine, "declare")
    order(engine, "reject", "Hill")
    assert dispute.war is None
    order(engine, "declare")
    assert dispute.war.goal == f"Secure access to {village.buildings[dispute.location].name}"
    day = village.rules.ticks_per_day
    for c in village.citizens.values():
        c.x, c.y = village.buildings[dispute.location].door
        c.inventory["food"] = 4
    order(engine, "contest")
    assert dispute.controller == "Riverside"
    injured = village.citizens[village.politics.leaders["Hill"]]
    assert dispute.injury_until[injured.id] == village.tick + day
    assert injured.count("food") == 3
    assert engine._missing_inputs(injured) == "recovering from an injury"
    order(engine, "ceasefire")
    order(engine, "accept", "Hill")
    with pytest.raises(ValueError, match="ceasefire"):
        order(engine, "contest")
    order(engine, "peace")
    with pytest.raises(ValueError, match="other side"):
        order(engine, "accept")
    order(engine, "accept", "Hill")
    assert dispute.war is None
    assert dispute.wars[-1].ended == village.tick
    assert dispute.agreements[-1]["fulfilled"]
    assert dispute.controller is None


def test_neutral_clan_can_honor_a_defensive_supply_pact():
    engine = default_engine()
    order(engine, "start")
    order(engine, "pact", "Hill")
    order(engine, "pact", "Meadow")
    order(engine, "demand")
    order(engine, "reject", "Hill")
    order(engine, "declare")
    village = engine.village
    envoy = village.citizens[village.politics.leaders["Meadow"]]
    defender = village.citizens[village.politics.leaders["Hill"]]
    envoy.inventory["food"] = village.rules.daily_food + 1
    before = defender.count("food")
    order(engine, "honor", "Meadow")
    assert defender.count("food") == before + 1
    assert village.politics.dispute.pact_response == "honored"
    with pytest.raises(ValueError, match="no unanswered"):
        order(engine, "honor", "Meadow")


def test_clan_endpoint_updates_live_observer_and_citizen_views():
    with TestClient(create_village_app()) as client:
        assert client.get("/api/snapshot").json()["clan_politics"] == {}
        response = client.post("/api/clans", json={"action": "start"})
        assert response.status_code == 200
        politics = response.json()
        assert politics["dispute"]["tension"] == 20
        leader = politics["leaders"]["Riverside"]
        citizen = client.get(f"/api/citizens/{leader}").json()
        assert citizen["clan_knowledge"]["clan"] == "Riverside"
        assert client.post("/api/clans", json={"action": "start"}).status_code == 422


def test_live_storm_drives_claim_fallback_without_a_model():
    from civilization.village.world_events import EventRequest

    engine = default_engine()
    village = engine.village
    order(engine, "start")
    storm = engine.schedule_event(EventRequest(type="storm"))
    engine.run(storm.start_tick + village.rules.ticks_per_day * 2)
    assert len(village.politics.incidents) == 1
    assert village.politics.incidents[0].tick == storm.start_tick
    assert village.politics.claims
    assert any(e.type == "clan_announcement" for e in engine.events)


def test_diplomatic_tools_are_for_the_relevant_leader_only():
    from civilization.village.actions import ClanDiplomacy

    engine = default_engine()
    order(engine, "start")
    politics = engine.village.politics
    leader = politics.leaders["Riverside"]
    rival = politics.leaders["Hill"]
    action = ClanDiplomacy(choice="declare")
    order(engine, "demand")
    assert engine.validate(engine.village.citizens[leader], action)
    order(engine, "reject", "Hill")
    assert "declare" in engine.observe(leader).clan_diplomacy
    assert engine.validate(engine.village.citizens[rival], action)
    assert engine.validate(engine.village.citizens[leader], action) is None


def test_exhaustion_settles_war_and_preserves_its_history():
    engine = default_engine()
    order(engine, "start")
    order(engine, "demand")
    order(engine, "reject", "Hill")
    order(engine, "declare")
    dispute = engine.village.politics.dispute
    for _ in range(12):
        conflict.daily(engine)
    assert dispute.war is None
    assert dispute.wars[0].declared_by == "Riverside"
    assert dispute.wars[0].reason == "rejected access demand"
    assert dispute.agreements[-1]["term"] == "shared access"
    assert dispute.tension > 0
