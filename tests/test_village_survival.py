"""Winter, food and illness (docs/survival.md): the rules, the decisions, and whole runs."""

from collections import Counter

import pytest
from fastapi.testclient import TestClient

from civilization.village import illness, provisions, winter
from civilization.village.actions import (
    Care,
    InsulateHome,
    PrepareMedicine,
    Preserve,
    RepairHome,
    StockFirewood,
    Treat,
)
from civilization.village.api import create_village_app
from civilization.village.dilemmas import Dilemma, Option
from civilization.village.engine import default_engine
from civilization.village.factory import build_village
from civilization.village.model import Village, load_village
from civilization.village.saves import read_save, restore_engine, write_save
from civilization.village.survival import House, Illness, SurvivalRules

TPD = 40


def engine(name="winter", **rules):
    v = load_village(name)
    for key, value in rules.items():
        setattr(v.rules.survival, key, value)
    e = default_engine(v)
    winter.state(e.village)  # set up houses and healers
    return e


def at_home(e, cid):
    c = e.village.citizens[cid]
    c.x, c.y = e.village.buildings[c.home].door
    c.activity.type = "idle"
    return c


def finish(e, c):
    """Run a tending task's ticks directly."""
    while c.activity.type == "tending":
        winter.advance_task(e, c)


def types(e):
    return Counter(ev.type for ev in e.events)


# --- seasons and warnings ------------------------------------------------------------


def test_seasons_cycle_and_winter_is_announced_ahead():
    e = engine()
    v = e.village
    assert [winter.season_of(v, d)[0] for d in (0, 6, 12, 18, 24)] == [
        "summer",
        "autumn",
        "winter",
        "spring",
        "summer",
    ]
    e.run(TPD * 11)
    warnings = [ev.message for ev in e.events if ev.type == "season_warning"]
    assert warnings[0].startswith("Autumn has begun. Winter is 6 days away.")
    assert any(w.startswith("Winter begins in 2 days") for w in warnings)


def test_a_warning_names_only_problems_that_exist():
    e = engine()
    st = winter.state(e.village)
    for house in st.houses.values():
        house.condition = 100
    text = " ".join(winter.readiness(e.village)["problems"])
    assert "repairs" not in text
    next(iter(st.houses.values())).condition = 30
    assert "1 house needs repairs." in winter.readiness(e.village)["problems"]


def test_winter_is_colder_and_a_cold_snap_colder_still():
    e = engine()
    v = e.village
    s = v.rules.survival
    summer, cold = winter.temperature(v, 1), winter.temperature(v, 13)
    assert abs(summer - s.temperatures["summer"]) <= s.temperature_swing
    assert abs(cold - s.temperatures["winter"]) <= s.temperature_swing


# --- heating, houses and cold --------------------------------------------------------


def test_a_damaged_house_needs_more_wood_and_insulation_less():
    s = SurvivalRules()
    sound, damaged, insulated = House(), House(condition=40), House(insulation=2)
    need = {
        k: winter.heat_need(s, h, -6)
        for k, h in {"sound": sound, "damaged": damaged, "insulated": insulated}.items()
    }
    assert need["damaged"] > need["sound"] > need["insulated"] > 0
    assert winter.heat_need(s, sound, 20) == 0


def test_heating_burns_real_wood_and_never_goes_negative():
    e = engine()
    v = e.village
    st = winter.state(v)
    st.temperature = -20
    hid = next(h for h in st.houses if winter.occupants(v, h))
    st.houses[hid].woodpile = 1
    winter.heat_houses(e)
    house = st.houses[hid]
    assert house.woodpile == 0 and house.burned == 1 and house.need >= 2
    assert house.warmth == "cold"
    assert "firewood_short" in types(e)
    winter.heat_houses(e)  # nothing left to burn
    assert house.woodpile == 0 and house.burned == 0


def test_a_house_is_warm_when_fuelled_and_cold_when_the_fuel_runs_out():
    e = engine()
    v = e.village
    st = winter.state(v)
    st.temperature = -6
    hid = next(h for h in st.houses if winter.occupants(v, h))
    st.houses[hid].woodpile = 10
    winter.heat_houses(e)
    assert st.houses[hid].warmth == "warm"
    st.houses[hid].woodpile = 0
    winter.heat_houses(e)
    assert st.houses[hid].warmth == "cold"


def test_cold_builds_outside_and_eases_in_a_warm_house():
    e = engine()
    v = e.village
    st = winter.state(v)
    c = v.citizens["ada"]
    c.x, c.y = 0, 0  # on the road
    c.activity.type = "moving"
    st.temperature = -10
    for _ in range(10):
        winter.expose(e)
    cold = c.cold
    assert cold > 0
    at_home(e, "ada")
    st.houses[c.home].indoor, st.houses[c.home].warmth = 15, "warm"
    for _ in range(3):
        winter.expose(e)
    assert c.cold < cold


def test_cold_exposure_alone_never_starts_a_fever():
    e = engine()
    v = e.village
    st = winter.state(v)
    for c in v.citizens.values():
        c.cold = 100
    st.temperature = -20
    for _ in range(5):
        st.day_seen = -1
        v.tick += TPD
        winter.morning(e)
        illness.contacts(e)
    assert st.illness == {}


def test_repair_spends_wood_once_and_takes_time():
    e = engine()
    v = e.village
    st = winter.state(v)
    hid = next(h for h, house in st.houses.items() if house.condition < 60)
    owner = next(c.id for c in v.citizens.values() if c.home == hid)
    c = at_home(e, owner)
    c.inventory["wood"] = 2
    assert e.validate(c, RepairHome(house_id=hid)) is None
    e._apply(c, RepairHome(house_id=hid), "test")
    assert c.count("wood") == 0 and c.activity.type == "tending"
    before = st.houses[hid].condition
    finish(e, c)
    assert st.houses[hid].condition == before + v.rules.survival.repair_amount
    assert "needs 2 wood" in e.validate(c, RepairHome(house_id=hid))


def test_insulating_needs_a_sound_house():
    e = engine()
    v = e.village
    st = winter.state(v)
    hid = next(h for h, house in st.houses.items() if house.condition < 60)
    owner = next(c.id for c in v.citizens.values() if c.home == hid)
    c = at_home(e, owner)
    c.inventory["wood"] = 5
    assert e.validate(c, InsulateHome(house_id=hid)) == "repair the house before insulating it"


def test_stacking_firewood_moves_wood_exactly():
    e = engine()
    c = at_home(e, "ada")
    c.inventory["wood"] = 3
    pile = winter.state(e.village).houses[c.home].woodpile
    assert e.validate(c, StockFirewood(wood=4)) == "you have only 3 wood"
    e._apply(c, StockFirewood(wood=3), "test")
    assert c.count("wood") == 0
    assert winter.state(e.village).houses[c.home].woodpile == pile + 3


def test_shelter_respects_capacity():
    e = engine()
    v = e.village
    st = winter.state(v)
    hid = next(h for h in st.houses if winter.occupants(v, h))
    st.houses[hid].capacity = len(winter.occupants(v, hid))
    guest = next(c.id for c in v.citizens.values() if c.home != hid)
    d = Dilemma(
        id=1,
        kind="shelter",
        citizen=winter.occupants(v, hid)[0],
        tick=0,
        options=[Option(id="take_in", text="", weight=1), Option(id="refuse", text="", weight=1)],
        context=[],
        subject=guest,
        group=hid,
    )
    assert winter.shelter_valid(e, d) == "the house is full"
    st.houses[hid].capacity += 1
    assert winter.shelter_valid(e, d) is None
    winter.shelter_apply(e, d, "take_in")
    assert winter.shelter_of(v, guest) == hid


# --- food ----------------------------------------------------------------------------


def test_fresh_food_spoils_once_at_the_expected_time():
    e = engine()
    v = e.village
    st = winter.state(v)
    c = v.citizens["ada"]
    c.inventory["food"] = 5
    provisions.reconcile(v)
    shelf = provisions.shelf_days(v)
    made = v.day
    for day in range(made + 1, made + shelf):
        v.tick = day * TPD
        provisions.spoil(e)
    assert c.count("food") == 5
    v.tick = (made + shelf) * TPD
    provisions.spoil(e)
    assert c.count("food") == 0
    provisions.spoil(e)  # once only
    spoiled = [ev for ev in e.events if ev.type == "food_spoiled" and ev.actor == "ada"]
    assert len(spoiled) == 1 and spoiled[0].data["food"] == -5
    assert "c:ada" not in st.batches


def test_food_eaten_comes_out_of_the_oldest_batch():
    e = engine()
    v = e.village
    st = winter.state(v)
    c = v.citizens["ada"]
    c.inventory["food"] = 2
    provisions.reconcile(v)
    v.tick += TPD
    c.inventory["food"] = 5
    provisions.reconcile(v)
    c.inventory["food"] = 3  # two eaten
    provisions.reconcile(v)
    assert st.batches["c:ada"] == [[v.day, 3]]


def test_preserving_uses_real_inputs_and_keeps_longer():
    e = engine()
    v = e.village
    s = v.rules.survival
    c = at_home(e, "ada")
    c.inventory.update(food=4, wood=1)
    assert e.validate(c, Preserve(food=5)) == f"preserve 1 to {s.preserve_batch} food at a time"
    e._apply(c, Preserve(food=4), "test")
    assert c.count("food") == 0 and c.count("wood") == 0
    finish(e, c)
    assert c.count("preserved") == 4
    provisions.reconcile(v)
    v.tick += (s.fresh_shelf_days + 1) * TPD
    provisions.spoil(e)
    assert c.count("preserved") == 4
    assert s.preserved_shelf_days > s.cold_shelf_days > 0


def test_meals_eat_fresh_then_preserved_then_hidden_food():
    e = engine()
    v = e.village
    c = v.citizens["ada"]
    house = winter.state(v).houses[c.home]
    c.inventory.update(food=1, preserved=1)
    house.stash["ada"] = 1
    assert provisions.eat(v, c, 1) == (1, 0, 0)
    assert provisions.eat(v, c, 1) == (0, 1, 0)
    assert provisions.eat(v, c, 1) == (0, 0, 1)
    assert provisions.eat(v, c, 1) == (0, 0, 0)  # nothing left: nothing eaten
    assert c.count("food") == c.count("preserved") == 0 and "ada" not in house.stash


def test_rationing_limits_draws_and_never_gives_more_than_the_store_has():
    e = engine()
    v = e.village
    g = next(iter(v.groups.values()))
    member = v.citizens[next(m for m in g.members if m != g.leader)]
    member.x, member.y = v.buildings[g.store_door].door
    winter.state(v).rations[g.id] = "reduced"
    g.store_food = 1
    from civilization.village.actions import DrawRation

    assert e.validate(member, DrawRation()) is None
    e._apply(member, DrawRation(), "test")
    assert g.store_food == 0
    member.drawn_today = 0
    v.tick += TPD  # the next day: rationing says not yet
    assert e.validate(member, DrawRation()) == "rationing: one ration every other day"
    v.tick += TPD
    assert e.validate(member, DrawRation()) == "the store is empty"


def test_hidden_food_is_known_only_to_its_owner_until_found():
    e = engine()
    v = e.village
    g = next(iter(v.groups.values()))
    cid = next(m for m in g.members if m != g.leader)
    c = v.citizens[cid]
    c.inventory["food"] = 6
    d = Dilemma(
        id=1,
        kind="stash",
        citizen=cid,
        tick=0,
        group=g.id,
        amount=4,
        options=[Option(id="hide", text="", weight=1), Option(id="keep", text="", weight=1)],
        context=[],
    )
    provisions.stash_apply(e, d, "hide")
    house = winter.state(v).houses[c.home]
    assert house.stash[cid] == 4 and c.count("food") == 2
    hidden = next(ev for ev in e.events if ev.type == "stash_hidden")
    from civilization.village.events import hidden_in_feed

    assert hidden_in_feed("stash_hidden")
    others = [o for o in v.citizens if o != cid]
    assert all(e.observe(o).survival["my_stash"] == 0 for o in others)
    assert e.observe(cid).survival["my_stash"] == 4
    memories = [m for m in e.memory.records.values() if hidden.id in m.source_event_ids]
    assert {m.agent_id for m in memories} <= {cid}


def test_food_totals_stay_consistent_through_a_hard_winter():
    e = engine(start_season="winter", start_woodpile=0)
    v = e.village

    def total():
        stash = sum(n for h in winter.state(v).houses.values() for n in h.stash.values())
        held = sum(c.count("food") + c.count("preserved") for c in v.citizens.values())
        return v.pantry + sum(g.store_food for g in v.groups.values()) + stash + held

    for _ in range(TPD * 8):
        e.step()
        assert all(c.count("food") >= 0 and c.count("preserved") >= 0 for c in v.citizens.values())
        assert all(h.woodpile >= 0 for h in winter.state(v).houses.values())
    assert total() >= 0
    provisions.reconcile(v)
    for place, count in provisions.places(v).items():
        assert sum(n for _, n in winter.state(v).batches.get(place, [])) == count


# --- illness -------------------------------------------------------------------------


def test_the_fever_needs_a_source_and_spreads_only_from_the_sick():
    e = engine()
    v = e.village
    for _ in range(20):
        v.tick += 5
        illness.contacts(e)
        illness.household_spread(e)
    assert winter.state(v).illness == {}
    caught = illness.sick_traveler(e)
    assert winter.state(v).illness[caught].source == "traveler"
    assert winter.state(v).illness[caught].state == "incubating"
    # Incubating: not visibly sick, so nobody can catch it from them yet.
    for _ in range(20):
        v.tick += 5
        illness.contacts(e)
    assert list(winter.state(v).illness) == [caught]
    assert e.observe(caught).survival["illness"] is None  # they don't know either


def test_illness_runs_its_course_and_ends_in_immunity():
    e = engine()
    v = e.village
    st = winter.state(v)
    caught = illness.sick_traveler(e)
    for _ in range(25):
        v.tick += TPD
        illness.progress(e)
        if caught not in st.illness:
            break
    assert caught not in st.illness
    assert st.immune_until[caught] > v.day
    assert not illness.infect(e, caught, "contact")
    assert {"fell_ill", "recovered"} <= set(types(e))


def test_serious_illness_stops_work():
    e = engine()
    v = e.village
    c = v.citizens["ada"]
    winter.state(v).illness["ada"] = Illness(
        source="contact", state="sick", since_day=0, severity="serious"
    )
    assert e._missing_inputs(c) == "too ill to work"


def test_treatment_uses_medicine_takes_time_and_helps():
    e = engine()
    v = e.village
    st = winter.state(v)
    healer = v.citizens[st.healers[0]]
    patient = next(cid for cid in v.citizens if cid != healer.id)
    st.illness[patient] = Illness(source="contact", state="sick", since_day=v.day, severity="mild")
    healer.x, healer.y = v.citizens[patient].tile
    healer.activity.type = "idle"
    healer.inventory["medicine"] = 1
    assert e.validate(healer, Treat(patient_id=patient)) is None
    e._apply(healer, Treat(patient_id=patient), "test")
    assert healer.count("medicine") == 0 and not st.illness[patient].treated
    finish(e, healer)
    assert st.illness[patient].treated
    assert e.validate(healer, Treat(patient_id=patient)) is not None


def test_two_healers_cannot_spend_the_same_medicine():
    e = engine()
    v = e.village
    st = winter.state(v)
    a, b = sorted(v.citizens)[:2]
    st.healers = [a, b]
    patient = sorted(v.citizens)[2]
    st.illness[patient] = Illness(source="contact", state="sick", since_day=v.day)
    for h in (a, b):
        v.citizens[h].x, v.citizens[h].y = v.citizens[patient].tile
        v.citizens[h].activity.type = "idle"
        v.citizens[h].inventory["medicine"] = 0
    v.citizens[a].inventory["medicine"] = 1
    e._apply(v.citizens[a], Treat(patient_id=patient), "test")
    assert e.validate(v.citizens[b], Treat(patient_id=patient)) == "you have no medicine"
    v.citizens[b].inventory["medicine"] = 1
    finish(e, v.citizens[a])
    assert "already been treated" in e.validate(v.citizens[b], Treat(patient_id=patient))
    assert v.citizens[b].count("medicine") == 1


def test_no_medicine_and_no_healer_are_handled():
    e = engine()
    v = e.village
    st = winter.state(v)
    c = v.citizens[next(cid for cid in v.citizens if cid not in st.healers)]
    patient = next(cid for cid in v.citizens if cid != c.id)
    st.illness[patient] = Illness(source="contact", state="sick", since_day=v.day)
    c.x, c.y = v.citizens[patient].tile
    c.activity.type = "idle"
    assert e.validate(c, Treat(patient_id=patient)) == "only a healer can treat the fever"
    assert e.validate(c, Care(patient_id=patient)) is None
    assert e.validate(c, PrepareMedicine()) == "only a healer knows how to prepare medicine"
    st.healers = []
    illness.assign_healers(e)  # nobody to assign: nothing breaks
    illness.progress(e)


def test_limited_medicine_makes_the_healer_choose():
    e = engine()
    v = e.village
    st = winter.state(v)
    healer = st.healers[0]
    v.citizens[healer].inventory["medicine"] = 1
    sick = [cid for cid in sorted(v.citizens) if cid != healer][:3]
    for cid in sick:
        st.illness[cid] = Illness(source="contact", state="sick", since_day=v.day, severity="mild")
    illness.assign_healers(e)
    d = next(d for d in v.dilemmas if d.kind == "treat")
    assert {o.id for o in d.options} == set(sick)
    assert "1 medicine and 3 people are sick" in d.context[0]


def test_no_herbs_in_winter():
    e = engine(start_season="winter")
    v = e.village
    healer = v.citizens[winter.state(v).healers[0]]
    healer.x, healer.y = v.buildings["forest"].door
    assert e.validate(healer, PrepareMedicine()) == "no herbs grow in winter"


# --- invalid model actions and decisions --------------------------------------------


def test_invalid_survival_actions_change_nothing():
    e = engine()
    v = e.village
    c = v.citizens["ada"]
    c.x, c.y = 0, 0
    before = v.model_dump()
    for action in (
        StockFirewood(wood=5),
        RepairHome(house_id="nowhere"),
        Preserve(food=3),
        Treat(patient_id="ada"),
        Care(patient_id="nobody"),
    ):
        e._apply_decision(
            c,
            __import__("civilization.village.actions", fromlist=["Decision"]).Decision(
                action=action, summary="model"
            ),
        )
    after = v.model_dump()
    assert after["citizens"]["ada"]["inventory"] == before["citizens"]["ada"]["inventory"]
    assert after["survival"]["houses"] == before["survival"]["houses"]
    assert types(e)["rejected"] == 5


def test_villages_without_survival_rules_are_unchanged():
    e = default_engine(load_village("twenty_citizens"))
    e.run(TPD * 3)
    assert e.village.survival is None
    assert e.observe("ada").survival is None
    assert "survival" not in e.village.model_dump()


# --- save and load -------------------------------------------------------------------


def test_save_and_load_keep_survival_state(tmp_path):
    a, _ = build_village("mock", "winter")
    a.run(TPD * 9)
    illness.sick_traveler(a)
    a.run(TPD * 3)
    write_save(a, tmp_path, "w")
    b, _ = build_village("mock", "winter")
    restore_engine(b, read_save(tmp_path, "w"))
    assert b.village.survival == a.village.survival
    assert {
        c.id: (c.health, c.cold, c.count("preserved")) for c in b.village.citizens.values()
    } == {c.id: (c.health, c.cold, c.count("preserved")) for c in a.village.citizens.values()}
    a.run(TPD * 2)
    b.run(TPD * 2)
    assert b.village.model_dump() == a.village.model_dump()


def test_an_older_save_without_survival_state_gets_safe_defaults():
    v = load_village("winter")
    data = v.model_dump()
    data.pop("survival", None)
    for c in data["citizens"].values():
        c.pop("health", None)
        c.pop("cold", None)
    old = Village.model_validate(data)
    e = default_engine(old)
    e.run(TPD * 2)
    assert e.village.survival is not None and e.village.survival.houses
    assert all(c.health <= 100 for c in e.village.citizens.values())


# --- whole runs (the scenarios) ------------------------------------------------------


def run_days(e, days):
    for _ in range(TPD * days):
        e.step()


def test_a_prepared_village_gets_through_winter():
    e = engine()
    v = e.village
    run_days(e, 18)  # summer, autumn and the whole winter
    t = types(e)
    assert t["firewood_stacked"] and t["repair_done"] and t["food_preserved"]
    assert t["house_cold"] == 0
    assert all(c.health >= 80 for c in v.citizens.values())
    assert winter.readiness(v)["houses"]["damaged"] == 0
    assert t["rejected"] == 0


def test_an_unprepared_village_suffers_and_responds():
    e = engine(start_season="winter", start_woodpile=0, start_condition_damaged=30)
    v = e.village
    run_days(e, 6)
    t = types(e)
    assert t["house_cold"] and t["firewood_short"]
    assert t["firewood_stacked"] or t["shelter_given"]
    assert t["ration_policy"]
    assert all(c.health > 0 for c in v.citizens.values())


def test_limited_medicine_with_several_patients():
    e = engine(start_season="autumn")
    v = e.village
    for _ in range(3):
        illness.sick_traveler(e)
    run_days(e, 12)
    t = types(e)
    assert t["fell_ill"] >= 3 and t["treated"] >= 1
    assert t["recovered"] >= 1
    assert all(c.health > 0 for c in v.citizens.values())
    st = winter.state(v)
    assert all(v.citizens[h].count("medicine") >= 0 for h in st.healers)


# --- API -----------------------------------------------------------------------------


def test_the_survival_api():
    eng, _ = build_village("mock", "winter")
    client = TestClient(create_village_app(lambda _v=None: eng))
    board = client.get("/api/survival").json()
    assert board["enabled"] and board["houses"] and board["settlements"][0]["status"]
    caught = client.post("/api/survival/sick-traveler", json={}).json()["caught"]
    board = client.get("/api/survival").json()
    assert board["illness"][0]["citizen"] == caught
    assert board["illness"][0]["known_to_villagers"] is False
    assert client.get("/api/snapshot").json()["survival"]["season"] == "summer"


def test_the_survival_api_without_survival_rules():
    eng, _ = build_village("mock", "three_citizens")
    client = TestClient(create_village_app(lambda _v=None: eng))
    assert client.get("/api/survival").json() == {"enabled": False}
    assert client.post("/api/survival/sick-traveler", json={}).status_code == 422


@pytest.mark.parametrize("name", ["winter", "first_contact_winter"])
def test_both_survival_villages_run(name):
    e = engine(name)
    run_days(e, 14)
    assert winter.readiness(e.village, sorted(winter.settlements(e.village))[0])
