"""Winter: seasons, temperature, houses and heating, cold exposure, health and shelter.

Runs only in villages whose rules carry a survival block (docs/survival.md). The engine
calls `tick` every tick and `morning` once a day after meals; everything else is helpers for
validation, actions, observations and the page.
"""

import math
from fractions import Fraction
from typing import TYPE_CHECKING

from civilization.village.dilemmas import Dilemma, Option
from civilization.village.model import Building, Citizen, Village
from civilization.village.survival import (
    SEASONS,
    House,
    Season,
    SurvivalRules,
    SurvivalState,
    Warmth,
    chance,
)

if TYPE_CHECKING:
    from civilization.village.actions import AnyAction
    from civilization.village.engine import VillageEngine

FLOOR = 0.02  # every valid option keeps some chance: traits weight choices, never decide them


# --- setup and lookups -----------------------------------------------------------------


def enabled(v: Village) -> bool:
    return v.rules.survival is not None


def config(v: Village) -> SurvivalRules:
    assert v.rules.survival is not None
    return v.rules.survival


def state(v: Village) -> SurvivalState:
    """The village's survival state, created on first use (also for an older save)."""
    if v.survival is None:
        v.survival = setup(v)
    return v.survival


def setup(v: Village) -> SurvivalState:
    s = config(v)
    st = SurvivalState()
    homes = sorted(b.id for b in v.buildings.values() if b.kind == "home" and not b.planned)
    for hid in homes:
        residents = sum(c.home == hid for c in v.citizens.values())
        # Every third house (picked by a fixed hash, not by order) starts in poor repair.
        damaged = chance("damaged", hid) < 1 / 3
        st.houses[hid] = House(
            condition=s.start_condition_damaged if damaged else 100,
            woodpile=s.start_woodpile,
            capacity=max(s.house_capacity, residents),
        )
    for people in settlements(v).values():
        healer = pick_healer(v, people)
        if healer:
            st.healers.append(healer)
            c = v.citizens[healer]
            c.inventory["medicine"] = c.count("medicine") + s.start_medicine
    st.temperature = temperature(v, v.day)
    st.day_seen = v.day
    return st


def pick_healer(v: Village, people: list[str]) -> str | None:
    """A forager knows the plants; otherwise the most generous villager takes it on."""
    if not people:
        return None
    foragers = [cid for cid in people if v.citizens[cid].occupation == "forager"]
    pool = foragers or people
    return max(sorted(pool), key=lambda cid: v.citizens[cid].traits.generosity)


def settlement_of(v: Village, cid: str) -> str:
    return v.first_contact.residents[cid] if v.first_contact else "village"


def settlement_of_building(v: Village, b: Building) -> str:
    if v.first_contact:
        return v.first_contact.territory(b.door[0]) or "village"
    return "village"


def settlements(v: Village) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for cid in sorted(v.citizens):
        out.setdefault(settlement_of(v, cid), []).append(cid)
    return out


# --- seasons and temperature -------------------------------------------------------------


def season_of(v: Village, day: int | None = None) -> tuple[Season, int]:
    """(season, day within it) for a day (default today)."""
    s = config(v)
    day = v.day if day is None else day
    index = SEASONS.index(s.start_season) + day // s.season_days
    return SEASONS[index % len(SEASONS)], day % s.season_days


def days_until_winter(v: Village) -> int:
    """0 during winter."""
    s = config(v)
    for ahead in range(len(SEASONS) * s.season_days):
        if season_of(v, v.day + ahead)[0] == "winter":
            return ahead
    return 0


def temperature(v: Village, day: int) -> int:
    """The day's outdoor temperature: the season's typical value, a repeatable daily swing,
    and colder during an active winter cold snap."""
    s = config(v)
    season, _ = season_of(v, day)
    swing = round(s.temperature_swing * (2 * chance("temperature", day) - 1))
    snap = s.cold_snap_drop if v.winter else 0
    return s.temperatures[season] + swing - snap


def food_season_multiplier(v: Village) -> Fraction:
    """Farm and forage output in the current season."""
    if season_of(v)[0] == "winter":
        return Fraction(config(v).winter_food_yield)
    return Fraction(1)


def herbs_available(v: Village) -> bool:
    return season_of(v)[0] != "winter"


# --- houses and heating ------------------------------------------------------------------


def house_of(v: Village, hid: str) -> House | None:
    return state(v).houses.get(hid)


def guest_house(v: Village, cid: str) -> str | None:
    for hid, house in state(v).houses.items():
        if cid in house.guests:
            return hid
    return None


def shelter_of(v: Village, cid: str) -> str:
    """Where the villager sleeps: a house they are a guest in, else their home."""
    return guest_house(v, cid) or v.citizens[cid].home


def occupants(v: Village, hid: str) -> list[str]:
    house = state(v).houses.get(hid)
    away = {c for h in state(v).houses.values() for c in h.guests}
    own = [c.id for c in v.citizens.values() if c.home == hid and c.id not in away]
    return sorted(own) + list(house.guests if house else [])


def damaged(s: SurvivalRules, house: House) -> bool:
    return house.condition < s.damaged_below


def walls(s: SurvivalRules, house: House) -> Fraction:
    """Degrees the walls keep out with no fire: less in poor repair, more when insulated."""
    return Fraction(s.wall_shelter * house.condition, 100) + s.insulation_shelter * house.insulation


def heat_need(s: SurvivalRules, house: House, outdoor: int) -> Fraction:
    """Wood a house needs for one day at this outdoor temperature (exact)."""
    gap = s.comfort_temperature - outdoor - walls(s, house)
    if gap <= 0:
        return Fraction(0)
    loss = Fraction(s.damaged_heat_loss) if damaged(s, house) else Fraction(1)
    return gap * loss / s.degrees_per_wood


def indoor_temperature(s: SurvivalRules, house: House, outdoor: int, fueled: Fraction) -> int:
    base = outdoor + walls(s, house)
    if base >= s.comfort_temperature:
        return math.floor(base)
    return math.floor(base + fueled * (s.comfort_temperature - base))


def warmth_of(s: SurvivalRules, indoor: int) -> Warmth:
    if indoor >= s.warm_at:
        return "warm"
    return "cool" if indoor >= s.cool_at else "cold"


def heat_houses(engine: "VillageEngine") -> None:
    """Each morning every lived-in house burns the wood it needs from its own woodpile."""
    v = engine.village
    s, st = config(v), state(v)
    outdoor = st.temperature
    for hid, house in sorted(st.houses.items()):
        people = occupants(v, hid)
        exact = heat_need(s, house, outdoor)
        owed = exact * 1000 + house.heat_carry
        need = int(owed // 1000)
        burned = min(need, house.woodpile) if people else 0
        house.woodpile -= burned
        house.need, house.burned = need, burned
        if people and need:
            # What could not be burned is not owed tomorrow: the house was simply colder.
            house.heat_carry = int(owed % 1000) if burned == need else 0
        fueled = Fraction(burned, need) if need else Fraction(1)
        if need == 0 and exact > 0:
            fueled = Fraction(1)  # the carry covers today
        before = house.warmth
        house.indoor = indoor_temperature(s, house, outdoor, fueled)
        house.warmth = warmth_of(s, house.indoor)
        if not people:
            continue
        name = v.buildings[hid].name
        if need and burned < need:
            engine._log(
                "firewood_short",
                people[0],
                f"{name} ran out of firewood: it burned {burned} of the {need} wood it needed.",
                success=False,
                house=hid,
                wood=-burned,
            )
        elif burned:
            engine._log(
                "house_heated",
                people[0],
                f"{name} burned {burned} wood to stay warm ({house.woodpile} left).",
                house=hid,
                wood=-burned,
            )
        if house.warmth != before and (house.warmth == "cold" or before == "cold"):
            why = (
                "no firewood"
                if need and not burned
                else "not enough firewood"
                if need and burned < need
                else "poor repair"
                if damaged(s, house)
                else "the weather"
            )
            text = (
                f"{name} is cold ({house.indoor}°C inside): {why}."
                if house.warmth == "cold"
                else f"{name} is {house.warmth} again ({house.indoor}°C inside)."
            )
            engine._log(
                "house_cold" if house.warmth == "cold" else "house_warm",
                people[0],
                text,
                success=house.warmth != "cold",
                house=hid,
            )


# --- cold exposure and health -------------------------------------------------------------


COLD_BANDS = ("warm", "chilled", "very cold", "freezing")


def cold_band(s: SurvivalRules, cold: int) -> str:
    if cold >= s.freezing_at:
        return "freezing"
    if cold >= s.very_cold_at:
        return "very cold"
    return "chilled" if cold >= s.chilled_at else "warm"


def indoors(v: Village, c: Citizen) -> bool:
    door = v.buildings[shelter_of(v, c.id)].door
    return c.tile == door and c.activity.type in (
        "resting",
        "idle",
        "thinking",
        "waiting",
        "tending",
    )


def felt_temperature(v: Village, c: Citizen) -> int:
    st = state(v)
    if indoors(v, c):
        house = st.houses.get(shelter_of(v, c.id))
        if house:
            return house.indoor
    return st.temperature


def expose(engine: "VillageEngine") -> None:
    """Every few ticks: cold builds outside and in cold houses, and eases in warm places."""
    v = engine.village
    s = config(v)
    for cid in sorted(v.citizens):
        c = v.citizens[cid]
        felt = felt_temperature(v, c)
        before = cold_band(s, c.cold)
        if felt < s.cold_threshold:
            gain = math.ceil((s.cold_threshold - felt) / s.cold_degrees_per_point)
            if c.needs.hunger >= v.rules.hungry_at:
                gain += s.hungry_cold_extra
            c.cold = min(100, c.cold + gain)
        elif felt >= s.warm_at:
            c.cold = max(0, c.cold - s.warm_recovery)
        else:
            c.cold = max(0, c.cold - 2)
        if c.cold >= s.freezing_at:
            c.health = max(0, c.health - s.freezing_health_loss)
        after = cold_band(s, c.cold)
        if after != before:
            where = "indoors" if indoors(v, c) else "outside"
            worse = COLD_BANDS.index(after) > COLD_BANDS.index(before)
            text = (
                f"{c.name} is {after} ({felt}°C {where})."
                if worse
                else f"{c.name} has warmed up."
                if after == "warm"
                else f"{c.name} has warmed up a little (now {after})."
            )
            # Only real danger reaches the highlights; a passing chill is routine.
            mild = {before, after} <= {"warm", "chilled"}
            engine._log(
                "chill" if mild else "cold_changed",
                c.id,
                text,
                success=not worse,
                cold=c.cold,
                band=after,
            )


def daily_health(engine: "VillageEngine") -> None:
    """Once a day: starving costs health; fed, warm and well villagers recover it."""
    from civilization.village import illness

    v = engine.village
    s = config(v)
    for cid in sorted(v.citizens):
        c = v.citizens[cid]
        before = c.health
        if c.needs.hunger >= 100:
            c.health = max(0, c.health - s.starving_health_loss)
        elif (
            c.needs.hunger < v.rules.hungry_at
            and c.cold < s.very_cold_at
            and not illness.is_sick(v, cid)
        ):
            c.health = min(100, c.health + s.health_recovery_per_day)
        if before >= s.weak_below > c.health:
            engine._log(
                "too_weak",
                cid,
                f"{c.name} is too weak to work (health {c.health}).",
                success=False,
                health=c.health,
            )


def work_block(v: Village, c: Citizen) -> str | None:
    """Why survival conditions stop this villager working, or None."""
    from civilization.village import illness

    if c.health < config(v).weak_below:
        return "too weak to work"
    return illness.work_block(v, c)


def work_energy_extra(v: Village, c: Citizen) -> int:
    from civilization.village import illness

    s = config(v)
    extra = 0
    if c.cold >= s.very_cold_at:
        extra += s.very_cold_energy_cost
    elif c.cold >= s.chilled_at:
        extra += s.chilled_energy_cost
    return extra + illness.energy_extra(v, c)


# --- repair, insulation and firewood -----------------------------------------------------


def check_stock(v: Village, c: Citizen, wood: int) -> str | None:
    hid = shelter_of(v, c.id)
    if c.tile != v.buildings[hid].door:
        return f"stand at {v.buildings[hid].name} to stack firewood"
    if c.count("wood") < wood:
        return f"you have only {c.count('wood')} wood"
    return None


def stock(engine: "VillageEngine", c: Citizen, wood: int, why: str) -> None:
    v = engine.village
    hid = shelter_of(v, c.id)
    house = state(v).houses[hid]
    c.inventory["wood"] -= wood
    house.woodpile += wood
    engine._log(
        "firewood_stacked",
        c.id,
        f"{c.name} stacked {wood} wood at {v.buildings[hid].name} ({house.woodpile} now).",
        summary=why,
        house=hid,
        wood=-wood,
    )


def check_house_task(v: Village, c: Citizen, hid: str, task: str) -> str | None:
    s = config(v)
    house = state(v).houses.get(hid)
    if house is None:
        return f"there is no house {hid!r}"
    if c.tile != v.buildings[hid].door:
        return f"stand at {v.buildings[hid].name}"
    if blocked := work_block(v, c):
        return blocked
    if c.needs.energy < v.rules.min_work_energy:
        return "too tired"
    cost = s.repair_wood if task == "repair" else s.insulate_wood
    if c.count("wood") < cost:
        return f"needs {cost} wood (you have {c.count('wood')})"
    if task == "repair" and house.condition >= 100:
        return "the house is in good repair"
    if task == "insulate":
        if damaged(s, house):
            return "repair the house before insulating it"
        if house.insulation >= s.max_insulation:
            return "the house is fully insulated"
    return None


def has_tool(c: Citizen, v: Village) -> bool:
    return bool(c.count("tools") or c.equipped_tool_uses) or v.job_of(c.id).service == "builder"


def start_house_task(engine: "VillageEngine", c: Citizen, hid: str, task: str, why: str) -> None:
    """The wood is taken when the work starts, so two workers can never spend the same wood."""
    v = engine.village
    s = config(v)
    cost = s.repair_wood if task == "repair" else s.insulate_wood
    c.inventory["wood"] -= cost
    ticks = (
        (s.repair_ticks_with_tool if has_tool(c, v) else s.repair_ticks)
        if task == "repair"
        else s.insulate_ticks
    )
    begin_task(engine, c, task, hid, ticks)
    verb = "repair" if task == "repair" else "insulate"
    engine._log(
        f"{task}_started",
        c.id,
        f"{c.name} began to {verb} {v.buildings[hid].name}.",
        summary=why,
        house=hid,
        wood=-cost,
    )


def finish_house_task(engine: "VillageEngine", c: Citizen, hid: str, task: str) -> None:
    v = engine.village
    s = config(v)
    house = state(v).houses[hid]
    name = v.buildings[hid].name
    c.needs.energy = max(0, c.needs.energy - v.rules.work_energy_cost)
    if task == "repair":
        house.condition = min(100, house.condition + s.repair_amount)
        text = f"{c.name} repaired {name} (condition {house.condition})."
    else:
        house.insulation = min(s.max_insulation, house.insulation + 1)
        text = f"{c.name} insulated {name} (level {house.insulation})."
    engine._log(f"{task}_done", c.id, text, house=hid)


def begin_task(engine: "VillageEngine", c: Citizen, task: str, target: str, ticks: int) -> None:
    act = c.activity
    act.type, act.task, act.task_target, act.remaining_ticks = "tending", task, target, ticks
    act.destination = None
    state(engine.village).tasks[c.id] = engine.village.tick


def finish_task(engine: "VillageEngine", c: Citizen) -> None:
    """Called by the engine when a tending task's time is up."""
    from civilization.village import illness, provisions

    task, target = c.activity.task, c.activity.task_target or ""
    state(engine.village).tasks.pop(c.id, None)
    if task in ("repair", "insulate"):
        finish_house_task(engine, c, target, task)
    elif task == "preserve":
        provisions.finish_preserve(engine, c, int(target))
    elif task in ("medicine", "treat", "care"):
        illness.finish_task(engine, c, task, target)


# --- shelter -----------------------------------------------------------------------------


def room_in(v: Village, hid: str) -> int:
    house = state(v).houses[hid]
    return house.capacity - len(occupants(v, hid))


def offer_shelter(engine: "VillageEngine") -> None:
    """Each morning: a villager whose house is cold may ask a warm household with room to take
    them in. The household's resident they like best answers; the answer is theirs."""
    v = engine.village
    st = state(v)
    open_asks = {d.subject for d in v.dilemmas if d.kind == "shelter"}
    for cid in sorted(v.citizens):
        c = v.citizens[cid]
        if cid in open_asks or guest_house(v, cid) or st.houses.get(c.home) is None:
            continue
        if st.houses[c.home].warmth != "cold":
            continue
        here = settlement_of(v, cid)
        hosts = []
        for hid, house in sorted(st.houses.items()):
            if hid == c.home or house.warmth == "cold" or room_in(v, hid) < 1:
                continue
            if settlement_of_building(v, v.buildings[hid]) != here:
                continue
            residents = [r for r in occupants(v, hid) if r not in house.guests]
            if not residents:
                continue
            best = max(residents, key=lambda r: (engine.relationships.get(r, cid).affinity, r))
            hosts.append((engine.relationships.get(best, cid).affinity, house.warmth, best, hid))
        if not hosts:
            continue
        hosts.sort(key=lambda h: (-h[0], h[1] != "warm", h[3]))
        _, _, host, hid = hosts[0]
        if any(d.citizen == host for d in v.dilemmas):
            continue
        pose_shelter(engine, host, cid, hid)
        open_asks.add(cid)


def pose_shelter(engine: "VillageEngine", host: str, guest: str, hid: str) -> None:
    from civilization.village import illness

    v = engine.village
    h, g = v.citizens[host], v.citizens[guest]
    t = h.traits
    affinity = engine.relationships.get(host, guest).affinity
    sick = illness.visibly_sick(v, guest)
    take = t.generosity + 0.3 * t.fairness + max(-0.5, min(0.5, affinity / 50))
    refuse = 0.2 + 0.6 * (1 - t.generosity)
    if sick:
        take *= 0.5
        refuse += 0.4
    context = [
        f"{g.name}'s house is cold. They ask to stay with you in {v.buildings[hid].name}.",
        f"Your house has room for {room_in(v, hid)} more.",
    ]
    if sick:
        context.append(f"{g.name} is visibly sick.")
    engine.pose(
        "shelter",
        host,
        [
            Option(id="take_in", text=f"Take {g.name} in", weight=max(FLOOR, take)),
            Option(id="refuse", text=f"Tell {g.name} there is no room", weight=max(FLOOR, refuse)),
        ],
        context,
        subject=guest,
        group=hid,
    )


def shelter_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    hid, guest = d.group or "", d.subject or ""
    if hid not in state(v).houses or guest not in v.citizens:
        return "the house or guest is gone"
    if guest_house(v, guest):
        return f"{v.citizens[guest].name} already found shelter"
    if room_in(v, hid) < 1:
        return "the house is full"
    return None


def shelter_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    hid, guest = d.group or "", d.subject or ""
    host, g = v.citizens[d.citizen], v.citizens[guest]
    if option == "take_in":
        state(v).houses[hid].guests.append(guest)
        engine._log(
            "shelter_given",
            host.id,
            f"{host.name} took {g.name} into {v.buildings[hid].name} out of the cold.",
            target=guest,
            house=hid,
        )
    else:
        engine._log(
            "shelter_refused",
            host.id,
            f"{host.name} told {g.name} there was no room in {v.buildings[hid].name}.",
            success=False,
            target=guest,
            house=hid,
        )


def send_guests_home(engine: "VillageEngine") -> None:
    v = engine.village
    st = state(v)
    for hid, house in sorted(st.houses.items()):
        for guest in list(house.guests):
            home = st.houses.get(v.citizens[guest].home)
            if home is None or home.warmth != "cold":
                house.guests.remove(guest)
                engine._log(
                    "shelter_left",
                    guest,
                    f"{v.citizens[guest].name} went back home from {v.buildings[hid].name}.",
                    house=hid,
                )


# --- the daily round and warnings --------------------------------------------------------


def tick(engine: "VillageEngine") -> None:
    v = engine.village
    s = config(v)
    state(v)
    if v.tick % s.cold_check_ticks == 0:
        expose(engine)


def morning(engine: "VillageEngine") -> None:
    """Once a day, after meals, in this order: the day's weather and warnings, heating,
    spoilage and hidden food, illness, health, shelter, rationing and the winter plan."""
    from civilization.village import illness, provisions

    v = engine.village
    st = state(v)
    if st.day_seen == v.day:
        return
    st.day_seen = v.day
    st.temperature = temperature(v, v.day)
    autumn_began = warn(engine)
    heat_houses(engine)
    provisions.spoil(engine)
    provisions.discover_stashes(engine)
    illness.morning(engine)
    daily_health(engine)
    send_guests_home(engine)
    offer_shelter(engine)
    provisions.consider_rationing(engine)
    if autumn_began:
        plan_for_winter(engine)


def warn(engine: "VillageEngine") -> bool:
    """Announce a new season, and warn again shortly before winter. The message lists only
    problems that really exist. True when autumn has just begun."""
    v = engine.village
    s, st = config(v), state(v)
    season, day_in = season_of(v)
    ahead = days_until_winter(v)
    soon = day_in != 0 and ahead == s.warning_days_before_winter
    if day_in != 0 and not soon:
        return False
    key = f"{'winter-soon' if soon else season}:{v.day}"
    if key in st.warnings:
        return False
    st.warnings.append(key)
    for name in sorted(settlements(v)):
        where = "" if name == "village" else f"{name}: "
        if soon:
            head = f"{where}Winter begins in {ahead} days ({st.temperature}°C today)."
        elif season == "autumn":
            head = f"{where}Autumn has begun. Winter is {ahead} days away."
        else:
            head = f"{where}{season.capitalize()} has begun ({st.temperature}°C)."
        problems = readiness(v, name)["problems"] if soon or season in ("autumn", "winter") else []
        if (soon or season == "autumn") and not problems:
            problems = ["The village looks well prepared."]
        engine._log(
            "season_warning" if soon or season == "autumn" else "season",
            None,
            " ".join([head, *problems]),
            season=season,
            settlement=name,
        )
    return season == "autumn" and not soon


# --- the winter plan -----------------------------------------------------------------------

PLAN_TEXT = {
    "firewood": "stack firewood",
    "preserve": "preserve food",
    "repairs": "repair houses",
}


def own_priority(v: Village, cid: str) -> str:
    """What this villager's own situation says needs doing first before winter."""
    s = config(v)
    house = state(v).houses.get(v.citizens[cid].home)
    if house is None:
        return "preserve"
    if damaged(s, house):
        return "repairs"
    if house.woodpile < winter_need(v, v.citizens[cid].home) * s.season_days:
        return "firewood"
    return "preserve"


def plan_for_winter(engine: "VillageEngine") -> None:
    """At the start of autumn each clan leader picks what the clan does first."""
    v = engine.village
    for gid, g in sorted(v.groups.items()):
        if g.leader not in v.citizens or any(d.citizen == g.leader for d in v.dilemmas):
            continue
        members = [m for m in g.members if m in v.citizens]
        wants = [own_priority(v, m) for m in members]
        t = v.citizens[g.leader].traits
        share = {k: wants.count(k) / max(1, len(wants)) for k in PLAN_TEXT}
        options = [
            Option(
                id="firewood",
                text="Firewood first: stack enough to heat our homes",
                weight=max(FLOOR, 0.3 + share["firewood"] + 0.2 * (1 - t.risk_tolerance)),
            ),
            Option(
                id="repairs",
                text="Repairs first: mend damaged houses before the cold",
                weight=max(FLOOR, 0.2 + 1.2 * share["repairs"] + 0.2 * t.ambition),
            ),
            Option(
                id="preserve",
                text="Food first: smoke fresh food so it keeps",
                weight=max(FLOOR, 0.2 + share["preserve"] + 0.2 * t.fairness),
            ),
        ]
        engine.pose(
            "winter_plan",
            g.leader,
            options,
            [
                f"Winter is {days_until_winter(v)} days away.",
                f"Of {len(members)} members, {wants.count('repairs')} have damaged houses and "
                f"{wants.count('firewood')} too little firewood.",
                f"The {g.name} store holds {g.store_food} food.",
            ],
            group=gid,
        )


def plan_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    g = engine.village.groups.get(d.group or "")
    return None if g is not None and g.leader == d.citizen else "they no longer lead the group"


def plan_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    g = v.groups[d.group or ""]
    state(v).plans[g.id] = option  # type: ignore[assignment]
    leader = v.citizens[g.leader]
    engine._log(
        "winter_plan",
        leader.id,
        f"{leader.name} asked {g.name} to {PLAN_TEXT[option]} first before winter.",
        group=g.id,
        plan=option,
    )
    for m in sorted(g.members):
        if m == g.leader or m not in v.citizens:
            continue
        mine = own_priority(v, m)
        if mine != option and v.citizens[m].traits.loyalty < 0.45:
            engine._log(
                "plan_disagreed",
                m,
                f"{v.citizens[m].name} would rather {PLAN_TEXT[mine]} first.",
                success=False,
                target=g.leader,
                plan=mine,
            )


# --- readiness (for villagers' assessments and the page) --------------------------------


def winter_need(v: Village, hid: str) -> Fraction:
    """Wood a house would burn on a typical winter day."""
    s = config(v)
    return heat_need(s, state(v).houses[hid], s.temperatures["winter"])


def readiness(v: Village, settlement: str = "village") -> dict:
    """What a careful villager or the observer could add up. Estimates, not promises."""
    from civilization.village import illness, provisions

    s, st = config(v), state(v)
    people = settlements(v).get(settlement, [])
    homes = [
        hid
        for hid in sorted(st.houses)
        if settlement_of_building(v, v.buildings[hid]) == settlement
    ]
    lived = [hid for hid in homes if occupants(v, hid)]
    woodpiles = sum(st.houses[h].woodpile for h in homes)
    private_wood = sum(v.citizens[c].count("wood") for c in people)
    daily_wood = sum(winter_need(v, h) for h in lived)
    damaged_homes = [h for h in homes if damaged(s, st.houses[h])]
    cold_homes = [h for h in lived if st.houses[h].warmth == "cold"]
    warm_places = sum(st.houses[h].capacity for h in homes if st.houses[h].warmth != "cold")
    food = provisions.estimate(v, settlement)
    sick = [c for c in people if illness.visibly_sick(v, c)]
    medicine = sum(v.citizens[c].count("medicine") for c in people)
    healers = [h for h in st.healers if h in people]
    ahead = days_until_winter(v)
    season, _ = season_of(v)
    winter_left = s.season_days - season_of(v)[1] if season == "winter" else s.season_days
    wood_days = None if daily_wood == 0 else float(Fraction(woodpiles) / daily_wood)
    problems = []
    if wood_days is not None and wood_days < winter_left:
        problems.append(
            f"Firewood stacked at homes lasts about {wood_days:.0f} of {winter_left} winter days."
        )
    if damaged_homes:
        n = len(damaged_homes)
        problems.append(f"{n} house{'s' if n != 1 else ''} need{'s' if n == 1 else ''} repairs.")
    if food["all_days"] is not None and food["all_days"] < winter_left:
        problems.append(
            f"Food lasts about {food['all_days']:.0f} days ({food['shared']} of it shared)."
        )
    if not medicine:
        problems.append("There is no medicine.")
    if cold_homes:
        n = len(cold_homes)
        problems.append(f"{n} lived-in house{'s are' if n != 1 else ' is'} cold.")
    short = sum(
        [
            wood_days is not None and wood_days < winter_left / 2,
            food["all_days"] is not None and food["all_days"] < winter_left / 2,
            len(cold_homes) > len(lived) / 3,
        ]
    )
    status = (
        "Critical shortage" if short else "Some supplies missing" if problems else "Well prepared"
    )
    return {
        "settlement": settlement,
        "season": season,
        "day_in_season": season_of(v)[1],
        "days_until_winter": ahead,
        "temperature": st.temperature,
        "status": status,
        "problems": problems,
        "firewood": {
            "stacked": woodpiles,
            "held_by_villagers": private_wood,
            "winter_wood_per_day": round(float(daily_wood), 1),
            "days": None if wood_days is None else round(wood_days, 1),
        },
        "houses": {
            "total": len(homes),
            "lived_in": len(lived),
            "damaged": len(damaged_homes),
            "cold": len(cold_homes),
            "warm_places": warm_places,
            "people": len(people),
        },
        "food": food,
        "health": {
            "sick": len(sick),
            "cold_exposed": sum(v.citizens[c].cold >= s.chilled_at for c in people),
            "weak": sum(v.citizens[c].health < s.weak_below for c in people),
            "medicine": medicine,
            "healers": healers,
            "healthy_workers": sum(work_block(v, v.citizens[c]) is None for c in people),
        },
    }


def house_view(v: Village, hid: str) -> dict:
    s = config(v)
    house = state(v).houses[hid]
    people = occupants(v, hid)
    need = winter_need(v, hid)
    return {
        "id": hid,
        "name": v.buildings[hid].name,
        "settlement": settlement_of_building(v, v.buildings[hid]),
        "condition": house.condition,
        "damaged": damaged(s, house),
        "insulation": house.insulation,
        "capacity": house.capacity,
        "occupants": people,
        "guests": list(house.guests),
        "woodpile": house.woodpile,
        "need_today": house.need,
        "burned_today": house.burned,
        "winter_wood_per_day": round(float(need), 2),
        "indoor": house.indoor,
        "warmth": house.warmth,
        "at_risk": [c for c in people if v.citizens[c].cold >= s.chilled_at],
    }


# --- the survival actions (validated and applied by the engine) ---------------------------


def validate_action(engine: "VillageEngine", c: Citizen, action: "AnyAction") -> str | None:
    """Why a survival action is not possible now, or None. Every check uses real state."""
    from civilization.village import actions as a
    from civilization.village import illness, provisions

    v = engine.village
    if not enabled(v):
        return "there is no winter to prepare for in this village"
    if c.activity.type == "tending":
        return "already busy"
    if isinstance(action, a.StockFirewood):
        return check_stock(v, c, action.wood)
    if isinstance(action, a.RepairHome):
        return check_house_task(v, c, action.house_id, "repair")
    if isinstance(action, a.InsulateHome):
        return check_house_task(v, c, action.house_id, "insulate")
    if isinstance(action, a.Preserve):
        return provisions.check_preserve(v, c, action.food)
    if isinstance(action, a.PrepareMedicine):
        return illness.check_medicine(v, c)
    if isinstance(action, a.Treat):
        return illness.check_treat(v, c, action.patient_id, with_medicine=True)
    if isinstance(action, a.Care):
        return illness.check_treat(v, c, action.patient_id, with_medicine=False)
    return "unknown action"


def apply_action(engine: "VillageEngine", c: Citizen, action: "AnyAction", why: str) -> None:
    from civilization.village import actions as a
    from civilization.village import illness, provisions

    if isinstance(action, a.StockFirewood):
        stock(engine, c, action.wood, why)
    elif isinstance(action, a.RepairHome):
        start_house_task(engine, c, action.house_id, "repair", why)
    elif isinstance(action, a.InsulateHome):
        start_house_task(engine, c, action.house_id, "insulate", why)
    elif isinstance(action, a.Preserve):
        provisions.start_preserve(engine, c, action.food, why)
    elif isinstance(action, a.PrepareMedicine):
        illness.start_medicine(engine, c, why)
    elif isinstance(action, a.Treat):
        illness.start_treat(engine, c, action.patient_id, why)
    elif isinstance(action, a.Care):
        illness.start_care(engine, c, action.patient_id, why)


def advance_task(engine: "VillageEngine", c: Citizen) -> None:
    """One tick of a tending task. Serious illness or exhaustion interrupts it; the inputs
    already spent are not returned (the work was begun), except medicine, which is kept."""
    act = c.activity
    act.remaining_ticks -= 1
    if act.remaining_ticks <= 0:
        finish_task(engine, c)
        engine._become_idle(c)
        return
    from civilization.village import illness

    ill = illness.illness_of(engine.village, c.id)
    if ill is not None and ill.state == "sick" and ill.severity == "serious":
        task, target = act.task, act.task_target
        state(engine.village).tasks.pop(c.id, None)
        if task == "treat":
            c.inventory["medicine"] = c.count("medicine") + 1
            state(engine.village).caring.pop(c.id, None)
        engine._log(
            "task_abandoned",
            c.id,
            f"{c.name} was too ill to finish ({task}).",
            success=False,
            task=task or "",
            target=target or "",
        )
        engine._become_idle(c)


# --- what a villager knows (for decisions) ------------------------------------------------


def observe(engine: "VillageEngine", cid: str) -> dict:
    """The survival facts this villager can know: their own house, body, food and stash, the
    season, who is visibly sick nearby, and their clan's rationing and plan. Not: anyone
    else's hidden food, or a fever that is still incubating (theirs included)."""
    from civilization.village import illness, provisions

    v = engine.village
    s, st = config(v), state(v)
    c = v.citizens[cid]
    hid = shelter_of(v, cid)
    house = st.houses.get(hid)
    group = v.group_of(cid)
    ill = illness.illness_of(v, cid)
    known_ill = ill if ill is not None and ill.state != "incubating" else None
    home_house = st.houses.get(c.home)
    out = {
        "season": season_of(v)[0],
        "days_until_winter": days_until_winter(v),
        "temperature": st.temperature,
        "readiness": readiness(v, settlement_of(v, cid))["status"],
        "problems": readiness(v, settlement_of(v, cid))["problems"],
        "shelter": None,
        "home": c.home,
        "cold": c.cold,
        "cold_band": cold_band(s, c.cold),
        "health": c.health,
        "work_block": work_block(v, c),
        "illness": None
        if known_ill is None
        else {
            "state": known_ill.state,
            "severity": known_ill.severity,
            "treated": known_ill.treated,
        },
        "healer": cid in st.healers,
        "medicine": c.count("medicine"),
        "herbs": herbs_available(v),
        "preserved": c.count("preserved"),
        "fresh_spoiling_soon": provisions.spoiling_soon(v, f"c:{cid}"),
        "my_stash": home_house.stash.get(cid, 0) if home_house else 0,
        "visibly_sick": illness.patients(v, cid),
        "untreated": illness.untreated(v, cid),
        "assigned_patient": st.caring.get(cid),
        "ration_policy": provisions.policy(v, group) if group else "normal",
        "ration_block": provisions.ration_block(v, c, group) if group else None,
        "plan": st.plans.get(group.id) if group else None,
        "own_priority": own_priority(v, cid),
        "costs": {
            "repair_wood": s.repair_wood,
            "insulate_wood": s.insulate_wood,
            "preserve_wood": s.preserve_wood,
            "preserve_batch": s.preserve_batch,
        },
    }
    if house is not None:
        out["shelter"] = {
            "id": hid,
            "guest": hid != c.home,
            "condition": house.condition,
            "damaged": damaged(s, house),
            "insulation": house.insulation,
            "max_insulation": s.max_insulation,
            "woodpile": house.woodpile,
            "winter_wood_per_day": round(float(winter_need(v, hid)), 2),
            "target_woodpile": firewood_target(v, hid),
            "warmth": house.warmth,
            "indoor": house.indoor,
        }
    return out


def firewood_target(v: Village, hid: str) -> int:
    """Wood a household aims to have stacked: enough for a whole winter, plus one."""
    s = config(v)
    return math.ceil(winter_need(v, hid) * s.season_days) + 1


# --- the observer's view (the page) -------------------------------------------------------

HEALTH_LABEL = {
    "incubating": "Caught the fever (no symptoms yet)",
    "sick": "Sick",
    "recovering": "Recovering",
}


def health_label(v: Village, cid: str) -> str:
    """One plain status per villager, worst first."""
    from civilization.village import illness

    s = config(v)
    c = v.citizens[cid]
    ill = illness.illness_of(v, cid)
    if ill is not None and ill.state == "sick":
        return "Seriously ill" if ill.severity == "serious" else "Mildly sick"
    if c.health < s.weak_below:
        return "Too weak to work"
    if c.cold >= s.chilled_at:
        return cold_band(s, c.cold).capitalize()
    if ill is not None and ill.state == "recovering":
        return "Recovering"
    if ill is not None:
        return HEALTH_LABEL["incubating"]
    return "Well"


def citizen_view(engine: "VillageEngine", cid: str) -> dict:
    from civilization.village import illness

    v = engine.village
    s, st = config(v), state(v)
    c = v.citizens[cid]
    ill = illness.illness_of(v, cid)
    hid = shelter_of(v, cid)
    house = st.houses.get(c.home)
    task = None
    if c.activity.type == "tending":
        task = {"task": c.activity.task, "target": c.activity.task_target}
    return {
        "status": health_label(v, cid),
        "health": c.health,
        "cold": c.cold,
        "cold_band": cold_band(s, c.cold),
        "work_block": work_block(v, c),
        "illness": None if ill is None else ill.model_dump(),
        "immune_until": st.immune_until.get(cid),
        "healer": cid in st.healers,
        "medicine": c.count("medicine"),
        "fresh": c.count("food"),
        "preserved": c.count("preserved"),
        "hidden": house.stash.get(cid, 0) if house else 0,
        "hidden_known_by": list(house.found_by.get(cid, [])) if house else [],
        "sleeps_at": hid,
        "guest": hid != c.home,
        "task": task,
    }


def observer_view(engine: "VillageEngine") -> dict:
    """Everything about winter, food and health, as the all-seeing observer sees it. Hidden
    food and incubating fevers are marked as unknown to the villagers."""
    from civilization.village import illness, provisions

    v = engine.village
    st = state(v)
    names = {cid: c.name for cid, c in v.citizens.items()}
    return {
        "enabled": True,
        "season": season_of(v)[0],
        "day_in_season": season_of(v)[1],
        "season_days": config(v).season_days,
        "days_until_winter": days_until_winter(v),
        "temperature": st.temperature,
        "settlements": [readiness(v, name) for name in sorted(settlements(v))],
        "houses": [house_view(v, hid) for hid in sorted(st.houses)],
        "people": {
            cid: {"name": names[cid], **citizen_view(engine, cid)} for cid in sorted(v.citizens)
        },
        "healers": list(st.healers),
        "rations": {
            gid: {
                "group": g.name,
                "leader": g.leader,
                "policy": provisions.policy(v, g),
                "text": provisions.POLICY_TEXT[provisions.policy(v, g)],
                "store": g.store_food,
                "days": round(provisions.store_days(v, g), 1),
                "plan": st.plans.get(gid),
            }
            for gid, g in sorted(v.groups.items())
        },
        "stashes": [
            {
                "owner": owner,
                "house": hid,
                "food": n,
                "known_by": list(house.found_by.get(owner, [])),
            }
            for hid, house in sorted(st.houses.items())
            for owner, n in sorted(house.stash.items())
        ],
        "illness": [
            {
                "citizen": cid,
                "name": names[cid],
                **ill.model_dump(),
                "known_to_villagers": ill.state != "incubating",
            }
            for cid, ill in sorted(st.illness.items())
        ],
        "caring": dict(st.caring),
        "untreated": sorted({p for h in st.healers for p in illness.untreated(v, h)}),
        "spoiling_soon": {
            place: n for place in sorted(st.batches) if (n := provisions.spoiling_soon(v, place))
        },
        "shelf_days": provisions.shelf_days(v),
    }


def snapshot_view(engine: "VillageEngine") -> dict:
    """The few survival facts the map and header need on every refresh."""
    v = engine.village
    st = state(v)
    return {
        "season": season_of(v)[0],
        "day_in_season": season_of(v)[1],
        "days_until_winter": days_until_winter(v),
        "temperature": st.temperature,
        "status": {name: readiness(v, name)["status"] for name in sorted(settlements(v))},
        "houses": {
            hid: {"warmth": h.warmth, "damaged": damaged(config(v), h), "woodpile": h.woodpile}
            for hid, h in sorted(st.houses.items())
        },
        "people": {cid: health_label(v, cid) for cid in sorted(v.citizens)},
    }
