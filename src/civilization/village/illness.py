"""One illness, a winter fever: how it is caught, runs its course and is treated
(docs/survival.md).

It is caught only from someone who is sick: by sharing a house overnight, or by standing
within a tile of them. It reaches a village with a sick traveler (the experiment panel) or,
in the cold seasons, sometimes with an arriving merchant. Cold, hunger and poor health make
it easier to catch, more often serious, and slower to shake off; they never start it.
"""

from fractions import Fraction
from typing import TYPE_CHECKING

from civilization.village import winter
from civilization.village.dilemmas import Dilemma, Option
from civilization.village.model import Citizen, Village
from civilization.village.survival import Illness, chance

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

FLOOR = 0.02
TRADERS = {"wealthy_trader", "risky_trader"}


def illness_of(v: Village, cid: str) -> Illness | None:
    if v.survival is None:
        return None
    return v.survival.illness.get(cid)


def is_sick(v: Village, cid: str) -> bool:
    ill = illness_of(v, cid)
    return ill is not None and ill.state == "sick"


def visibly_sick(v: Village, cid: str) -> bool:
    """Sick villagers show it; incubating ones do not."""
    return is_sick(v, cid)


def work_block(v: Village, c: Citizen) -> str | None:
    ill = illness_of(v, c.id)
    if ill is None or ill.state != "sick":
        return None
    if ill.severity == "serious":
        return "too ill to work"
    if ill.isolating:
        return "staying home while sick"
    return None


def energy_extra(v: Village, c: Citizen) -> int:
    ill = illness_of(v, c.id)
    if ill is None:
        return 0
    s = winter.config(v)
    if ill.state == "sick":
        return s.mild_energy_cost
    return s.mild_energy_cost // 2 if ill.state == "recovering" else 0


def vulnerability(v: Village, c: Citizen) -> float:
    s = winter.config(v)
    factor = 1.0
    if c.cold >= s.very_cold_at:
        factor *= s.cold_vulnerability
    if c.needs.hunger >= v.rules.hungry_at:
        factor *= s.hunger_vulnerability
    if c.health < 60:
        factor *= 1.2
    return factor


def can_catch(v: Village, cid: str) -> bool:
    st = winter.state(v)
    return cid not in st.illness and st.immune_until.get(cid, -1) <= v.day


def infect(engine: "VillageEngine", cid: str, source: str, carrier: str | None = None) -> bool:
    """Start an incubating fever. The event is for the observer only: nobody remembers it."""
    v = engine.village
    if not can_catch(v, cid):
        return False
    winter.state(v).illness[cid] = Illness(
        state="incubating", since_day=v.day, source=source, caught_from=carrier
    )
    how = {
        "contact": f"from {v.citizens[carrier].name} nearby" if carrier else "nearby",
        "house": f"from {v.citizens[carrier].name} at home" if carrier else "at home",
        "traveler": "from a sick traveler",
        "merchant": "from a visiting merchant",
    }[source]
    engine._log(
        "infected",
        None,
        f"{v.citizens[cid].name} caught the fever {how} (no one knows yet).",
        citizen=cid,
        source=source,
        carrier=carrier or "",
    )
    return True


def sick_traveler(engine: "VillageEngine", settlement: str | None = None) -> str:
    """The experiment panel's sick traveler: they spend time with whoever is near the market
    (or the first villager), who catches the fever. Returns that villager's id."""
    v = engine.village
    people = [
        cid
        for cid in sorted(v.citizens)
        if (settlement is None or winter.settlement_of(v, cid) == settlement) and can_catch(v, cid)
    ]
    if not people:
        raise ValueError("everyone is already ill or recently recovered")
    market = next((b for b in v.buildings.values() if b.kind == "market" and not b.planned), None)
    if market:
        mx, my = market.door
        people.sort(
            key=lambda cid: (abs(v.citizens[cid].x - mx) + abs(v.citizens[cid].y - my), cid)
        )
    engine._log("sick_traveler", None, "A traveler with a fever passed through the village.")
    infect(engine, people[0], "traveler")
    return people[0]


# --- contact -------------------------------------------------------------------------


def contacts(engine: "VillageEngine") -> None:
    """Every few ticks: anyone within a tile of a sick villager may catch it. Villagers are
    bucketed by tile, so only real neighbours are compared."""
    v = engine.village
    s = winter.config(v)
    st = winter.state(v)
    sick = [cid for cid in sorted(st.illness) if is_sick(v, cid)]
    if not sick:
        return
    by_tile: dict[tuple[int, int], list[str]] = {}
    for cid in sorted(v.citizens):
        by_tile.setdefault(v.citizens[cid].tile, []).append(cid)
    for carrier in sick:
        cx, cy = v.citizens[carrier].tile
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for other in by_tile.get((cx + dx, cy + dy), []):
                    if other == carrier or not can_catch(v, other):
                        continue
                    p = s.contact_transmission * vulnerability(v, v.citizens[other])
                    if chance("contact", carrier, other, v.tick) < p:
                        infect(engine, other, "contact", carrier)


def household_spread(engine: "VillageEngine") -> None:
    """Each morning: a night under one roof with someone sick."""
    v = engine.village
    s = winter.config(v)
    st = winter.state(v)
    for hid in sorted(st.houses):
        people = winter.occupants(v, hid)
        for carrier in [p for p in people if is_sick(v, p)]:
            ill = st.illness[carrier]
            for other in people:
                if other == carrier or not can_catch(v, other):
                    continue
                p = s.house_transmission * vulnerability(v, v.citizens[other])
                if ill.isolating:
                    p *= s.isolation_contact
                if chance("house", carrier, other, v.day) < p:
                    infect(engine, other, "house", carrier)


def merchants(engine: "VillageEngine") -> None:
    """A merchant arriving in autumn or winter sometimes carries the fever to whoever is at
    the market."""
    v = engine.village
    s = winter.config(v)
    if winter.season_of(v)[0] not in ("autumn", "winter"):
        return
    for e in v.environment:
        if e.type in TRADERS and e.status == "active" and e.start_tick == v.tick:
            if chance("merchant", e.id) < s.merchant_illness_chance:
                market = next(
                    (b for b in v.buildings.values() if b.kind == "market" and not b.planned), None
                )
                near = sorted(
                    (cid for cid in v.citizens if can_catch(v, cid)),
                    key=lambda cid: (
                        abs(v.citizens[cid].x - market.door[0])
                        + abs(v.citizens[cid].y - market.door[1])
                        if market
                        else 0,
                        cid,
                    ),
                )
                if near:
                    infect(engine, near[0], "merchant")


# --- the course of the illness ------------------------------------------------------------


def progress(engine: "VillageEngine") -> None:
    """Each morning: incubation ends, the sick lose health and may begin to recover,
    and the recovering get well."""
    v = engine.village
    s = winter.config(v)
    st = winter.state(v)
    for cid in sorted(st.illness):
        ill = st.illness[cid]
        c = v.citizens[cid]
        days = v.day - ill.since_day
        if ill.state == "incubating" and days >= s.incubation_days:
            serious = chance("severity", cid, v.day) < s.serious_chance * vulnerability(v, c)
            ill.state, ill.since_day = "sick", v.day
            ill.severity = "serious" if serious else "mild"
            ill.isolating = serious
            if serious:
                text = f"{c.name} is seriously ill with fever and has stopped working."
            else:
                text = f"{c.name} is feeling unwell (a mild fever)."
            engine._log("fell_ill", cid, text, success=False, severity=ill.severity)
            housemates = [
                p
                for p in winter.occupants(v, winter.shelter_of(v, cid))
                if p != cid and is_sick(v, p)
            ]
            if housemates:
                hid = winter.shelter_of(v, cid)
                engine._log(
                    "house_outbreak",
                    None,
                    f"{len(housemates) + 1} villagers in {v.buildings[hid].name} are now sick.",
                    success=False,
                    house=hid,
                )
            if not serious:
                pose_isolation(engine, cid)
        elif ill.state == "sick":
            loss = s.serious_health_loss if ill.severity == "serious" else s.mild_health_loss
            if ill.treated:
                loss = int(loss * Fraction(s.treated_loss_factor))
            c.health = max(0, c.health - loss)
            if days < s.min_sick_days:
                continue
            p = s.base_recovery
            if ill.treated:
                p += s.treated_recovery
            if ill.cared_day >= v.day - 1:
                p += s.care_recovery
            if c.needs.hunger >= v.rules.hungry_at:
                p -= s.hungry_recovery_penalty
            if c.cold >= s.very_cold_at:
                p -= s.cold_recovery_penalty
            p = min(0.95, max(0.05, p))
            if chance("recover", cid, v.day) < p:
                ill.state, ill.since_day, ill.isolating = "recovering", v.day, False
                engine._log("recovering", cid, f"{c.name} is recovering from the fever.")
        elif ill.state == "recovering" and days >= s.recovering_days:
            del st.illness[cid]
            st.immune_until[cid] = v.day + s.immune_days
            engine._log("recovered", cid, f"{c.name} has recovered from the fever.")
    for healer, patient in list(st.caring.items()):
        if not is_sick(v, patient) or st.illness[patient].treated:
            del st.caring[healer]


def pose_isolation(engine: "VillageEngine", cid: str) -> None:
    """A mildly sick villager chooses between resting at home and carrying on working."""
    v = engine.village
    c = v.citizens[cid]
    t = c.traits
    ill = winter.state(v).illness[cid]
    if ill.asked_isolation or any(d.citizen == cid for d in v.dilemmas):
        return
    ill.asked_isolation = True
    short = c.count("food") + c.count("preserved") < 2
    home = v.buildings[winter.shelter_of(v, cid)].name
    housemates = [p for p in winter.occupants(v, winter.shelter_of(v, cid)) if p != cid]
    engine.pose(
        "isolate",
        cid,
        [
            Option(
                id="stay_home",
                text=f"Stay home at {home} until the fever passes",
                weight=max(FLOOR, 0.4 + t.fairness * 0.6 + (1 - t.ambition) * 0.3),
            ),
            Option(
                id="keep_working",
                text="Keep working; it is only a mild fever",
                weight=max(FLOOR, t.ambition * 0.6 + t.greed * 0.3 + (0.5 if short else 0)),
            ),
        ],
        [
            "You have a mild fever.",
            f"Staying home means no work, and {len(housemates)} other"
            f"{'s' if len(housemates) != 1 else ''} live there with you."
            if housemates
            else "Staying home means no work.",
            f"You hold {c.count('food')} fresh and {c.count('preserved')} preserved food.",
        ],
    )


def isolate_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    return None if is_sick(engine.village, d.citizen) else "the fever has passed"


def isolate_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    c = v.citizens[d.citizen]
    ill = winter.state(v).illness[c.id]
    ill.isolating = option == "stay_home"
    text = (
        f"{c.name} decided to stay home until the fever passes."
        if ill.isolating
        else f"{c.name} decided to keep working despite the fever."
    )
    engine._log("isolation_choice", c.id, text, choice=option)


# --- healers, medicine and care -----------------------------------------------------------


def is_healer(v: Village, cid: str) -> bool:
    return v.survival is not None and cid in v.survival.healers


def patients(v: Village, cid: str) -> list[str]:
    """Visibly sick villagers this villager knows of: their own settlement."""
    here = winter.settlement_of(v, cid)
    return [
        p
        for p in sorted(winter.state(v).illness)
        if p != cid and is_sick(v, p) and winter.settlement_of(v, p) == here
    ]


def untreated(v: Village, cid: str) -> list[str]:
    st = winter.state(v)
    return [p for p in patients(v, cid) if not st.illness[p].treated]


def assign_healers(engine: "VillageEngine") -> None:
    """Each morning a healer with medicine picks whom to treat next. When there is enough for
    everyone the sickest goes first; when there is not, the choice is theirs (a dilemma)."""
    v = engine.village
    st = winter.state(v)
    for healer in st.healers:
        if healer in st.caring or is_sick(v, healer):
            continue
        waiting = untreated(v, healer)
        medicine = v.citizens[healer].count("medicine")
        if not waiting or not medicine:
            continue
        if len(waiting) <= medicine or len(waiting) == 1:
            st.caring[healer] = max(
                waiting, key=lambda p: (severity_rank(v, p), -st.illness[p].since_day, p)
            )
            continue
        if st.treat_asked.get(healer) == v.day or any(d.citizen == healer for d in v.dilemmas):
            continue
        st.treat_asked[healer] = v.day
        pose_treatment(engine, healer, waiting)


def severity_rank(v: Village, cid: str) -> int:
    ill = winter.state(v).illness[cid]
    return 2 if ill.severity == "serious" else 1


def pose_treatment(engine: "VillageEngine", healer: str, waiting: list[str]) -> None:
    v = engine.village
    st = winter.state(v)
    h = v.citizens[healer]
    ranked = sorted(waiting, key=lambda p: (-severity_rank(v, p), st.illness[p].since_day, p))[:4]
    options = []
    for p in ranked:
        ill = st.illness[p]
        waited = v.day - ill.since_day
        affinity = engine.relationships.get(healer, p).affinity
        weight = (
            severity_rank(v, p) * (0.5 + h.traits.fairness)
            + 0.2 * waited
            + max(-0.4, min(0.6, affinity / 40)) * (1 - h.traits.fairness)
            + (0.3 if v.citizens[p].health < 50 else 0)
        )
        options.append(
            Option(
                id=p,
                text=f"Treat {v.citizens[p].name} ({ill.severity}, sick {waited} "
                f"day{'s' if waited != 1 else ''}, health {v.citizens[p].health})",
                weight=max(FLOOR, weight),
            )
        )
    engine.pose(
        "treat",
        healer,
        options,
        [
            f"You have {h.count('medicine')} medicine and {len(waiting)} people are sick.",
            "Medicine helps someone recover sooner and lose less strength; it is no cure.",
            "Whoever you do not treat can still rest and be cared for.",
        ],
    )


def treat_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    if not v.citizens[d.citizen].count("medicine"):
        return "no medicine left"
    return None


def treat_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    st = winter.state(v)
    if not is_sick(v, option) or st.illness[option].treated:
        engine.expire(d, f"{v.citizens[option].name} no longer needs treatment.")
        return
    st.caring[d.citizen] = option
    others = [p for p in untreated(v, d.citizen) if p != option]
    engine._log(
        "treatment_chosen",
        d.citizen,
        f"{v.citizens[d.citizen].name} will treat {v.citizens[option].name} first"
        + (f"; {', '.join(v.citizens[p].name for p in others)} must wait." if others else "."),
        target=option,
    )


def check_treat(v: Village, c: Citizen, patient: str, with_medicine: bool) -> str | None:
    if patient not in v.citizens or patient == c.id:
        return "choose someone else"
    if not is_sick(v, patient) or winter.settlement_of(v, patient) != winter.settlement_of(v, c.id):
        return f"{v.citizens[patient].name} is not visibly sick"
    if winter.work_block(v, c):
        return winter.work_block(v, c)
    if v.distance(c.id, patient) > v.rules.trade_distance:
        return f"go to {v.citizens[patient].name} first"
    ill = winter.state(v).illness[patient]
    if with_medicine:
        if not is_healer(v, c.id):
            return "only a healer can treat the fever"
        if not c.count("medicine"):
            return "you have no medicine"
        if ill.treated:
            return f"{v.citizens[patient].name} has already been treated"
    elif ill.cared_day == v.day:
        return f"{v.citizens[patient].name} was already looked after today"
    return None


def start_treat(engine: "VillageEngine", c: Citizen, patient: str, why: str) -> None:
    """The medicine leaves the healer's hands when treatment starts: it can't be used twice."""
    v = engine.village
    s = winter.config(v)
    c.inventory["medicine"] -= 1
    winter.begin_task(engine, c, "treat", patient, s.treat_ticks)
    engine._log(
        "treatment_started",
        c.id,
        f"{c.name} began treating {v.citizens[patient].name}.",
        summary=why,
        target=patient,
        medicine=-1,
    )


def start_care(engine: "VillageEngine", c: Citizen, patient: str, why: str) -> None:
    v = engine.village
    winter.begin_task(engine, c, "care", patient, winter.config(v).care_ticks)
    engine._log(
        "care_started",
        c.id,
        f"{c.name} sat with {v.citizens[patient].name}.",
        summary=why,
        target=patient,
    )


def check_medicine(v: Village, c: Citizen) -> str | None:
    if not is_healer(v, c.id):
        return "only a healer knows how to prepare medicine"
    if not winter.herbs_available(v):
        return "no herbs grow in winter"
    here = v.building_at(c.tile)
    if here is None or here.kind != "forest":
        return "gather herbs at a forest"
    if winter.settlement_of_building(v, here) != winter.settlement_of(v, c.id):
        return "gather herbs in your own settlement's forest"
    return winter.work_block(v, c)


def start_medicine(engine: "VillageEngine", c: Citizen, why: str) -> None:
    winter.begin_task(engine, c, "medicine", "", winter.config(engine.village).medicine_ticks)
    engine._log(
        "medicine_started", c.id, f"{c.name} began gathering herbs for medicine.", summary=why
    )


def finish_task(engine: "VillageEngine", c: Citizen, task: str, target: str) -> None:
    v = engine.village
    st = winter.state(v)
    c.needs.energy = max(0, c.needs.energy - v.rules.work_energy_cost // 2)
    if task == "medicine":
        c.inventory["medicine"] = c.count("medicine") + 1
        engine._log("medicine_made", c.id, f"{c.name} prepared 1 medicine.", medicine=1)
        return
    patient = v.citizens[target]
    ill = st.illness.get(target)
    if task == "treat":
        st.caring.pop(c.id, None)
        if ill is None or ill.state != "sick":
            c.inventory["medicine"] = c.count("medicine") + 1  # not needed after all
            engine._log(
                "treatment_unneeded",
                c.id,
                f"{patient.name} was already over the worst; {c.name} kept the medicine.",
                target=target,
            )
            return
        ill.treated = True
        engine._log(
            "treated",
            c.id,
            f"{c.name} treated {patient.name} using one medicine.",
            target=target,
        )
        here = winter.settlement_of(v, c.id)
        left = sum(
            v.citizens[h].count("medicine")
            for h in st.healers
            if winter.settlement_of(v, h) == here
        )
        if not left:
            where = "The village" if here == "village" else here
            engine._log("medicine_out", None, f"{where} has run out of medicine.", success=False)
        return
    if ill is None or ill.state != "sick":
        return
    ill.cared_day = v.day
    fed = ""
    if c.count("food") and not patient.count("food"):
        c.inventory["food"] -= 1
        patient.inventory["food"] = patient.count("food") + 1
        fed = " and brought them a meal"
    engine._log(
        "cared_for",
        c.id,
        f"{c.name} looked after {patient.name}{fed}.",
        target=target,
        **({"food": 1} if fed else {}),
    )


def tick(engine: "VillageEngine") -> None:
    v = engine.village
    merchants(engine)
    if v.tick % winter.config(v).contact_check_ticks == 0:
        contacts(engine)


def morning(engine: "VillageEngine") -> None:
    household_spread(engine)
    progress(engine)
    assign_healers(engine)
