"""Food under survival rules: freshness, spoilage, preserving, meals, estimates, rationing
and hidden stashes (docs/survival.md).

Fresh food stays the ordinary `food` count everywhere it can be. Its age is tracked beside
those counts in batches ([day made, amount], oldest first), one list per place, and the lists
are brought in line with the counts every tick: food that went missing came out of the oldest
batch (eaten, given, traded or stolen), food that appeared is a new batch from today. So no
code that moves food had to change, and a batch can never outlive the food it describes.
"""

from typing import TYPE_CHECKING

from civilization.village import winter
from civilization.village.dilemmas import Dilemma, Option
from civilization.village.model import Citizen, Group, Village
from civilization.village.survival import chance

if TYPE_CHECKING:
    from civilization.village.engine import VillageEngine

FLOOR = 0.02
KEEP_FOR_MYSELF = 2  # food a villager keeps back before calling the rest "spare"


# --- places that hold fresh food -------------------------------------------------------


def places(v: Village) -> dict[str, int]:
    """Every place that holds fresh food, with its current count."""
    out = {f"c:{cid}": c.count("food") for cid, c in sorted(v.citizens.items())}
    if v.first_contact:
        for name, stock in sorted(v.first_contact.settlements.items()):
            out[f"pantry:{name}"] = stock.pantry
    else:
        out["pantry"] = v.pantry
    for gid, g in sorted(v.groups.items()):
        out[f"store:{gid}"] = g.store_food
    for hid, house in sorted(winter.state(v).houses.items()):
        for owner, n in sorted(house.stash.items()):
            out[f"stash:{hid}:{owner}"] = n
    return out


def _take(v: Village, place: str, n: int) -> None:
    """Remove n fresh food from a place (spoilage)."""
    kind, _, rest = place.partition(":")
    if kind == "c":
        v.citizens[rest].inventory["food"] -= n
    elif kind == "pantry" and not rest:
        v.pantry -= n
    elif kind == "pantry":
        assert v.first_contact is not None
        v.first_contact.settlements[rest].pantry -= n
    elif kind == "store":
        v.groups[rest].store_food -= n
    elif kind == "stash":
        hid, owner = rest.split(":")
        house = winter.state(v).houses[hid]
        house.stash[owner] -= n
        if not house.stash[owner]:
            del house.stash[owner]


def _sync(batches: list[list[int]], count: int, day: int) -> None:
    total = sum(n for _, n in batches)
    if count > total:
        if batches and batches[-1][0] == day:
            batches[-1][1] += count - total
        else:
            batches.append([day, count - total])
    missing = total - count
    while missing > 0 and batches:
        take = min(missing, batches[0][1])
        batches[0][1] -= take
        missing -= take
        if not batches[0][1]:
            batches.pop(0)


def reconcile(v: Village) -> None:
    """Bring the freshness records in line with the actual counts."""
    st = winter.state(v)
    now = places(v)
    for place in list(st.batches):
        if place not in now:
            del st.batches[place]
    for place, count in now.items():
        if count or place in st.batches:
            batches = st.batches.setdefault(place, [])
            _sync(batches, count, v.day)
            if not batches:
                del st.batches[place]
    for cid, c in sorted(v.citizens.items()):
        key = f"c:{cid}"
        n = c.count("preserved")
        if n or key in st.preserved_batches:
            batches = st.preserved_batches.setdefault(key, [])
            _sync(batches, n, v.day)
            if not batches:
                del st.preserved_batches[key]


def shelf_days(v: Village) -> int:
    s = winter.config(v)
    cold = winter.state(v).temperature < s.cold_threshold
    return s.cold_shelf_days if cold else s.fresh_shelf_days


def place_name(v: Village, place: str) -> tuple[str, str | None]:
    """(where, who it belongs to) for event text."""
    kind, _, rest = place.partition(":")
    if kind == "c":
        return f"{v.citizens[rest].name}'s food", rest
    if kind == "pantry":
        return ("the village pantry" if not rest else f"{rest}'s pantry"), None
    if kind == "store":
        g = v.groups[rest]
        return f"the {g.name} store", g.leader
    hid, owner = rest.split(":")
    return f"food hidden at {v.buildings[hid].name}", owner


def spoil(engine: "VillageEngine") -> None:
    """Each morning, fresh food past its shelf life spoils (once: the batch is removed)."""
    v = engine.village
    st = winter.state(v)
    s = winter.config(v)
    reconcile(v)
    shelf = shelf_days(v)
    for place, batches in sorted(st.batches.items()):
        spoiled = sum(n for made, n in batches if made + shelf <= v.day)
        if spoiled:
            batches[:] = [b for b in batches if b[0] + shelf > v.day]
            _take(v, place, spoiled)
            where, who = place_name(v, place)
            engine._log(
                "food_spoiled",
                who,
                f"{spoiled} fresh food spoiled ({where}).",
                success=False,
                place=place,
                food=-spoiled,
            )
        soon = sum(n for made, n in batches if made + shelf == v.day + 1)
        if soon >= s.preserve_spoil_warning and not place.startswith(("c:", "stash:")):
            where, who = place_name(v, place)
            engine._log(
                "food_at_risk",
                who,
                f"{soon} fresh food will spoil tomorrow ({where}).",
                place=place,
            )
    for place, batches in sorted(st.preserved_batches.items()):
        spoiled = sum(n for made, n in batches if made + s.preserved_shelf_days <= v.day)
        if spoiled:
            batches[:] = [b for b in batches if b[0] + s.preserved_shelf_days > v.day]
            cid = place[2:]
            v.citizens[cid].inventory["preserved"] -= spoiled
            engine._log(
                "food_spoiled",
                cid,
                f"{spoiled} preserved food went bad ({v.citizens[cid].name}'s food).",
                success=False,
                place=place,
                preserved=-spoiled,
            )
    reconcile(v)


def spoiling_soon(v: Village, place: str) -> int:
    """Fresh food at a place that spoils by tomorrow morning."""
    shelf = shelf_days(v)
    return sum(n for made, n in winter.state(v).batches.get(place, []) if made + shelf <= v.day + 1)


# --- meals -----------------------------------------------------------------------------


def edible(c: Citizen) -> int:
    return c.count("food") + c.count("preserved")


def eat(v: Village, c: Citizen, meal: int) -> tuple[int, int, int]:
    """Eat a meal: fresh food first, then preserved, then food the villager hid at home.
    Returns (fresh, preserved, hidden) eaten; nothing is eaten if the meal can't be made."""
    st = winter.state(v)
    house = st.houses.get(c.home)
    hidden = house.stash.get(c.id, 0) if house else 0
    if edible(c) + hidden < meal:
        return 0, 0, 0
    fresh = min(meal, c.count("food"))
    kept = min(meal - fresh, c.count("preserved"))
    secret = meal - fresh - kept
    c.inventory["food"] -= fresh
    if kept:
        c.inventory["preserved"] -= kept
    if secret and house:
        house.stash[c.id] -= secret
        if not house.stash[c.id]:
            del house.stash[c.id]
    return fresh, kept, secret


# --- preserving ------------------------------------------------------------------------


def check_preserve(v: Village, c: Citizen, food: int) -> str | None:
    s = winter.config(v)
    hid = winter.shelter_of(v, c.id)
    if c.tile != v.buildings[hid].door:
        return f"preserve food at the fire in {v.buildings[hid].name}"
    if blocked := winter.work_block(v, c):
        return blocked
    if not 1 <= food <= s.preserve_batch:
        return f"preserve 1 to {s.preserve_batch} food at a time"
    if c.count("food") < food:
        return f"you have only {c.count('food')} fresh food"
    if c.count("wood") < s.preserve_wood:
        return f"the smoking fire needs {s.preserve_wood} wood"
    return None


def start_preserve(engine: "VillageEngine", c: Citizen, food: int, why: str) -> None:
    """Food and wood are taken when the work starts, so they are spent exactly once."""
    v = engine.village
    s = winter.config(v)
    c.inventory["food"] -= food
    c.inventory["wood"] -= s.preserve_wood
    winter.begin_task(engine, c, "preserve", str(food), s.preserve_ticks)
    engine._log(
        "preserve_started",
        c.id,
        f"{c.name} began smoking {food} fresh food over the fire.",
        summary=why,
        food=-food,
        wood=-s.preserve_wood,
    )


def finish_preserve(engine: "VillageEngine", c: Citizen, food: int) -> None:
    v = engine.village
    c.inventory["preserved"] = c.count("preserved") + food
    c.needs.energy = max(0, c.needs.energy - v.rules.work_energy_cost // 2)
    engine._log(
        "food_preserved",
        c.id,
        f"{c.name} preserved {food} food; it will keep through the winter.",
        preserved=food,
    )


# --- estimates -------------------------------------------------------------------------


def stores_in(v: Village, settlement: str) -> list[Group]:
    return [
        g
        for g in v.groups.values()
        if winter.settlement_of_building(v, v.buildings[g.store_door]) == settlement
    ]


def estimate(v: Village, settlement: str = "village") -> dict:
    """Shared food and roughly how long it lasts at the normal daily meal. Food villagers
    hold privately is reported apart: nobody else can count on it."""
    people = winter.settlements(v).get(settlement, [])
    if v.first_contact:
        pantry = (
            v.first_contact.settlements[settlement].pantry
            if settlement in v.first_contact.settlements
            else 0
        )
    else:
        pantry = v.pantry
    stores = sum(g.store_food for g in stores_in(v, settlement))
    shared = pantry + stores
    daily = len(people) * v.rules.daily_food
    shared_places = ([f"pantry:{settlement}"] if v.first_contact else ["pantry"]) + [
        f"store:{g.id}" for g in stores_in(v, settlement)
    ]
    private_fresh = sum(v.citizens[c].count("food") for c in people)
    private_preserved = sum(v.citizens[c].count("preserved") for c in people)
    return {
        "shared": shared,
        "pantry": pantry,
        "clan_stores": stores,
        "daily_need": daily,
        "days": round(shared / daily, 1) if daily else None,
        "private_fresh": private_fresh,
        "private_preserved": private_preserved,
        "private_days": round((private_fresh + private_preserved) / daily, 1) if daily else None,
        "all_days": round((shared + private_fresh + private_preserved) / daily, 1)
        if daily
        else None,
        "spoiling_soon": sum(spoiling_soon(v, p) for p in shared_places)
        + sum(spoiling_soon(v, f"c:{c}") for c in people),
        "approximate": True,
    }


# --- rationing -------------------------------------------------------------------------


POLICY_TEXT = {
    "normal": "normal rations: a ration a day for anyone without food",
    "reduced": "reduced rations: one ration every other day",
    "sick_first": "the sick first: the sick and weak draw daily, everyone else every other day",
}


def policy(v: Village, group: Group) -> str:
    return winter.state(v).rations.get(group.id, "normal")


def needy(v: Village, cid: str) -> bool:
    from civilization.village import illness

    s = winter.config(v)
    c = v.citizens[cid]
    return illness.visibly_sick(v, cid) or c.health < s.weak_below + 20 or c.cold >= s.very_cold_at


def ration_block(v: Village, c: Citizen, group: Group) -> str | None:
    """Why this villager may not draw a ration today under the group's policy, or None."""
    rule = policy(v, group)
    if rule == "normal" or (rule == "sick_first" and needy(v, c.id)):
        return None
    last = winter.state(v).ration_day.get(c.id, -99)
    if last >= v.day - 1:
        return "rationing: one ration every other day"
    return None


def note_draw(v: Village, c: Citizen) -> None:
    winter.state(v).ration_day[c.id] = v.day


def store_days(v: Village, group: Group) -> float:
    daily = max(1, len(group.members) * v.rules.daily_food)
    return group.store_food / daily


def consider_rationing(engine: "VillageEngine") -> None:
    """Each morning a clan leader whose store runs low (or has recovered) decides the policy."""
    v = engine.village
    s = winter.config(v)
    st = winter.state(v)
    for gid, g in sorted(v.groups.items()):
        if st.ration_asked.get(gid) == v.day or g.leader not in v.citizens:
            continue
        if any(d.citizen == g.leader for d in v.dilemmas):
            continue
        days = store_days(v, g)
        rule = policy(v, g)
        if rule == "normal" and days < s.ration_low_days:
            options = ration_options(engine, g, days, low=True)
        elif rule != "normal" and days >= s.ration_ok_days:
            options = ration_options(engine, g, days, low=False)
        else:
            continue
        st.ration_asked[gid] = v.day
        sick = sum(needy(v, m) for m in g.members)
        engine.pose(
            "ration",
            g.leader,
            options,
            [
                f"The {g.name} store holds {g.store_food} food: about {days:.1f} days for "
                f"{len(g.members)} members.",
                f"Current policy: {POLICY_TEXT[rule]}.",
                f"{sick} member{'s are' if sick != 1 else ' is'} sick, weak or very cold.",
                f"Winter is {winter.days_until_winter(v)} days away."
                if winter.days_until_winter(v)
                else "It is winter.",
            ],
            group=gid,
        )


def ration_options(engine: "VillageEngine", g: Group, days: float, low: bool) -> list[Option]:
    v = engine.village
    t = v.citizens[g.leader].traits
    sick = sum(needy(v, m) for m in g.members)
    urgency = max(0.0, 1 - days / max(1, winter.config(v).ration_low_days))
    if low:
        return [
            Option(
                id="normal",
                text="Keep normal rations",
                weight=max(FLOOR, 0.2 + 0.4 * t.risk_tolerance - urgency * 0.3),
            ),
            Option(
                id="reduced",
                text="Cut everyone to a ration every other day",
                weight=max(FLOOR, t.fairness + urgency),
            ),
            Option(
                id="sick_first",
                text="Feed the sick and weak first; others every other day",
                weight=max(FLOOR, t.generosity * (0.4 + sick) + urgency * 0.5),
            ),
        ]
    return [
        Option(id="normal", text="End rationing", weight=max(FLOOR, 0.5 + t.generosity)),
        Option(
            id="keep",
            text="Keep rationing a while longer",
            weight=max(FLOOR, 0.3 + (1 - t.risk_tolerance)),
        ),
    ]


def ration_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    g = v.groups.get(d.group or "")
    if g is None or g.leader != d.citizen:
        return "they no longer lead the group"
    return None


def ration_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    g = v.groups[d.group or ""]
    leader = v.citizens[g.leader]
    st = winter.state(v)
    before = policy(v, g)
    rule = before if option == "keep" else option
    if rule == before:
        engine._log(
            "ration_policy",
            leader.id,
            f"{leader.name} kept {POLICY_TEXT[rule]} for the {g.name} store.",
            group=g.id,
            policy=rule,
        )
        return
    if rule == "normal":
        st.rations.pop(g.id, None)
    else:
        st.rations[g.id] = rule  # type: ignore[assignment]
    engine._log(
        "ration_policy",
        leader.id,
        f"{leader.name} set {POLICY_TEXT[rule]} for the {g.name} store ({g.store_food} food left).",
        group=g.id,
        policy=rule,
    )
    if rule != "normal":
        for member in sorted(g.members):
            if member != g.leader:
                respond_to_rationing(engine, g, member)


def respond_to_rationing(engine: "VillageEngine", g: Group, cid: str) -> None:
    """A member with spare food decides what to do with it now rations are cut. A member who
    dislikes the leader may object out loud, whatever they do with their food."""
    v = engine.village
    c = v.citizens[cid]
    t = c.traits
    trust = engine.relationships.get(cid, g.leader).trust
    affinity = engine.relationships.get(cid, g.leader).affinity
    if (affinity < 0 or trust < 0) and t.fairness < 0.6:
        engine._log(
            "ration_objected",
            cid,
            f"{c.name} objected to {v.citizens[g.leader].name}'s rationing.",
            success=False,
            target=g.leader,
            group=g.id,
        )
    spare = c.count("food") - KEEP_FOR_MYSELF
    if spare < 1 or any(d.citizen == cid for d in v.dilemmas):
        return
    worried = store_days(v, g) < 2
    options = [
        Option(
            id="share",
            text=f"Hand {spare} spare food to the {g.name} store",
            weight=max(FLOOR, t.generosity + 0.5 * t.loyalty + 0.3 * t.fairness + trust / 50),
        ),
        Option(
            id="keep",
            text="Keep my food; it is mine",
            weight=max(FLOOR, 0.3 + c.needs.hunger / 100 + 0.3 * (1 - t.generosity)),
        ),
        Option(
            id="hide",
            text=f"Hide {spare} food at home where nobody will look",
            weight=max(
                FLOOR,
                (1 - t.honesty) * (0.3 + t.greed) * (1 + max(0, -trust) / 20)
                + (0.3 if worried else 0),
            ),
        ),
    ]
    engine.pose(
        "stash",
        cid,
        options,
        [
            f"{v.citizens[g.leader].name} has cut rations for the {g.name} store "
            f"({g.store_food} food left).",
            f"You hold {c.count('food')} fresh food and {c.count('preserved')} preserved food.",
        ],
        group=g.id,
        amount=spare,
    )


def stash_valid(engine: "VillageEngine", d: Dilemma) -> str | None:
    v = engine.village
    c = v.citizens[d.citizen]
    if c.count("food") < d.amount:
        return "that food is gone"
    if d.group not in v.groups or c.group != d.group:
        return "no longer in the group"
    return None


def stash_apply(engine: "VillageEngine", d: Dilemma, option: str) -> None:
    v = engine.village
    c = v.citizens[d.citizen]
    g = v.groups[d.group or ""]
    n = d.amount
    if option == "share":
        c.inventory["food"] -= n
        g.store_food += n
        engine._log(
            "store_shared",
            c.id,
            f"{c.name} handed {n} food to the {g.name} store.",
            target=g.leader,
            group=g.id,
            food=-n,
        )
    elif option == "keep":
        engine._log(
            "food_kept", c.id, f"{c.name} kept their own {c.count('food')} food.", group=g.id
        )
    else:
        house = winter.state(v).houses.get(c.home)
        if house is None:
            return
        c.inventory["food"] -= n
        house.stash[c.id] = house.stash.get(c.id, 0) + n
        engine._log(
            "stash_hidden",
            c.id,
            f"{c.name} hid {n} food at {v.buildings[c.home].name} (only they know).",
            house=c.home,
            food=-n,
            private=1,
        )


def discover_stashes(engine: "VillageEngine") -> None:
    """Someone sharing a house can stumble on food hidden there. Only they learn of it."""
    v = engine.village
    s = winter.config(v)
    for hid, house in sorted(winter.state(v).houses.items()):
        for owner, n in sorted(house.stash.items()):
            seen = house.found_by.setdefault(owner, [])
            for cid in winter.occupants(v, hid):
                if cid == owner or cid in seen:
                    continue
                if chance("stash", hid, owner, cid, v.day) < s.stash_discovery_chance:
                    seen.append(cid)
                    engine._log(
                        "stash_found",
                        cid,
                        f"{v.citizens[cid].name} found {n} food {v.citizens[owner].name} "
                        f"had hidden at {v.buildings[hid].name}.",
                        target=owner,
                        house=hid,
                    )


def morning(engine: "VillageEngine") -> None:
    spoil(engine)
    discover_stashes(engine)
    consider_rationing(engine)
